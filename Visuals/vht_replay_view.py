"""Interactive cutoff replay in the existing research dashboard."""

from dataclasses import asdict
import os
from pathlib import Path
import tarfile

import plotly.graph_objects as go
import streamlit as st

from lakehouse_poc.vht_replay.execution import (
    MAX_180_DAYS, NO_AGE_LIMIT, ComparisonSelector, ComparisonStatus, Reason, prepare_request, resolve,
)
from lakehouse_poc.vht_replay.identity import digest
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, LUAD, Clock, Label, load_luad_archive, synthetic_history
from lakehouse_poc.vht_replay.records import AnalysisStore
from lakehouse_poc.vht_replay.state import StateSelector, project

REAL = "TCGA-LUAD records"
SYNTHETIC = "Synthetic fixture"
COORDINATED = "Coordinated"
RESTRICTED = "Cutoff-restricted replay"
RETROSPECTIVE = "Retrospective review"
POLICIES = {"No age limit": NO_AGE_LIMIT, "Maximum age 180 days": MAX_180_DAYS}
LABELS = {Label.TUMOR_FREE: "Tumor Free", Label.WITH_TUMOR: "With Tumor"}
REASONS = {
    Reason.ELIGIBLE: "Eligible",
    Reason.UNSUPPORTED: "Unsupported cohort or clock",
    Reason.INCOMPATIBLE: "Incompatible recorded evidence",
    Reason.MISSING: "No usable dated evidence",
    Reason.CONFLICT: "Conflicting labels on the latest known day",
    Reason.STALE: "Observation exceeds the policy age limit",
}
SCOPED_SELECTIONS = ("cutoff", "pin", "selected-run", "study-selection", "timeline-horizon", "timeline-version")


@st.cache_data(show_spinner=False, max_entries=2)
def _read_archive(path, size, modified_ns):
    return load_luad_archive(path)


@st.cache_data(show_spinner=False, max_entries=2)
def _read_cox(path, modified_ns):
    from lakehouse_poc.lakehouse.predictions import load_export

    return load_export(path)


def _value(row):
    return LABELS.get(row["normalized_value"], row["value_status"].capitalize())


def _evidence_table(rows, *, supporting=(), conflicts=(), provenance=False):
    if not rows:
        st.caption("No records in this view.")
        return
    table = []
    for row in rows:
        ref = row["source_ref"]
        if row["observation_id"] in conflicts:
            role = "Conflicting label"
        elif row["observation_id"] in supporting:
            role = "Supports displayed status"
        elif row["day"] is None:
            role = f"{row['day_status'].capitalize()} source day"
        else:
            role = row["value_status"].capitalize()
        summary = {"Day": row["day"], "Recorded label": _value(row), "Role": role, "Source row": ref["row"]}
        if provenance:
            summary.update({"Source day": row["raw_day"], "Raw value": row["raw_value"], "Source": ref["member"],
                            "Follow-up ID": ref["follow_up_id"], "Observation ID": row["observation_id"]})
        table.append(summary)
    st.dataframe(table, hide_index=True, width="stretch")


def _summary(state, decision):
    evidence = state.status_evidence
    if evidence.conflict:
        st.write(f"**Recorded status:** Conflict on day {evidence.latest_day}")
    elif evidence.candidate_label is None:
        st.write("**Recorded status:** No usable dated label")
    else:
        st.write(f"**Recorded status:** {LABELS[evidence.candidate_label]} on day {evidence.latest_day} "
                 f"· age {evidence.age_days} days")
    st.write(f"**Decision:** {REASONS[decision.primary_reason]}")
    if evidence.missing_ids or evidence.incompatible_ids:
        st.caption(f"Dated evidence excluded from status resolution · {len(evidence.missing_ids)} missing, "
                   f"{len(evidence.incompatible_ids)} incompatible")


