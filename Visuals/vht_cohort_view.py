"""Cohort analysis and patient drill-down for the Patient Evolution workspace."""

from collections import Counter
import os

import plotly.graph_objects as go
import streamlit as st

from lakehouse_poc.vht_replay.cohort import CohortInput, CutoffRule, Operation, ReplaySpec, eligibility_pairs
from lakehouse_poc.vht_replay.coordinator import Coordinator, ExecutionConfig, ExecutionMode, HTTP_MODES, check_worker
from lakehouse_poc.vht_replay.identity import digest
from lakehouse_poc.vht_replay.observations import LUAD
from vht_patient_workspace import RESTRICTED, RETROSPECTIVE, ReplayCase, ReplayEntry, open_from_cohort

SCOPE_LABELS = (RESTRICTED, RETROSPECTIVE)
OPERATIONS = {"Eligibility only": Operation.PROJECT, "Issue cohort forecasts": Operation.ISSUE,
              "Issue and evaluate cohort forecasts": Operation.EVALUATE}
EVIDENCE = {"tumor_free": "Tumor Free", "with_tumor": "With Tumor", "conflict": "Conflicting labels",
            "no_usable_label": "No usable label"}
PAIR_LABELS = {(True, True): "Eligible under both", (True, False): "Eligible only under first policy",
               (False, True): "Eligible only under second policy", (False, False): "Ineligible under both"}
EXECUTION_LABELS = {ExecutionMode.SEQUENTIAL: "Sequential", ExecutionMode.PROCESSES: "Local process pool",
                    ExecutionMode.SAME_HOST_HTTP: "Same-host HTTP workers", ExecutionMode.TWO_HOST_HTTP: "Two-host HTTP workers"}
WORKER_SETTINGS = {ExecutionMode.SAME_HOST_HTTP: "VHT_REPLAY_SAME_HOST_WORKERS",
                   ExecutionMode.TWO_HOST_HTTP: "VHT_REPLAY_TWO_HOST_WORKERS"}


def _policy_label(policy, known):
    for label, configured in known.items():
        if configured.key == policy["policy_key"]:
            return label
    return f"{policy['policy_id']} v{policy['policy_version']}"


def _generation_label(record, policies):
    spec = record["specification"]
    days = "First usable day" if spec["cutoff_rule"] == CutoffRule.FIRST_USABLE else "Days " + ", ".join(map(str, spec["cutoffs"]))
    operation = next(label for label, name in OPERATIONS.items() if name == spec["operation"])
    policy_text = " / ".join(_policy_label(policy, policies) for policy in spec["policies"])
    return f"{days} · {operation} · {policy_text} · {record['generation_id'][:10]}"


def _execution_controls(ui):
    endpoints = {mode: tuple(url.strip() for url in os.environ.get(setting, "").split(",") if url.strip())
                 for mode, setting in WORKER_SETTINGS.items()}
    modes = [ExecutionMode.SEQUENTIAL, ExecutionMode.PROCESSES, *(mode for mode, urls in endpoints.items() if urls)]
    mode = st.selectbox("Execution mode", modes, format_func=EXECUTION_LABELS.get, key="cohort-execution-mode")
    config = ExecutionConfig(mode, endpoints.get(mode, ()), host_alias=os.environ.get("VHT_REPLAY_HOST_ALIAS", "host-a"))
    if mode in HTTP_MODES:
        if st.button("Check worker readiness"):
            ui["worker-health"] = (config.workers, [check_worker(url, 1) for url in config.workers])
        endpoints_checked, health = ui.get("worker-health", ((), []))
        if config.workers == endpoints_checked:
            for slot, item in enumerate(health, 1):
                if item["ready"]:
                    st.caption(f"{item['host_alias']} / {item['worker_alias']} · Ready · Python {item['python_version']} "
                               f"· Build {item['build_digest'][:12]}")
                else:
                    st.warning(f"Worker {slot} · {item['error']}")
    return config


