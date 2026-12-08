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
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, LUAD, Clock, Label, load_luad_archive, synthetic_history
from lakehouse_poc.vht_replay.records import AnalysisStore
from lakehouse_poc.vht_replay.state import StateSelector, project, source_inventory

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
SCOPED_WIDGETS = ("day", "arrival", "policy", "pin", "run", "publication", "show-publication", "show-cox")


@st.cache_data(show_spinner=False, max_entries=2)
def _read_archive(path, size, modified_ns):
    return load_luad_archive(path)


@st.cache_data(show_spinner=False, max_entries=2)
def _read_cox(path, modified_ns):
    from lakehouse_poc.lakehouse.predictions import load_export

    return load_export(path)


def _value(row):
    return LABELS.get(row["normalized_value"], row["value_status"].capitalize())


def _evidence_table(rows, *, supporting=(), conflicts=()):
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
        table.append({"Day": row["day"], "Source day": row["raw_day"], "Recorded label": _value(row),
                      "Raw value": row["raw_value"], "Role": role, "Source": ref["member"],
                      "Source row": ref["row"], "Follow-up ID": ref["follow_up_id"],
                      "Observation ID": row["observation_id"]})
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
    if run is not None and _can_compare(run, state.selector):
        issued_day = run["issued_state"]["selector"]["event_cutoff_day"]
        fig.add_scatter(x=[issued_day], y=["Issued run"], mode="markers",
                        marker={"symbol": "diamond", "color": "#425a8a", "size": 12})
    if evaluation and evaluation["target_day"] is not None:
        fig.add_scatter(x=[evaluation["target_day"]], y=["Comparison target"], mode="markers",
                        marker={"symbol": "square", "color": "#84600c", "size": 11})
    fig.update_layout(height=280, margin={"t": 18, "l": 12, "r": 20, "b": 24},
                      xaxis_title="Clinical day from recorded diagnosis", yaxis_type="category", showlegend=False)
    st.plotly_chart(fig, width="stretch", key=f"replay-timeline-{state.state_id}")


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
        ref = choices[selected_id]["source_ref"]
        st.caption(f"Selected source · {ref['member']}, line {ref['row']} · follow-up ID {ref['follow_up_id'] or 'missing'}")


def _return_to_run(run):
    issued = run["issued_state"]["selector"]
    st.session_state["replay-day"] = issued["event_cutoff_day"]
    if issued["arrival_cutoff"] is not None:
        st.session_state["replay-arrival"] = issued["arrival_cutoff"]
    for name, policy in POLICIES.items():
        if asdict(policy) == run["policy"]:
            st.session_state["replay-policy"] = name
            break


def _can_compare(run, selector):
    issued = run["issued_state"]["selector"]
    arrival = issued["arrival_cutoff"]
    return (selector.event_cutoff_day >= issued["event_cutoff_day"]
            and (arrival is None or selector.arrival_cutoff >= arrival))


def _saved_run(store, history, state, runs, dataset):
    st.subheader("Saved runs")
    if not runs:
        st.caption("No saved runs for this patient.")
        return None, None
    by_id = {run["run_id"]: run for run in runs}

    def run_label(run_id):
        if run_id is None:
            return "Choose a run"
        previous = by_id[run_id]
        day = previous["issued_state"]["selector"]["event_cutoff_day"]
        return f"Day {day} · {LABELS[previous['output']]} · {previous['policy']['policy_id']} · {run_id[:10]}"

    run_id = st.selectbox("Issued run", [None, *by_id], format_func=run_label, key="replay-run")
    if run_id is None:
        return None, None
    run = by_id[run_id]
    issued = run["issued_state"]["selector"]
    st.write(f"**Issued output:** {LABELS[run['output']]} · day {issued['event_cutoff_day']}")
    if issued["arrival_cutoff"] is not None:
        st.caption(f"Issued at simulated arrival {issued['arrival_cutoff']}")
    st.caption(f"Run {run_id} · saved {run['created_at']} · {run['request']['model_id']}@{run['request']['model_version']}")
    matching_revision = (issued["patient_revision"] == state.selector.patient_revision
                         and run["request"]["source_digest"] == state.source_digest)
    recognized_policy = any(asdict(policy) == run["policy"] for policy in POLICIES.values())
    if not matching_revision:
        st.caption("This run uses a different source revision. Its saved inputs are available below.")
    st.button("Return to issued cutoff", on_click=_return_to_run, args=(run,), disabled=not (matching_revision and recognized_policy))
    with st.expander("Original input and issued evidence", expanded=True):
        _evidence_table(run["issued_state"]["observations"], supporting=run["request"]["input_observation_ids"])
        st.caption(f"State {run['request']['state_id']} · source {run['request']['source_digest']}")
    evaluation = _comparison(store, history, state, run, dataset)
    return run, evaluation