def _timeline(state, rows, selected_id, conflicts, reference, run, evaluation):
    fig = go.Figure()
    colors = {"Tumor Free": "#128479", "With Tumor": "#a44954", "Conflict": "#7f56a0",
              "Missing": "#64748b", "Incompatible": "#ad6206"}
    for lane, color in colors.items():
        items = [row for row in rows if ("Conflict" if row["observation_id"] in conflicts else _value(row)) == lane]
        if items:
            fig.add_scatter(x=[row["day"] for row in items], y=[lane] * len(items), mode="markers", name=lane,
                            ids=[row["observation_id"] for row in items], text=[row["raw_value"] for row in items],
                            marker={"color": color, "symbol": "x" if lane == "Conflict" else "circle",
                                    "size": [15 if row["observation_id"] == selected_id else 9 for row in items]},
                            hovertemplate="Day %{x} · %{text}<extra></extra>")
    cutoff = state.selector.event_cutoff_day
    fig.add_vline(x=cutoff, line_color="#475569", line_dash="dash")
    # Keep the active cutoff in range when there are no observations.
    fig.add_scatter(x=[cutoff], y=["Active cutoff"], mode="markers", name="Active cutoff",
                    marker={"symbol": "line-ns", "color": "#475569", "size": 12})
    if reference is not None:
        fig.add_scatter(x=[reference.selector.event_cutoff_day], y=["Pinned cutoff"], mode="markers",
                        marker={"symbol": "diamond-open", "color": "#425a8a", "size": 11})
    issued_day = run["issued_state"]["selector"]["event_cutoff_day"] if run else None
    if issued_day is not None:
        fig.add_scatter(x=[issued_day], y=["Issued run"], mode="markers",
                        marker={"symbol": "diamond", "color": "#425a8a", "size": 12})
    if evaluation and evaluation["target_day"] is not None:
        fig.add_scatter(x=[evaluation["target_day"]], y=["Comparison target"], mode="markers",
                        marker={"symbol": "square", "color": "#84600c", "size": 11})
    domain_day = max(cutoff, issued_day or 0, reference.selector.event_cutoff_day if reference else 0,
                     (evaluation["target_day"] or 0) if evaluation else 0)
    horizon = _timeline_horizon(domain_day, state.selector.clock_mode)
    fig.update_layout(height=245, margin={"t": 15, "l": 12, "r": 20, "b": 24},
                      xaxis={"title": "Clinical day from recorded diagnosis", "range": [-horizon * .02, horizon],
                             "fixedrange": True},
                      yaxis={"type": "category", "categoryorder": "array", "categoryarray": [
                          "Comparison target", "Issued run", "Pinned cutoff", "Active cutoff", *reversed(colors)],
                             "fixedrange": True}, showlegend=False)
    st.plotly_chart(fig, width="stretch", key="replay-timeline")


def _active_evidence(state, coordinated, reference, run, evaluation):
    evidence = state.status_evidence
    choices = {row.observation_id: asdict(row) for row in state.observations}
    selected_id = None
    st.subheader("Evidence at the active cutoff")
    if choices:
        selected_id = st.selectbox(
            "Inspect observation", choices,
            index=list(choices).index(evidence.contributing_ids[0]) if evidence.contributing_ids else 0,
            format_func=lambda key: f"Day {choices[key]['day']} · {_value(choices[key])} "
                                     f"· row {choices[key]['source_ref']['row']}",
            key=f"replay-observation-{state.state_id}",
        )
    conflicts = {key for day in state.status_days if day.label is None for key in day.observation_ids}
    if coordinated:
        _timeline(state, choices.values(), selected_id, conflicts, reference, run, evaluation)
    _evidence_table(choices.values(), supporting=evidence.contributing_ids, conflicts=conflicts)
    if selected_id:
        row = choices[selected_id]
        ref = row["source_ref"]
        with st.expander("Selected observation provenance"):
            st.caption(f"Selected source · {ref['member']}, line {ref['row']} · follow-up ID {ref['follow_up_id'] or 'missing'}")
            st.json(row)


def _return_to_run(run, scope):
    issued = run["issued_state"]["selector"]
    st.session_state["replay-cutoff"] = issued["event_cutoff_day"]
    if issued["arrival_cutoff"] is not None:
        st.session_state[f"replay-arrival-{scope}"] = issued["arrival_cutoff"]
    for name, policy in POLICIES.items():
        if asdict(policy) == run["policy"]:
            st.session_state[f"replay-policy-{scope}"] = name
            break