def _run_controls(store, dataset, ui, policy_options, review):
    choices = list(OPERATIONS) if review else ["Eligibility only", "Issue cohort forecasts"]
    settings = st.columns([1, 1, 1.4])
    first_usable = False
    if review:
        first_usable = settings[0].checkbox("First usable day reference", value=ui.get("first_usable", False),
                                            key="cohort-first-usable")
        ui["first_usable"] = first_usable
    if first_usable:
        settings[0].caption("Each patient uses their first usable recorded day.")
        days = ""
        operation = Operation.EVALUATE
        settings[2].caption("Retrospective issuance and evaluation")
    else:
        days = settings[0].text_input("Clinical cutoffs (days)", ui.get("days", "180, 365"), key="cohort-days")
        ui["days"] = days
        name = ui.get(f"operation-{review}", choices[0])
        name = settings[2].selectbox("Cohort computation", choices, index=choices.index(name), key=f"cohort-operation-{review}")
        ui[f"operation-{review}"] = name
        operation = OPERATIONS[name]
    names = settings[1].multiselect("Evidence policies", list(policy_options), ui.get("policy_names", list(policy_options)),
                                    key="cohort-policies")
    ui["policy_names"] = names
    config = _execution_controls(ui)
    if not st.button("Run cohort replay", type="primary"):
        return None
    cutoffs = tuple(int(day.strip()) for day in days.split(",")) if not first_usable else ()
    spec = ReplaySpec(LUAD, cutoffs, tuple(policy_options[name] for name in names), operation,
                      CutoffRule.FIRST_USABLE if first_usable else CutoffRule.FIXED)
    return store.submit(spec, CohortInput.from_luad(dataset), config, base_generation_id=ui.get(f"generation-{review}"))


def _allowed(record, review):
    specification = record["specification"]
    return review or (specification["operation"] != Operation.EVALUATE and specification["cutoff_rule"] == CutoffRule.FIXED)


def _job_status(store, ui, review, submitted, policies):
    slot = f"job-{review}"
    follow = f"follow-{review}"
    if submitted:
        ui[slot] = submitted["generation_id"]
        ui[follow] = submitted["generation_id"]
        ui["job_selection_version"] = ui.get("job_selection_version", 0) + 1
    st.button("Refresh cohort status", key="cohort-refresh")
    jobs = {job["generation_id"]: job for job in store.list_jobs(LUAD) if _allowed(job, review)}
    if submitted and _allowed(submitted, review):
        jobs.setdefault(submitted["generation_id"], submitted)
    if not jobs:
        return None
    ids = list(jobs)
    preferred = ui.get(slot)
    selected = st.selectbox("Cohort request", ids, index=ids.index(preferred) if preferred in jobs else 0,
                            key=f"cohort-job-{review}-{digest(ids)[:12]}-{ui.get('job_selection_version', 0)}",
                            format_func=lambda key: _generation_label(jobs[key], policies))
    ui[slot] = selected
    if ui.get(follow) != selected:
        ui.pop(follow, None)
    status = jobs[selected]
    if status["status"] == "pending":
        total = status["patient_count"]
        reused, validated = status["reused_patients"], status["validated_patients"]
        st.progress((reused + validated) / max(total, 1),
                    text=f"Pending · {validated} validated · {reused} reused · {total} patients")
        st.caption("Refresh to check progress from the cohort coordinator.")
    elif status["status"] == "incomplete":
        st.warning(f"Incomplete · {status['validated_patients']} validated of {status['patient_count']} patients. {status['error']}")
        if st.button("Retry incomplete generation", key=f"cohort-retry-{selected}"):
            store.retry(selected)
            ui[follow] = selected
            st.rerun()
        with st.expander("Incomplete attempt statistics"):
            st.json(status["execution"])
    else:
        st.caption("Complete")
    if jobs.get(ui.get(follow), {}).get("status") == "complete":
        return store.get_generation(ui.pop(follow))
    return None


