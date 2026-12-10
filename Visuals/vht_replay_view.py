"""Interactive cutoff replay in the existing research dashboard."""

from dataclasses import asdict, replace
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
from vht_patient_workspace import (
    COHORT, RESTRICTED, RETROSPECTIVE, PublicationCase, ReplayCase, ReplayEntry, render_patient_header,
)

from vht_workspace import availability_panel, render_navigation

REAL = "TCGA-LUAD records"
SYNTHETIC = "Synthetic fixture"
COORDINATED = "Coordinated"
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
MAX_CUTOFF_DAY = 2**53 - 1  # Largest integer representable by the browser controls.
SCOPED_SELECTIONS = ("cutoff", "pin", "selected-run", "comparison-selection", "study-selection",
                     "timeline-horizon", "timeline-version")


@st.cache_data(show_spinner=False, max_entries=2)
def _read_archive(path, size, modified_ns):
    return load_luad_archive(path)


@st.cache_data(show_spinner=False, max_entries=2)
def _read_cox(path, modified_ns):
    from lakehouse_poc.lakehouse.predictions import load_export

    return load_export(path)


def _value(row):
    return LABELS.get(row["normalized_value"], row["value_status"].capitalize())


def _evidence_table(rows, *, supporting=(), conflicts=(), incompatible=(), provenance=False):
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
        elif row["observation_id"] in incompatible:
            role = "Incompatible evidence"
        elif row["day"] is None:
            role = f"{row['day_status'].capitalize()} source day"
        else:
            role = row["value_status"].capitalize()
        summary = {"Day": row["day"], "Recorded label": _value(row), "Role": role, "Source row": ref["row"]}
        if provenance:
            summary.update({"Source day": row["raw_day"], "Raw value": row["raw_value"],
                            "Value status": row["value_status"], "Source": ref["member"],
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


def _timeline(state, rows, selected_id, conflicts, reference, run):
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
    domain_day = max(cutoff, issued_day or 0, reference.selector.event_cutoff_day if reference else 0)
    horizon = _timeline_horizon(domain_day, state.selector.clock_mode)
    fig.update_layout(height=245, margin={"t": 15, "l": 12, "r": 20, "b": 24},
                      xaxis={"title": "Clinical day from recorded diagnosis", "range": [-horizon * .02, horizon],
                             "fixedrange": True},
                      yaxis={"type": "category", "categoryorder": "array", "categoryarray": [
                          "Issued run", "Pinned cutoff", "Active cutoff", *reversed(colors)],
                             "fixedrange": True}, showlegend=False)
    st.plotly_chart(fig, width="stretch", key="replay-timeline")


def _active_evidence(state, *, detailed=False, coordinated=False, reference=None, run=None):
    evidence = state.status_evidence
    choices = {row.observation_id: asdict(row) for row in state.observations}
    selected_id = None
    st.subheader("Clinical evidence" if detailed else "Evidence at the active cutoff")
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
        _timeline(state, choices.values(), selected_id, conflicts, reference, run)
    _evidence_table(choices.values(), supporting=evidence.contributing_ids, conflicts=conflicts,
                    incompatible=evidence.incompatible_ids, provenance=detailed)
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


def _run_matches_history(run, history):
    return (run["issued_state"]["selector"]["patient_revision"] == history.revision
            and run["request"]["source_digest"] == history.source_digest)


def _save_run_selection(run_id, review):
    ui = st.session_state
    ui["replay-selected-run"] = run_id
    if not review:
        ui["replay-restricted-entry"] = replace(ui["replay-restricted-entry"], run_id=run_id)


def _evolution_run(store, history, state, review):
    """Read only the selected run for the shared summary and optional timeline marker."""
    ui = st.session_state
    requested = ui.get("replay-selected-run")
    if requested is None:
        return None
    try:
        run = store.get_run(history.patient_key, requested)
    except FileNotFoundError:
        _save_run_selection(None, review)
        return None
    except (OSError, ValueError) as exc:
        st.error(f"Could not read the selected run. {exc}")
        return None
    restoring = ui.pop("replay-restoring-run", False)
    compatible = _run_matches_history(run, history)
    if (not review and not _can_compare(run, state.selector)) or (restoring and not compatible):
        _save_run_selection(None, review)
        return None
    return run if compatible else None


def _saved_run(store, history, state, runs, dataset, review, scope, *, allow_evaluation):
    if not review:
        runs = [run for run in runs if _can_compare(run, state.selector)]
    by_id = {run["run_id"]: run for run in runs}
    selected = st.session_state.get("replay-selected-run")
    if st.session_state.pop("replay-restoring-run", False) and selected in by_id:
        previous = by_id[selected]
        if not _run_matches_history(previous, history):
            selected = None
    if selected not in by_id:
        selected = None
        _save_run_selection(None, review)
    if not runs:
        st.caption("No saved runs in this view.")
        return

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
        _save_run_selection(run_id, review)
        if run_id not in by_id:
            return
        run = by_id[run_id]
        issued = run["issued_state"]["selector"]
        st.write(f"**Issued output:** {LABELS[run['output']]} · day {issued['event_cutoff_day']}")
        if issued["arrival_cutoff"] is not None:
            st.caption(f"Issued at simulated arrival {issued['arrival_cutoff']}")
        matching_revision = _run_matches_history(run, history)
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
        st.markdown("**Saved forecast evaluations**")
        _comparison(store, history, state, run, dataset, review, scope, allow_evaluation=allow_evaluation)


def _comparison(store, history, state, run, dataset, review, scope, *, allow_evaluation):
    selector = state.selector
    run_id = run["run_id"]
    compared = False
    if allow_evaluation:
        can_compare = _can_compare(run, selector)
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
    evaluations = [item for item in evaluations
                   if item["source_digest"] == state.source_digest
                   and item["evaluation_selector"]["state"]["patient_revision"] == selector.patient_revision
                   and (review or _visible_comparison(item["evaluation_selector"], selector))]
    current_scope = next((item for item in evaluations if item["evaluation_selector"]["state"] == asdict(selector)
                          and item["source_digest"] == state.source_digest
                          and not item["evaluation_selector"]["full_reviewed_extract"]), None)
    archived = None
    if evaluations:
        choices = {item["evaluation_id"]: item for item in evaluations}
        scope_key = f"replay-evaluation-{scope}-{run_id}-{state.state_id}-{review}-{digest(list(choices))[:16]}"
        ui = st.session_state
        if compared:
            ui[scope_key] = None
        elif scope_key not in ui:
            previous_key, previous_selection = ui.get("replay-comparison-selection", (None, None))
            if previous_key == scope_key and previous_selection in choices:
                ui[scope_key] = previous_selection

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
        ui["replay-comparison-selection"] = (scope_key, saved)
        archived = choices.get(saved)
    else:
        st.caption("No saved comparisons in this view.")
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


def _choose_publication(history, root, assets, scope):
    if not st.checkbox("Choose a same-patient lakehouse publication", key=f"replay-show-publication-{scope}"):
        return None, None
    publication = None
    try:
        from vht_publication_view import patient_view, publication_index

        publications = publication_index(root, assets)
        selected = publications[(publications["project_id"] == LUAD)
                                & (publications["participant_id"] == history.patient_key.patient_id)
                                & (publications["source_label"] == "")]
        choices = {row.bundle_id: row.published_at for row in selected.itertuples(index=False)}
        if len(choices) != len(selected):
            raise ValueError("Multiple rows declare the same publication identity.")
        if not choices:
            st.info("No same-patient GDC publication is available here.")
            return None, None
        options = [None, *choices]
        publication = st.selectbox("Context publication", options, key=f"replay-publication-{scope}-{digest(options)[:16]}",
                                   format_func=lambda key: f"{choices[key]} · {key[:10]}" if key else "Choose a publication")
        if not publication:
            return None, None
        case = PublicationCase(root, LUAD, history.patient_key.patient_id, publication, "")
        patient = patient_view(root, assets, case.patient, case.publication)
        if not case.matches(patient):
            raise ValueError("Publication does not match the selected real patient.")
    except (OSError, RuntimeError, ValueError) as exc:
        st.info(f"Publication context unavailable. {exc}")
        return publication, None
    return case, patient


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
    version = st.selectbox("Archived output version", outputs, key=f"replay-cox-{scope}")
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
    return min(MAX_CUTOFF_DAY, band * (day // band + 1))


def _valid_day(day):
    return type(day) is int and 0 <= day <= MAX_CUTOFF_DAY


def _set_cutoff(control, scope):
    ui = st.session_state
    day = ui.get(control)
    if ui.get("replay-scope-version") == scope and _valid_day(day):
        ui["replay-cutoff"] = day


def _cutoff_controls(history, mode, scope):
    initial_day = 10 if mode == SYNTHETIC else (31 if history.patient_key.patient_id == "TCGA-05-5420" else 0)
    day = st.session_state.get("replay-cutoff")
    if not _valid_day(day):
        day = st.session_state["replay-cutoff"] = initial_day
    horizon = _timeline_horizon(day, history.clock)
    if st.session_state.get("replay-timeline-horizon") != horizon:
        st.session_state["replay-timeline-horizon"] = horizon
        st.session_state["replay-timeline-version"] = st.session_state.get("replay-timeline-version", 0) + 1
    timeline_version = st.session_state["replay-timeline-version"]
    day_key, slider_key = f"replay-day-{scope}", f"replay-day-slider-{scope}-{timeline_version}"
    timeline, exact, policy_col = st.columns([3, 1, 2])
    # The canonical day owns both transient widgets, including after remounts.
    for key in (slider_key, day_key):
        if st.session_state.get(key) != day:
            st.session_state[key] = day
    timeline.slider("Clinical timeline", min_value=0, max_value=horizon,
                    key=slider_key, on_change=_set_cutoff, args=(slider_key, scope))
    exact.number_input("Clinical cutoff day", min_value=0, max_value=MAX_CUTOFF_DAY, step=1, value=None, key=day_key,
                       on_change=_set_cutoff, args=(day_key, scope))
    policy_key = f"replay-policy-{scope}"
    if st.session_state.get(policy_key) not in POLICIES:
        st.session_state[policy_key] = next(iter(POLICIES))
    policy_name = policy_col.selectbox("Evidence policy", list(POLICIES), key=policy_key)
    arrival = None
    if mode == SYNTHETIC:
        key = f"replay-arrival-{scope}"
        last_arrival = history.deliveries[-1].sequence
        saved = st.session_state.get(key)
        if type(saved) is not int or not 0 <= saved <= last_arrival:
            st.session_state[key] = 1
        arrival = st.slider("Simulated arrival cutoff", 0, last_arrival, key=key)
        if arrival >= 6:
            st.caption("Arrival 6 was delivered twice. The duplicate did not add evidence.")
    return day, arrival, policy_name


def _set_review(case, scope, enabled):
    if (st.session_state.get("replay-case") == case
            and st.session_state.get("replay-review-widget-scope") == scope):
        st.session_state["replay-visibility"] = RETROSPECTIVE if enabled else RESTRICTED


def _review_context(section, case, history, state, assets, root, scope, open_publication):
    if st.session_state.get("replay-review-case") != case:
        st.info("Retrospective review opens full source records and examinations with separate time references.")
        st.button("Enter retrospective review", on_click=_set_review, args=(case, scope, True), key=f"review-{scope}")
        return
    if history.clock == Clock.SIMULATED:
        with st.expander("Complete synthetic delivery log", expanded=True):
            st.dataframe([{"Arrival": delivery.sequence, "Action": delivery.action,
                           "Day": delivery.observation.day, "Recorded label": _value(asdict(delivery.observation)),
                           "Source row": delivery.observation.source_ref.row, "Supersedes": delivery.supersedes_id}
                          for delivery in history.deliveries], hide_index=True, width="stretch")
        return
    selected, patient = _choose_publication(history, root, str(assets), scope)
    if patient is not None:
        st.session_state["replay-reviewed-publication"] = selected
        if st.button("Open selected publication", key=f"open-publication-{scope}-{selected.publication}"):
            open_publication(case, selected, "Imaging" if section == "Anatomy and imaging" else "Clinical records")
    if section == "Anatomy and imaging":
        from vht_replay_imaging import render_studies

        publication = selected.publication if isinstance(selected, PublicationCase) else selected
        render_studies(history.patient_key, state.selector.event_cutoff_day, assets, publication, patient, scope)
        return
    st.subheader("Retrospective source records")
    if patient is not None:
        _xml_context(patient)
    with st.expander("Full TSV inventory"):
        _evidence_table([asdict(row) for row in history.observations], provenance=True)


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


def real_replay_case(assets, patient_id):
    dataset = _luad_dataset(assets)
    history = dataset.histories.get(patient_id) if dataset is not None else None
    return ReplayCase.from_history(history) if history is not None else None


def _restore_controls(entry, scope):
    st.session_state["replay-selected-run"] = entry.run_id
    st.session_state["replay-restoring-run"] = True
    if _valid_day(entry.day):
        st.session_state["replay-cutoff"] = entry.day
    if entry.arrival is not None:
        st.session_state[f"replay-arrival-{scope}"] = entry.arrival
    if entry.policy_key is not None:
        st.session_state[f"replay-policy-{scope}"] = next(
            name for name, policy in POLICIES.items() if policy.key == entry.policy_key)


def _valid_entry(entry, dataset):
    history = dataset.histories.get(entry.case.patient) if dataset is not None else None
    return (history is not None and ReplayCase.from_history(history) == entry.case
            and (entry.day is None or _valid_day(entry.day))
            and entry.arrival is None
            and (entry.policy_key is None or any(policy.key == entry.policy_key for policy in POLICIES.values())))


def _reset_replay_case():
    ui = st.session_state
    for key in (*SCOPED_SELECTIONS, "case", "scope", "review-case", "review-widget-scope",
                "restricted-entry", "restore-restricted", "restoring-run"):
        ui.pop(f"replay-{key}", None)
    ui["replay-visibility"] = RESTRICTED


def render_patient_evolution(assets, root, *, archive_available, entry, open_publication):
    ui = st.session_state
    ui.pop("replay-reviewed-publication", None)
    dataset = None
    if entry is not None:
        dataset = _luad_dataset(assets)
        ui["replay-mode"] = REAL
        ui["replay-section"] = "Evolution"
        _reset_replay_case()
        if _valid_entry(entry, dataset):
            ui["replay-patient"] = entry.case.patient
        else:
            st.warning("The requested replay patient, source revision or policy is unavailable. Select a case to continue.")
            ui["replay-patient"] = None
            entry = None

    mode = st.sidebar.radio("Replay collection", [REAL, SYNTHETIC], index=0 if archive_available else 1, key="replay-mode")
    if ui.get("replay-return-to-cohort"):
        st.sidebar.button("Return to cohort research", on_click=_return_to_cohort)
    if mode == SYNTHETIC:
        ui.pop("replay-patient", None)
        history = synthetic_history()
    else:
        if dataset is None:
            dataset = _luad_dataset(assets)
        if dataset is None:
            return
        patients = list(dataset.histories)
        if ui.get("replay-patient") is not None and ui["replay-patient"] not in dataset.histories:
            ui["replay-patient"] = None
        patient = st.sidebar.selectbox("LUAD patient", patients, index=None, key="replay-patient",
                                       placeholder="Search or choose a patient")
        if patient is None:
            _reset_replay_case()
            ui.pop("replay-section", None)
            st.title("Patient replay")
            st.info("Choose a patient from the frozen LUAD source.")
            return
        history = dataset.histories[patient]
    case = ReplayCase.from_history(history)
    selection = (history.patient_key, history.revision, history.source_digest, history.clock)
    if ui.get("replay-scope") != selection:
        _reset_replay_case()
        ui["replay-scope"] = selection
        ui["replay-scope-version"] = ui.get("replay-scope-version", 0) + 1
    ui["replay-case"] = case
    scope = ui["replay-scope-version"]
    context = st.container()
    sections = ["Overview", "Evolution", "Anatomy and imaging", "Clinical evidence",
                "Models and outputs", "History and provenance"]
    if mode == SYNTHETIC:
        sections.remove("Anatomy and imaging")
        if ui.get("replay-section") not in sections:
            ui["replay-section"] = "Evolution"
    section = render_navigation("replay-section", sections=sections)
    day_controls = st.container()
    scope_column, layout_column = st.columns([2, 1], gap="small")
    visibility = scope_column.radio("Information scope", [RESTRICTED, RETROSPECTIVE], horizontal=True, key="replay-visibility")
    review = visibility == RETROSPECTIVE
    restore = ui.pop("replay-restore-restricted", False)
    if review:
        if ui.get("replay-review-case") != case:
            ui["replay-review-version"] = ui.get("replay-review-version", 0) + 1
        ui["replay-review-case"] = case
        st.warning("Retrospective review can show later evidence and separate examinations. Computation uses the active cutoff.")
        saved = ui.get("replay-restricted-entry")
        if saved and saved.case == case:
            arrival_label = f", arrival {saved.arrival}" if saved.arrival is not None else ""
            scope_column.caption(f"Return restores restricted day {saved.day}{arrival_label} and its evidence policy.")
    elif ui.pop("replay-review-case", None) == case or restore:
        saved = ui.get("replay-restricted-entry")
        if saved and saved.case == case:
            _restore_controls(saved, scope)
        ui.pop("replay-study-selection", None)
    if entry:
        _restore_controls(entry, scope)
    presentation = layout_column.radio("Presentation", [COORDINATED, "Tabular"], horizontal=True, key="replay-presentation")
    review_scope = f"{scope}-{ui.get('replay-review-version', 0)}"
    ui["replay-review-widget-scope"] = review_scope
    if review:
        scope_column.button("Return to cutoff-restricted replay", on_click=_set_review, args=(case, review_scope, False),
                            key=f"leave-review-{review_scope}")
    with context:
        render_patient_header(case.patient, case.cohort, "Synthetic fixture" if mode == SYNTHETIC else "Frozen LUAD extract", visibility)
        if mode == SYNTHETIC:
            st.warning("Synthetic fixture with fictional observations and simulated arrivals.")
        else:
            st.caption("Recorded event order measured from diagnosis. Historical information availability is unknown.")

    with day_controls:
        day, arrival, policy_name = _cutoff_controls(history, mode, scope)
    policy = POLICIES[policy_name]
    if not review:
        previous = ui.get("replay-restricted-entry")
        selected_run = previous.run_id if previous and previous.case == case else None
        ui["replay-restricted-entry"] = ReplayEntry(case, day, arrival, policy.key, run_id=selected_run)
    selector = StateSelector.for_history(history, day, arrival)
    state = project(selector, history)
    decision = resolve(state, policy)
    if section == "Overview":
        _replay_overview(state, decision, policy_name)
        return
    if section == "Clinical evidence":
        _active_evidence(state, detailed=True)
        return
    if section == "Anatomy and imaging":
        _review_context(section, case, history, state, assets, str(root), review_scope, open_publication)
        return

    store = AnalysisStore(_analysis_root(assets))
    if section == "Models and outputs":
        with st.container(border=True):
            st.markdown(f"**Active state · day {day}**")
            _summary(state, decision)
            st.caption(f"{policy_name} · {len(state.status_evidence.contributing_ids)} supporting observation(s)")
        _forecast_issue(store, history, state, decision, policy, dataset)
        _saved_history(store, history, state, dataset, review, scope, allow_evaluation=True)
        if review and mode == REAL:
            _cox_context(history, assets.parent / "ML/exports/survival_predictions.json", review_scope)
        elif mode == REAL:
            st.caption("Archived diagnosis-origin Cox outputs are available in retrospective review.")
            st.button("Enter retrospective review", on_click=_set_review, args=(case, review_scope, True),
                      key=f"review-{review_scope}")
        return

    if section == "History and provenance":
        _state_provenance(state, decision)
        st.subheader("Saved computational records")
        _saved_history(store, history, state, dataset, review, scope, allow_evaluation=False)
        _section_link("Models and outputs")
        _review_context(section, case, history, state, assets, str(root), review_scope, open_publication)
        return

    pinned = _visible_pin(history, state.selector, review)
    reference = project(pinned[0], history) if pinned else None
    run = _evolution_run(store, history, state, review)
    _active_evidence(state, coordinated=presentation == COORDINATED, reference=reference, run=run)
    _state_comparison(state, decision, policy_name, reference, pinned[1] if pinned else None)
    links = st.columns(2)
    with links[0]:
        _section_link("Clinical evidence")
    with links[1]:
        if run:
            issued = run["issued_state"]["selector"]
            st.caption(f"Selected forecast · {LABELS[run['output']]} · issued day {issued['event_cutoff_day']}")
        _section_link("Models and outputs")


def _visible_pin(history, active, review):
    pinned = st.session_state.get("replay-pin")
    if pinned is None:
        return None
    selector, policy_name = pinned
    compatible = (isinstance(selector, StateSelector) and selector.patient_key == history.patient_key
                  and selector.patient_revision == history.revision and selector.clock_mode == history.clock
                  and policy_name in POLICIES)
    if compatible and (review or _within_cutoff(active, selector.event_cutoff_day, selector.arrival_cutoff)):
        return pinned
    return None


def _open_section(section):
    st.session_state["replay-section"] = section


def _section_link(section):
    st.button(f"Open {section}", on_click=_open_section, args=(section,))


def _remember_pin(selector, policy_name):
    st.session_state["replay-pin"] = (selector, policy_name)


def _comparison_values(state, decision, policy_name):
    selector, evidence = state.selector, state.status_evidence
    values = {"Clinical cutoff": f"Day {selector.event_cutoff_day}"}
    if selector.arrival_cutoff is not None:
        values["Simulated arrival cutoff"] = str(selector.arrival_cutoff)
    status = LABELS.get(evidence.candidate_label, "No usable dated label")
    if evidence.conflict:
        status = "Conflicting observations"
    values.update({
        "Evidence policy": policy_name,
        "Recorded tumor status": status,
        "Supporting evidence day": f"Day {evidence.latest_day}" if evidence.latest_day is not None else "Unavailable",
        "Evidence age": f"{evidence.age_days} days" if evidence.age_days is not None else "Unavailable",
        "Computational eligibility": "Eligible" if decision.eligible else f"Ineligible · {REASONS[decision.primary_reason]}",
    })
    return values


def _state_comparison(state, decision, policy_name, reference, reference_policy):
    st.subheader(f"Active state · day {state.selector.event_cutoff_day}")
    st.caption("The active state follows the current cutoff and policy. A pinned reference keeps its settings "
               "as you change the active controls. Pinning runs no model and creates no forecast.")
    pin_label = "Replace pinned reference with current state" if reference else "Pin current state for comparison"
    if reference is None:
        _summary(state, decision)
        st.button(pin_label, on_click=_remember_pin, args=(state.selector, policy_name))
        return

    st.subheader("Pinned reference")
    pinned_decision = resolve(reference, POLICIES[reference_policy])
    active_values = _comparison_values(state, decision, policy_name)
    pinned_values = _comparison_values(reference, pinned_decision, reference_policy)
    with st.container(key="replay-pin-comparison"):
        st.html("""
        <style>
        .st-key-replay-pin-comparison table {
            width: 100%;
            table-layout: fixed;
        }
        .st-key-replay-pin-comparison thead th:first-child { width: 28%; }
        .st-key-replay-pin-comparison thead th:nth-child(n+2) { width: 36%; }
        .st-key-replay-pin-comparison :is(th, td),
        .st-key-replay-pin-comparison :is(th, td) [data-testid="stMarkdownContainer"] {
            white-space: normal;
            overflow-wrap: anywhere;
        }
        </style>
        """)
        st.table({
            "Property": list(active_values),
            "Pinned reference": [pinned_values[key] for key in active_values],
            "Active state": list(active_values.values()),
        }, hide_index=True, hide_header=False)
    changed = [key for key in ("Clinical cutoff", "Simulated arrival cutoff", "Evidence policy")
               if active_values.get(key) != pinned_values.get(key)]
    same_observations = state.observation_ids == reference.observation_ids
    same_status = active_values["Recorded tumor status"] == pinned_values["Recorded tumor status"]
    if not changed and same_observations:
        st.caption("No differences between the active state and pinned reference.")
    else:
        if changed == ["Evidence policy"]:
            notes = ["Only the evidence policy changed."]
        else:
            notes = [f"{', '.join(changed)} changed."] if changed else []
        if same_observations and same_status:
            notes.append("The visible observations and recorded status are unchanged.")
        else:
            notes.append("The visible observations are unchanged." if same_observations else "The visible observations changed.")
            notes.append("The recorded status is unchanged." if same_status else "The recorded status changed.")
        if active_values["Computational eligibility"] != pinned_values["Computational eligibility"]:
            notes.append("Eligibility differs between the two configurations." if decision.eligible != pinned_decision.eligible
                         else "The reasons for ineligibility differ.")
        st.caption(" ".join(notes))
    with st.expander("Pinned evidence"):
        evidence = reference.status_evidence
        conflicts = evidence.contributing_ids if evidence.conflict else ()
        _evidence_table([asdict(row) for row in reference.observations], supporting=evidence.contributing_ids,
                        conflicts=conflicts, incompatible=evidence.incompatible_ids, provenance=True)
    replace_control, clear_control = st.columns(2)
    replace_control.button(pin_label, on_click=_remember_pin, args=(state.selector, policy_name))
    clear_control.button("Clear pinned reference", on_click=st.session_state.pop, args=("replay-pin", None))


def _replay_overview(state, decision, policy_name):
    st.subheader(f"Active state · day {state.selector.event_cutoff_day}")
    _summary(state, decision)
    evidence = state.status_evidence
    conflicts = state.status_days[-1].observation_ids if evidence.conflict else ()
    supporting = set(evidence.contributing_ids) | set(conflicts)
    if supporting:
        with st.expander("Supporting clinical evidence"):
            _evidence_table([asdict(row) for row in state.observations if row.observation_id in supporting],
                            supporting=evidence.contributing_ids, conflicts=conflicts, provenance=True)
    availability_panel([
        ("Clinical evidence", f"{len(state.observations)} visible observation(s)"),
        ("Evidence policy", policy_name),
        ("Executable baseline", "Eligible to run" if decision.eligible else "Ineligible at this cutoff"),
    ])
    _section_link("Evolution")


def _forecast_issue(store, history, state, decision, policy, dataset):
    st.subheader("Executable persistence baseline")
    st.caption("Uses the last eligible recorded label to forecast the next usable dated recorded status. "
               "Research baseline for recorded labels; clinical progression is outside this endpoint.")
    if st.button("Run persistence baseline", disabled=not decision.eligible, type="primary",
                 key=f"replay-issue-{state.state_id}-{policy.key}"):
        try:
            issued = store.issue(prepare_request(state, policy), state.selector, history, policy, dataset=dataset)
            st.session_state["replay-selected-run"] = issued["run_id"]
            st.success("Issued run saved.")
        except (OSError, ValueError) as exc:
            st.error(f"Could not save the issued run. {exc}")


def _saved_history(store, history, state, dataset, review, scope, *, allow_evaluation):
    try:
        runs = store.list_runs(history.patient_key)
    except (OSError, ValueError) as exc:
        st.error(f"Could not read saved runs. {exc}")
        runs = []
    _saved_run(store, history, state, runs, dataset, review, scope, allow_evaluation=allow_evaluation)


def _state_provenance(state, decision):
    with st.expander("State and source provenance"):
        st.json({"state_id": state.state_id, "selector": asdict(state.selector), "source_digest": state.source_digest,
                 "decision": asdict(decision)})


def _return_to_cohort():
    st.session_state.pop("replay-return-to-cohort", None)
    st.session_state["vht-workspace"] = COHORT