def _within_cutoff(selector, day, arrival):
    return day <= selector.event_cutoff_day and (
        arrival is None or (selector.arrival_cutoff is not None and arrival <= selector.arrival_cutoff))


def _can_compare(run, selector):
    issued = run["issued_state"]["selector"]
    return _within_cutoff(selector, issued["event_cutoff_day"], issued["arrival_cutoff"])


def _remember_run(widget_key):
    st.session_state["replay-selected-run"] = st.session_state[widget_key]


def _saved_run(store, history, state, runs, dataset, review, scope):
    if not review:
        runs = [run for run in runs if _can_compare(run, state.selector)]
    by_id = {run["run_id"]: run for run in runs}
    selected = st.session_state.get("replay-selected-run")
    if selected not in by_id:
        selected = None
        st.session_state.pop("replay-selected-run", None)
    if not runs:
        st.caption("No saved runs in this view.")
        return None, None

    def run_label(run_id):
        if run_id is None:
            return "Choose a run"
        previous = by_id[run_id]
        day = previous["issued_state"]["selector"]["event_cutoff_day"]
        return f"Day {day} · {LABELS[previous['output']]} · {previous['policy']['policy_id']} · {run_id[:10]}"

    # Streamlit reuses keyed selectboxes even when their option labels change.
    options = [None, *by_id]
    widget_key = f"replay-run-{scope}-{digest(options)[:16]}"
    default_index = 0 if widget_key in st.session_state else options.index(selected)
    if widget_key in st.session_state and st.session_state[widget_key] != selected:
        st.session_state[widget_key] = selected
    original, subsequent = st.columns(2)
    with original:
        run_id = st.selectbox("Issued run", options, format_func=run_label, key=widget_key,
                              index=default_index, on_change=_remember_run, args=(widget_key,))
        st.session_state["replay-selected-run"] = run_id
        if run_id not in by_id:
            return None, None
        run = by_id[run_id]
        issued = run["issued_state"]["selector"]
        st.write(f"**Issued output:** {LABELS[run['output']]} · day {issued['event_cutoff_day']}")
        if issued["arrival_cutoff"] is not None:
            st.caption(f"Issued at simulated arrival {issued['arrival_cutoff']}")
        matching_revision = (issued["patient_revision"] == state.selector.patient_revision
                             and run["request"]["source_digest"] == state.source_digest)
        recognized_policy = any(asdict(policy) == run["policy"] for policy in POLICIES.values())
        if not matching_revision:
            st.caption("This run uses a different source revision. Its saved inputs are available below.")
        st.button("Return to issued cutoff", on_click=_return_to_run, args=(run, scope),
                  disabled=not (matching_revision and recognized_policy))
        with st.expander("Original input and issued evidence"):
            _evidence_table(run["issued_state"]["observations"], supporting=run["request"]["input_observation_ids"], provenance=True)
            st.caption(f"Run {run_id} · saved {run['created_at']} · {run['request']['model_id']}@{run['request']['model_version']}")
            st.caption(f"State {run['request']['state_id']} · source {run['request']['source_digest']}")
    with subsequent:
        evaluation = _comparison(store, history, state, run, dataset, review, scope)
    return run, evaluation