def _choose_generation(store, ui, review, submitted, policies):
    records = {record["generation_id"]: record for record in store.list_generations(LUAD)
               if _allowed(record, review)}
    if not records:
        st.info("Run a replay to create a generation for this information scope.")
        return None
    slot = f"generation-{review}"
    if submitted:
        ui[slot] = submitted["generation_id"]
        ui["selection_version"] = ui.get("selection_version", 0) + 1
    options = list(records)
    preferred = ui.get(slot)
    widget_key = f"cohort-generation-{review}-{digest(options)[:12]}-{ui.get('selection_version', 0)}"
    chosen = st.selectbox("Completed cohort generation", options, format_func=lambda key: _generation_label(records[key], policies),
                          index=options.index(preferred) if preferred in records else 0, key=widget_key)
    ui[slot] = chosen
    return submitted if submitted and chosen == submitted["generation_id"] else store.get_generation(chosen)


def _filter_choice(container, view, key, label, options, scope, format_func=str):
    preferred = view.get(key)
    index = options.index(preferred) if preferred in options else 0
    widget_key = f"cohort-{key}-{scope}-{digest(options)[:12]}"
    chosen = container.selectbox(label, options, index=index, key=widget_key, format_func=format_func)
    view[key] = chosen
    return chosen


def _summary_charts(rows, counts, reason_labels):
    charts = st.columns(2)
    with charts[0]:
        st.markdown("**Abstention reasons**")
        reasons = sorted(counts["reasons"].items(), key=lambda item: (-item[1], item[0]))
        if reasons:
            fig = go.Figure(go.Bar(y=[reason_labels.get(key, key) for key, _ in reasons],
                                   x=[count for _, count in reasons], orientation="h", marker_color="#8b6b9b"))
            fig.update_layout(height=200, margin=dict(t=5, b=24, l=8, r=8), xaxis_title="Patients",
                              yaxis=dict(autorange="reversed"))
            st.plotly_chart(fig, width="stretch", key="cohort-reasons-chart")
        else:
            st.caption("No abstentions under this policy.")
    with charts[1]:
        st.markdown("**Observation age by recorded status**")
        fig = go.Figure()
        for key, color in zip(EVIDENCE, ("#128479", "#a44954", "#7f56a0", "#64748b")):
            ages = [row["age_days"] for row in rows if row["evidence_class"] == key and row["age_days"] is not None]
            if ages:
                fig.add_histogram(x=ages, name=EVIDENCE[key], marker_color=color, nbinsx=18)
        if fig.data:
            fig.update_layout(height=200, margin=dict(t=5, b=24, l=8, r=8), barmode="stack",
                              xaxis_title="Days since known evidence", yaxis_title="Patients", legend_orientation="h")
            st.plotly_chart(fig, width="stretch", key="cohort-observation-ages")
        else:
            st.caption("No dated known evidence under this cutoff.")
        st.caption(" · ".join(f"{EVIDENCE[key]} {count}" for key, count in sorted(counts["evidence_classes"].items())))


def _retrospective_coverage(counts):
    evaluation = counts.get("evaluation")
    if evaluation is None:
        return
    st.subheader("Retrospective comparison coverage")
    st.caption("Targets are taken from subsequent records in the pinned extract. Agreement uses only forecasts with a usable target.")
    matched, missing, agreements, disagreements = st.columns(4)
    matched.metric("Usable subsequent target", f"{evaluation['targets']} of {counts['issued']}")
    missing.metric("No usable target in extract", evaluation["without_target"])
    agreements.metric("Agreements among targets", f"{evaluation['agreements']} of {evaluation['targets']}")
    disagreements.metric("Disagreements among targets", evaluation["disagreements"])
    if evaluation["gap_days"]:
        fig = go.Figure(go.Histogram(x=evaluation["gap_days"], marker_color="#bd8326", nbinsx=22))
        fig.update_layout(height=175, margin=dict(t=3, b=20, l=3, r=3),
                          xaxis_title="Days from issuance to target", yaxis_title="Matched forecasts")
        st.plotly_chart(fig, width="stretch", key="cohort-target-gaps")