def _comparison(store, history, state, run, dataset):
    selector = state.selector
    run_id = run["run_id"]
    can_compare = _can_compare(run, selector)
    if not can_compare:
        st.caption("Advance to the issuance day and, in fixture mode, its arrival sequence to compare.")
    if st.button("Compare with later evidence", disabled=not can_compare, key=f"replay-compare-{run_id}-{state.state_id}"):
        try:
            store.evaluate(run_id, history, ComparisonSelector(selector), dataset=dataset)
        except (OSError, ValueError) as exc:
            st.error(f"Could not save comparison. {exc}")
    try:
        evaluations = store.list_evaluations(history.patient_key, run_id)
    except (OSError, ValueError) as exc:
        st.error(f"Could not read comparisons. {exc}")
        return None
    evaluation = next((item for item in evaluations if item["evaluation_selector"]["state"] == asdict(selector)
                       and item["source_digest"] == state.source_digest), None)
    if evaluation:
        if evaluation["status"] == ComparisonStatus.MATCHED:
            agreement = "Agreement" if evaluation["agreement"] else "Disagreement"
            st.write(f"**{agreement}:** {LABELS[evaluation['target_label']]} on day {evaluation['target_day']} "
                     f"· {evaluation['gap_days']} days after issuance")
            _evidence_table(evaluation["target_observations"], supporting=evaluation["target_observation_ids"])
        else:
            st.info("No later usable record is visible at this comparison cutoff.")
        if evaluation["skipped_conflicts"]:
            st.caption("Skipped conflicting days · " + ", ".join(str(day["day"]) for day in evaluation["skipped_conflicts"]))
        st.caption(f"Comparison {evaluation['evaluation_id']}")
    if evaluations:
        with st.expander("Saved comparison scopes"):
            st.dataframe([{
                "Evaluation cutoff": item["evaluation_selector"]["state"]["event_cutoff_day"],
                "Arrival": item["evaluation_selector"]["state"]["arrival_cutoff"],
                "Status": item["status"].replace("_", " "), "Comparison ID": item["evaluation_id"],
            } for item in evaluations], hide_index=True, width="stretch")
    return evaluation


def _publication_context(history, root, assets, list_publications, get_patient):
    if not st.checkbox("Show same-patient XML and study context", key="replay-show-publication"):
        return
    st.caption("Published XML and imaging use their own source time references. The replay uses the frozen TSV.")
    try:
        publications = list_publications(root, assets)
        selected = publications[(publications["project_id"] == LUAD)
                                & (publications["participant_id"] == history.patient_key.patient_id)
                                & (publications["source_label"] == "")]
        choices = {row.bundle_id: row.published_at for row in selected.itertuples()}
        if not choices:
            st.info("No same-patient GDC publication is available here.")
            return
        publication = st.selectbox("Context publication", [None, *choices], key="replay-publication",
                                   format_func=lambda key: f"{choices[key]} · {key}" if key else "Choose a publication")
        if not publication:
            return
        patient = get_patient(root, assets, history.patient_key.patient_id, publication)
        if (patient.cohort_id != LUAD or patient.patient_id != history.patient_key.patient_id
                or patient.publication_id != publication or patient.simulated):
            raise ValueError("Publication does not match the selected real patient.")
    except (OSError, RuntimeError, ValueError) as exc:
        st.info(f"Publication context unavailable. {exc}")
        return
    events = patient.timeline["events"]
    st.write(f"**Published XML context:** {len(events)} explicit offsets · "
             f"{len(patient.timeline['undated_records'])} undated records")
    if events:
        st.dataframe([{"Offset": event["day"], "Event": event["label"], "Time origin": event["time_origin"],
                       "Source record": event["source_record_id"]} for event in events], hide_index=True, width="stretch")
    st.caption(f"{len(patient.studies)} available study sets in this publication. Open the Patient browser to inspect scans.")


def _cox_context(history, path):
    if not st.checkbox("Show archived diagnosis-origin Cox output", key="replay-show-cox"):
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