def _comparison(store, history, state, run, dataset, review, scope):
    selector = state.selector
    run_id = run["run_id"]
    can_compare = _can_compare(run, selector)
    compared = False
    if not can_compare:
        st.caption("Advance to the issuance day and, in fixture mode, its arrival sequence to compare.")
    if st.button("Compare with later evidence", disabled=not can_compare, key=f"replay-compare-{run_id}-{state.state_id}"):
        try:
            store.evaluate(run_id, history, ComparisonSelector(selector), dataset=dataset)
            compared = True
        except (OSError, ValueError) as exc:
            st.error(f"Could not save comparison. {exc}")
    try:
        evaluations = store.list_evaluations(history.patient_key, run_id)
    except (OSError, ValueError) as exc:
        st.error(f"Could not read comparisons. {exc}")
        return None
    if not review:
        evaluations = [item for item in evaluations if _visible_comparison(item["evaluation_selector"], selector)]
    current_scope = next((item for item in evaluations if item["evaluation_selector"]["state"] == asdict(selector)
                          and item["source_digest"] == state.source_digest
                          and not item["evaluation_selector"]["full_reviewed_extract"]), None)
    archived = None
    if evaluations:
        choices = {item["evaluation_id"]: item for item in evaluations}
        scope_key = f"replay-evaluation-{scope}-{run_id}-{state.state_id}-{review}-{digest(list(choices))[:16]}"
        if compared or st.session_state.get(scope_key) not in choices:
            if st.session_state.get(scope_key) is not None:
                st.session_state[scope_key] = None

        def display_scope(key):
            if key is None:
                return "Active cutoff"
            scope = choices[key]["evaluation_selector"]["state"]
            suffix = f" · arrival {scope['arrival_cutoff']}" if scope["arrival_cutoff"] is not None else ""
            if choices[key]["evaluation_selector"]["full_reviewed_extract"]:
                suffix += " · full extract"
            return f"Day {scope['event_cutoff_day']}{suffix} · {key[:8]}"

        # Scope the widget to the current view so an old selection cannot survive a rewind.
        saved = st.selectbox("Comparison scope", [None, *choices], format_func=display_scope,
                             key=scope_key)
        archived = choices.get(saved)
    evaluation = archived or current_scope
    if evaluation:
        if evaluation["status"] == ComparisonStatus.MATCHED:
            agreement = "Agreement" if evaluation["agreement"] else "Disagreement"
            st.write(f"**{agreement}:** {LABELS[evaluation['target_label']]} on day {evaluation['target_day']} "
                     f"· {evaluation['gap_days']} days after issuance")
        elif evaluation["status"] == ComparisonStatus.NONE_IN_EXTRACT:
            st.info("No later usable record was found in the reviewed extract.")
        else:
            st.info("No later usable record is visible at this comparison cutoff.")
        if evaluation["skipped_conflicts"]:
            st.caption("Skipped conflicting days · " + ", ".join(str(day["day"]) for day in evaluation["skipped_conflicts"]))
        with st.expander("Subsequent evidence and provenance"):
            if evaluation["target_observations"]:
                _evidence_table(evaluation["target_observations"], supporting=evaluation["target_observation_ids"], provenance=True)
            st.json({key: value for key, value in evaluation.items() if key != "target_observations"})
    return evaluation


def _visible_comparison(comparison, active_selector):
    scope = comparison["state"]
    return not comparison["full_reviewed_extract"] and _within_cutoff(
        active_selector, scope["event_cutoff_day"], scope["arrival_cutoff"],
    )


def _choose_publication(history, root, assets, list_publications, get_patient, scope):
    if not st.checkbox("Choose a same-patient lakehouse publication", key=f"replay-show-publication-{scope}"):
        return None, None
    publication = None
    try:
        publications = list_publications(root, assets)
        selected = publications[(publications["project_id"] == LUAD)
                                & (publications["participant_id"] == history.patient_key.patient_id)
                                & (publications["source_label"] == "")]
        choices = {row.bundle_id: row.published_at for row in selected.itertuples()}
        if not choices:
            st.info("No same-patient GDC publication is available here.")
            return None, None
        options = [None, *choices]
        publication = st.selectbox("Context publication", options, key=f"replay-publication-{scope}-{digest(options)[:16]}",
                                   format_func=lambda key: f"{choices[key]} · {key[:10]}" if key else "Choose a publication")
        if not publication:
            return None, None
        patient = get_patient(root, assets, history.patient_key.patient_id, publication)
        if (patient.cohort_id != LUAD or patient.patient_id != history.patient_key.patient_id
                or patient.publication_id != publication or patient.simulated):
            raise ValueError("Publication does not match the selected real patient.")
    except (OSError, RuntimeError, ValueError) as exc:
        st.info(f"Publication context unavailable. {exc}")
        return publication, None
    return publication, patient