def _patient_table(rows, pairs, selected_policy, display, scope, reason_labels, dataset, manifest, *, review):
    st.subheader("Patients at this cutoff and policy")
    columns = st.columns(4)
    reasons = [None, *sorted({row["reason"] for row in rows})]
    reason = _filter_choice(columns[0], display, "reason", "Eligibility reason", reasons, scope,
                            lambda value: reason_labels.get(value, value) if value else "All reasons")
    statuses = [None, *sorted({row["evidence_class"] for row in rows})]
    status = _filter_choice(columns[1], display, "evidence", "Recorded status", statuses, scope,
                            lambda value: EVIDENCE[value] if value else "All recorded statuses")
    query = columns[2].text_input("Find patient", display.get("query", ""), key=f"cohort-search-{scope}")
    display["query"] = query
    changes = columns[3].checkbox("Only policy changes", display.get("changes", False), key=f"cohort-changes-{scope}") if pairs else False
    if pairs:
        display["changes"] = changes
    rows = [row for row in rows if (reason is None or row["reason"] == reason)
            and (status is None or row["evidence_class"] == status) and query.strip().upper() in row["patient_id"]
            and (not changes or pairs[row["patient_id"]][0] != pairs[row["patient_id"]][1])]
    if not rows:
        st.info("No patients match the current filters.")
        return
    data = []
    for row in rows:
        item = {"Patient": row["patient_id"], "Clinical day": row["cutoff_day"],
                "Recorded status": EVIDENCE[row["evidence_class"]], "Observation age (days)": row["age_days"],
                "Decision": reason_labels.get(row["reason"], row["reason"])}
        if "forecast" in row:
            item["Issued forecast"] = EVIDENCE[row["forecast"]["output"]] if row["forecast"] else None
        data.append(item)
    st.dataframe(data, hide_index=True, width="stretch", height=305)
    by_id = {row["patient_id"]: row for row in rows}
    patient_id = _filter_choice(st, display, "patient", "Inspect cohort patient", list(by_id), scope)
    row = by_id[patient_id]
    original = manifest[patient_id]
    active = dataset.histories.get(patient_id)
    case = ReplayCase(original["patient_key"]["cohort_id"], patient_id, original["source_digest"], original["patient_revision"])
    safe_to_open = (row["cutoff_day"] is not None and selected_policy is not None and active is not None
                    and ReplayCase.from_history(active) == case)
    entry = ReplayEntry(case, day=row["cutoff_day"], policy_key=selected_policy, generation_id=scope) if safe_to_open else None
    st.session_state["vht-cohort-selection"] = entry
    if not safe_to_open:
        st.caption("Opening the patient workspace requires a clinical cutoff, a supported policy and the matching source revision.")
    st.button("Open patient at selected cutoff and policy", disabled=not safe_to_open,
              key=f"cohort-open-{scope}-{patient_id}-{selected_policy}-{row['cutoff_day']}",
              on_click=open_from_cohort, args=(entry,))
    with st.expander("Patient result provenance"):
        st.json({key: value for key, value in row.items() if key != "comparison"})
        st.json(original)
    if review and row.get("comparison"):
        with st.expander("Patient retrospective comparison"):
            target = row["comparison"]
            if target["target_day"] is not None:
                verdict = "Agreement" if target["agreement"] else "Disagreement"
                st.write(f"**{verdict}** · {EVIDENCE[target['target_label']]} on day {target['target_day']} "
                         f"· {target['gap_days']} days after issuance")
            else:
                st.write("No usable later target in the pinned extract.")
            st.json(target)