def render_patient_evolution(assets, root, list_publications, get_patient):
    st.title("Patient evolution")
    store = AnalysisStore(Path(os.environ.get("VHT_REPLAY_ROOT", assets.parent / "data/vht-replay")))
    mode = st.radio("Replay source", [REAL, SYNTHETIC], horizontal=True, key="replay-mode")
    dataset = None
    if mode == SYNTHETIC:
        history = synthetic_history()
        st.warning("Synthetic fixture · simulated arrivals and corrections for invented patient SYNTHETIC-01.")
    else:
        archive = assets.parent / "ML/survival_demo/data/raw" / ARCHIVE_NAME
        try:
            stat = archive.stat()
            dataset = _read_archive(archive, stat.st_size, stat.st_mtime_ns)
        except (OSError, ValueError, tarfile.TarError) as exc:
            st.error(f"Frozen LUAD archive unavailable. {exc}")
            return
        patients = list(dataset.histories)
        patient = st.selectbox("LUAD patient", patients, index=patients.index("TCGA-05-5420"), key="replay-patient")
        history = dataset.histories[patient]
        st.caption("Recorded event order · retrospective source offsets. Historical information availability is unknown.")
    scope = (history.patient_key, history.revision, history.source_digest)
    if st.session_state.get("replay-scope") != scope:
        for key in SCOPED_WIDGETS:
            st.session_state.pop(f"replay-{key}", None)
        st.session_state["replay-scope"] = scope
    st.caption(f"Patient revision {history.revision} · source {history.source_digest}")
    columns = st.columns(3 if mode == SYNTHETIC else 2)
    initial_day = 10 if mode == SYNTHETIC else (31 if history.patient_key.patient_id == "TCGA-05-5420" else 0)
    day = columns[0].number_input("Clinical cutoff day", min_value=0, step=1, value=initial_day, key="replay-day")
    arrival = None
    if mode == SYNTHETIC:
        arrival = columns[1].slider("Simulated arrival cutoff", 0, history.deliveries[-1].sequence, 1, key="replay-arrival")
        if arrival >= 6:
            st.caption("Arrival 6 was delivered twice. The duplicate did not add evidence.")
    policy_name = columns[-1].selectbox("Evidence policy", list(POLICIES), key="replay-policy")
    policy = POLICIES[policy_name]
    selector = StateSelector.for_history(history, day, arrival)
    state = project(selector, history)
    decision = resolve(state, policy)
    presentation = st.radio("Presentation", [COORDINATED, "Tabular"], horizontal=True, key="replay-presentation")
    if st.button("Pin active cutoff and policy"):
        st.session_state["replay-pin"] = (selector, policy_name)
    pinned = st.session_state.get("replay-pin")
    reference = project(pinned[0], history) if pinned else None
    active_column, reference_column = st.columns(2)
    with active_column:
        st.subheader(f"Active state · day {day}")
        _summary(state, decision)
    if reference is not None:
        with reference_column:
            st.subheader(f"Pinned state · day {reference.selector.event_cutoff_day}")
            st.caption(pinned[1])
            _summary(reference, resolve(reference, POLICIES[pinned[1]]))
            with st.expander("Pinned evidence"):
                _evidence_table([asdict(row) for row in reference.observations], supporting=reference.status_evidence.contributing_ids)

    left, right = st.columns([3, 2], gap="large")
    with right:
        st.subheader("Recorded-status persistence")
        st.caption("Uses the last eligible recorded label to forecast the next usable dated recorded status. "
                   "Research baseline for recorded labels; clinical progression is outside this endpoint.")
        if st.button("Run persistence baseline", disabled=not decision.eligible, type="primary",
                     key=f"replay-issue-{state.state_id}-{policy.key}"):
            try:
                issued = store.issue(prepare_request(state, policy), selector, history, policy, dataset=dataset)
                st.session_state["replay-run"] = issued["run_id"]
                st.success("Issued run saved.")
            except (OSError, ValueError) as exc:
                st.error(f"Could not save the issued run. {exc}")
        try:
            runs = store.list_runs(history.patient_key)
        except (OSError, ValueError) as exc:
            st.error(f"Could not read saved runs. {exc}")
            runs = []
        run, evaluation = _saved_run(store, history, state, runs, dataset)
    with left:
        _active_evidence(state, presentation == COORDINATED, reference, run, evaluation)
        with st.expander("Source inventory without comparable clinical days"):
            st.caption("Extract context outside cutoff evidence.")
            _evidence_table([asdict(row) for row in source_inventory(history, selector)])
    if history.clock == Clock.RECORDED:
        _publication_context(history, root, assets, list_publications, get_patient)
        _cox_context(history, assets.parent / "ML/exports/survival_predictions.json")