def _xml_context(patient):
    st.caption("XML offsets keep their source definitions. Their equivalence to the TSV replay day is unverified.")
    events = patient.timeline["events"]
    st.write(f"**Published XML context:** {len(events)} explicit offsets · "
             f"{len(patient.timeline['undated_records'])} undated records")
    if events:
        st.dataframe([{"Offset": event["day"], "Event": event["label"], "Time origin": event["time_origin"],
                       "Source record": event["source_record_id"]} for event in events], hide_index=True, width="stretch")
    if patient.timeline["undated_records"]:
        with st.expander("Undated XML records"):
            st.dataframe(patient.timeline["undated_records"], hide_index=True, width="stretch")
    with st.expander("Publication identity"):
        st.code(patient.publication_id)


def _cox_context(history, path, scope):
    if not st.checkbox("Show archived diagnosis-origin Cox output", key=f"replay-show-cox-{scope}"):
        return
    try:
        records = [row for row in _read_cox(path, path.stat().st_mtime_ns)
                   if row["cohort_id"] == LUAD and row["patient_id"] == history.patient_key.patient_id]
    except (OSError, ValueError) as exc:
        st.info(f"Archived Cox output unavailable. {exc}")
        return
    if not records:
        st.info("The model archive has no output for this patient.")
        return
    outputs = {row["model"]["version"]: row for row in records}
    version = st.selectbox("Archived output version", outputs, key=f"replay-cox-{history.revision}")
    row = outputs[version]
    snapshot = row["input_snapshot"]
    st.caption(f"Overall survival from recorded diagnosis · {row['mode']} · input snapshot {snapshot['snapshot_id']}")
    st.caption(f"Model input archive · {snapshot['archive_name']} · SHA-256 {snapshot['archive_sha256']}")
    if row["status"] == "unavailable":
        st.info(row["reason"])
    else:
        curve = row["survival_curve"]
        fig = go.Figure(go.Scatter(x=curve["days"], y=curve["probabilities"], mode="lines",
                                   line={"shape": "hv", "color": "#128479"}))
        fig.update_layout(height=280, margin={"t": 10, "b": 30}, xaxis_title="Days from recorded diagnosis",
                          yaxis={"title": "Estimated overall survival", "range": [0, 1.02], "tickformat": ".0%"})
        st.plotly_chart(fig, width="stretch", key=f"replay-cox-curve-{row['prediction_id']}")