def _render_generation(generation, dataset, ui, policies, reason_labels, review):
    st.caption(f"Showing completed generation · {_generation_label(generation, policies)}")
    scope = generation["generation_id"]
    views = ui.setdefault("displays", {})
    display = views.setdefault(scope, {})
    specification = generation["specification"]
    results = generation["results"]
    first = specification["cutoff_rule"] == CutoffRule.FIRST_USABLE
    labelled = {policy["policy_key"]: _policy_label(policy, policies) for policy in specification["policies"]}
    policy_keys = sorted(labelled, key=lambda key: (labelled[key] != "No age limit", labelled[key]))
    topics = st.columns(2)
    day = _filter_choice(topics[0], display, "cutoff", "Result cutoff", [None] if first else specification["cutoffs"],
                         scope, lambda day: f"Day {day}" if day is not None else "First usable day per patient")
    key = _filter_choice(topics[1], display, "policy", "Result policy", policy_keys, scope, labelled.get)
    counts = next(item for item in results["summary"] if item["cutoff_day"] == day and item["policy_key"] == key)
    rows = [{"patient_id": patient["patient_key"]["patient_id"], **row} for patient in results["patients"]
            for row in patient["rows"] if row["policy_key"] == key and (first or row["cutoff_day"] == day)]
    metrics = st.columns(4 if "issued" in counts else 3)
    metrics[0].metric("Roster patients", counts["patients"])
    metrics[1].metric("Eligible", counts["eligible"])
    metrics[2].metric("Abstained", counts["ineligible"])
    if "issued" in counts:
        metrics[3].metric("Issued forecasts", counts["issued"])
    _summary_charts(rows, counts, reason_labels)
    pairs = {}
    if len(policy_keys) == 2:
        pairs = eligibility_pairs(results["patients"], day, *policy_keys, first_usable=first)
        counts_by_pair = Counter(pairs.values())
        st.markdown("**Paired eligibility transitions**")
        st.caption(f"First policy · {labelled[policy_keys[0]]}  |  Second policy · {labelled[policy_keys[1]]}")
        st.dataframe([{"Transition": label, "Patients": counts_by_pair[pair]} for pair, label in PAIR_LABELS.items()],
                     hide_index=True, width="stretch")
    if review:
        _retrospective_coverage(counts)
    manifest = {record["patient_key"]["patient_id"]: record for record in generation["input_manifest"]["patients"]}
    configured = next((policy.key for policy in policies.values() if policy.key == key), None)
    _patient_table(rows, pairs, configured, display, scope, reason_labels, dataset, manifest, review=review)
    with st.expander("Generation provenance and execution statistics"):
        st.json({"generation_id": scope, "manifest_digest": generation["manifest_digest"],
                 "results_digest": generation["results_digest"], "specification": specification,
                 "generation_build": generation["replay"], "created_at": generation["created_at"],
                 "execution": generation.get("execution")})


def render_cohort_view(analysis_root, dataset, policies, reason_labels):
    st.caption("Frozen TCGA-LUAD · recorded event order")
    st.session_state.pop("vht-cohort-selection", None)
    ui = st.session_state.setdefault("replay-cohort-ui", {})
    review = st.radio("Information scope", SCOPE_LABELS, horizontal=True,
                      key="cohort-visibility") == SCOPE_LABELS[1]
    if review:
        st.caption("Retrospective review allows comparisons with later records. Opening a patient starts cutoff-restricted replay.")
    store = Coordinator(analysis_root)
    submitted = None
    try:
        submitted = _run_controls(store, dataset, ui, policies, review)
    except (OSError, ValueError) as exc:
        st.error(f"Cohort request could not be submitted. {exc}")
    try:
        completed = _job_status(store, ui, review, submitted, policies)
        generation = _choose_generation(store, ui, review, completed, policies)
        if generation is not None:
            _render_generation(generation, dataset, ui, policies, reason_labels, review)
    except (OSError, ValueError) as exc:
        st.error(f"Cohort generation could not be opened. {exc}")