def _timeline_horizon(day, clock):
    # Preassigned bands let both timelines start at a meaningful, source-independent scale.
    band = 30 if clock == Clock.SIMULATED else 730
    return band * (day // band + 1)


def _set_cutoff(control):
    st.session_state["replay-cutoff"] = st.session_state[control]


def _cutoff_default(key, day):
    # A remounted widget needs its actual day as the default. An existing
    # widget receives an explicit update if the other control moved the day.
    if key not in st.session_state:
        return day
    if st.session_state[key] != day:
        st.session_state[key] = day
    return None


def _cutoff_controls(history, mode, scope):
    initial_day = 10 if mode == SYNTHETIC else (31 if history.patient_key.patient_id == "TCGA-05-5420" else 0)
    day = st.session_state.setdefault("replay-cutoff", initial_day)
    horizon = _timeline_horizon(day, history.clock)
    if st.session_state.get("replay-timeline-horizon") != horizon:
        st.session_state["replay-timeline-horizon"] = horizon
        st.session_state["replay-timeline-version"] = st.session_state.get("replay-timeline-version", 0) + 1
    timeline_version = st.session_state["replay-timeline-version"]
    day_key, slider_key = f"replay-day-{scope}", f"replay-day-slider-{scope}-{timeline_version}"
    timeline, exact, policy_col = st.columns([3, 1, 2])
    timeline.slider("Clinical timeline", min_value=0, max_value=horizon, value=_cutoff_default(slider_key, day),
                    key=slider_key, on_change=_set_cutoff, args=(slider_key,))
    exact.number_input("Clinical cutoff day", min_value=0, step=1, value=_cutoff_default(day_key, day), key=day_key,
                       on_change=_set_cutoff, args=(day_key,))
    policy_name = policy_col.selectbox("Evidence policy", list(POLICIES), key=f"replay-policy-{scope}")
    arrival = None
    if mode == SYNTHETIC:
        arrival = st.slider("Simulated arrival cutoff", 0, history.deliveries[-1].sequence, 1, key=f"replay-arrival-{scope}")
        if arrival >= 6:
            st.caption("Arrival 6 was delivered twice. The duplicate did not add evidence.")
    return day, arrival, policy_name


def _review_context(section, review, history, state, assets, root, list_publications, get_patient, scope):
    if not review:
        st.info("Open Retrospective review to inspect unaligned examinations and full source records.")
        return
    if history.clock == Clock.SIMULATED:
        with st.expander("Complete synthetic delivery log", expanded=True):
            st.dataframe([{"Arrival": delivery.sequence, "Action": delivery.action,
                           "Day": delivery.observation.day, "Recorded label": _value(asdict(delivery.observation)),
                           "Source row": delivery.observation.source_ref.row, "Supersedes": delivery.supersedes_id}
                          for delivery in history.deliveries], hide_index=True, width="stretch")
        return
    publication, patient = _choose_publication(history, root, assets, list_publications, get_patient, scope)
    if section == "Anatomy and imaging":
        from vht_replay_imaging import render_studies

        render_studies(history.patient_key, state.selector.event_cutoff_day, assets, publication, patient, scope)
        return
    st.subheader("Retrospective source records")
    if patient is not None:
        _xml_context(patient)
    with st.expander("Full TSV inventory"):
        _evidence_table([asdict(row) for row in history.observations], provenance=True)
    _cox_context(history, assets.parent / "ML/exports/survival_predictions.json", scope)


def _luad_dataset(assets):
    archive = assets.parent / "ML/survival_demo/data/raw" / ARCHIVE_NAME
    try:
        stat = archive.stat()
        return _read_archive(archive, stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError, tarfile.TarError) as exc:
        st.error(f"Frozen LUAD archive unavailable. {exc}")
        return None


def _analysis_root(assets):
    return Path(os.environ.get("VHT_REPLAY_ROOT", assets.parent / "data/vht-replay"))


def render_cohort_research(assets):
    from vht_cohort_view import render_cohort_view

    dataset = _luad_dataset(assets)
    if dataset is not None:
        render_cohort_view(_analysis_root(assets), dataset, POLICIES, REASONS)


def render_patient_evolution(assets, root, list_publications, get_patient, *, archive_available=True):
    st.title("Patient evolution")
    handoff = st.session_state.pop("replay-cohort-handoff", None)
    if handoff:
        st.session_state["replay-mode"] = REAL
        st.session_state["replay-visibility"] = RESTRICTED
        st.session_state["replay-section"] = "Clinical evidence"
        st.session_state.pop("replay-scope", None)
    store = AnalysisStore(_analysis_root(assets))
    source_col, view_col, layout_col = st.columns([2, 2, 1])
    mode = source_col.radio("Replay source", [REAL, SYNTHETIC], index=0 if archive_available else 1,
                            horizontal=True, key="replay-mode")
    if st.session_state.get("replay-return-to-cohort"):
        st.button("Return to cohort research", on_click=_return_to_cohort)
    review = view_col.radio("Information scope", [RESTRICTED, RETROSPECTIVE], key="replay-visibility") == RETROSPECTIVE
    presentation = layout_col.radio("Presentation", [COORDINATED, "Tabular"], key="replay-presentation")
    if review:
        st.warning("Retrospective review can show later evidence and unaligned records. Computation still uses the active cutoff.")
    dataset = None
    if mode == SYNTHETIC:
        history = synthetic_history()
        st.warning("Synthetic fixture · simulated arrivals and corrections for invented patient SYNTHETIC-01.")
    else:
        dataset = _luad_dataset(assets)
        if dataset is None:
            return
        patients = list(dataset.histories)
        if handoff:
            st.session_state["replay-patient"] = handoff[0]
        patient = st.selectbox("LUAD patient", patients, index=0 if handoff else patients.index("TCGA-05-5420"),
                               key="replay-patient")
        history = dataset.histories[patient]
        st.caption("Recorded event order · retrospective source offsets. Historical information availability is unknown.")
    selection = (history.patient_key, history.revision, history.source_digest, history.clock)
    if st.session_state.get("replay-scope") != selection:
        for key in SCOPED_SELECTIONS:
            st.session_state.pop(f"replay-{key}", None)
        st.session_state["replay-scope"] = selection
        st.session_state["replay-scope-version"] = st.session_state.get("replay-scope-version", 0) + 1
    scope = st.session_state["replay-scope-version"]
    if handoff:
        st.session_state["replay-cutoff"] = handoff[1]
        st.session_state[f"replay-policy-{scope}"] = handoff[2]
    day, arrival, policy_name = _cutoff_controls(history, mode, scope)
    policy = POLICIES[policy_name]
    selector = StateSelector.for_history(history, day, arrival)
    state = project(selector, history)
    decision = resolve(state, policy)
    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(border=True):
        if st.button("Pin active cutoff and policy"):
            st.session_state["replay-pin"] = (selector, policy_name)
        pinned = st.session_state.get("replay-pin")
        reference = None
        if pinned and (review or _within_cutoff(selector, pinned[0].event_cutoff_day, pinned[0].arrival_cutoff)):
            reference = project(pinned[0], history)
        active_column, reference_column = st.columns(2) if reference else (st.container(), None)
        with active_column:
            st.subheader(f"Active state · day {day}")
            _summary(state, decision)
        if reference_column is not None:
            with reference_column:
                st.subheader(f"Pinned state · day {reference.selector.event_cutoff_day}")
                st.caption(pinned[1])
                _summary(reference, resolve(reference, POLICIES[pinned[1]]))
                with st.expander("Pinned evidence"):
                    _evidence_table([asdict(row) for row in reference.observations],
                                    supporting=reference.status_evidence.contributing_ids, provenance=True)
                st.button("Clear pinned state", on_click=st.session_state.pop, args=("replay-pin", None))
    with right, st.container(border=True):
        st.subheader("Forecast and comparison")
        st.caption("Uses the last eligible recorded label to forecast the next usable dated recorded status. "
                   "Research baseline for recorded labels; clinical progression is outside this endpoint.")
        if st.button("Run persistence baseline", disabled=not decision.eligible, type="primary",
                     key=f"replay-issue-{state.state_id}-{policy.key}"):
            try:
                issued = store.issue(prepare_request(state, policy), selector, history, policy, dataset=dataset)
                st.session_state["replay-selected-run"] = issued["run_id"]
                st.success("Issued run saved.")
            except (OSError, ValueError) as exc:
                st.error(f"Could not save the issued run. {exc}")
    try:
        runs = store.list_runs(history.patient_key)
    except (OSError, ValueError) as exc:
        st.error(f"Could not read saved runs. {exc}")
        runs = []
    run, evaluation = _saved_run(store, history, state, runs, dataset, review, scope)
    sections = ["Clinical evidence", "Anatomy and imaging", "Source context"] if mode == REAL else ["Clinical evidence", "Source context"]
    if "replay-section" in st.session_state and st.session_state["replay-section"] not in sections:
        st.session_state["replay-section"] = sections[0]
    section = st.radio("Patient workspace", sections, horizontal=True, key="replay-section")
    if section == "Clinical evidence":
        _active_evidence(state, presentation == COORDINATED, reference, run, evaluation)
        with st.expander("State and source provenance"):
            st.json({"state_id": state.state_id, "selector": asdict(selector), "source_digest": state.source_digest,
                     "decision": asdict(decision)})
    else:
        _review_context(section, review, history, state, assets, root, list_publications, get_patient, scope)


def _return_to_cohort():
    st.session_state.pop("replay-return-to-cohort", None)
    st.session_state["vht-workspace"] = "Cohort research"
