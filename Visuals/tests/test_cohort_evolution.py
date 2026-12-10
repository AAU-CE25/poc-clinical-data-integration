"""Exercise the normal Streamlit cohort route using the frozen LUAD source."""

import subprocess
import sys

from lakehouse_poc.vht_replay.cohort import CohortStore, CutoffRule, Operation
from lakehouse_poc.vht_replay import coordinator
from lakehouse_poc.vht_replay.coordinator import Coordinator, ExecutionMode
from lakehouse_poc.vht_replay.observations import LUAD
from tests.test_patient_evolution import button, control, markdown, open_replay


def open_cohort(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    app.radio(key="vht-workspace").set_value("Cohort research").run(timeout=25)
    assert not app.exception and not app.error
    return app


def _process_and_refresh(app, tmp_path):
    status = Coordinator(tmp_path / "analysis").run_next()
    assert status["status"] == "complete", status.get("error")
    button(app, "Refresh cohort status").click().run(timeout=25)
    return status


def test_cohort_projection_drill_down_and_return_preserve_context(tmp_path, monkeypatch):
    calls = []
    original = coordinator._dispatch

    def observe(spec, *args):
        calls.append(spec)
        return original(spec, *args)

    monkeypatch.setattr(coordinator, "_dispatch", observe)
    app = open_cohort(tmp_path, monkeypatch)
    assert not calls
    assert app.text_input(key="cohort-days").value == "180, 365"
    button(app, "Run cohort replay").click().run(timeout=25)
    assert not calls and not app.metric
    button(app, "Refresh cohort status").click().run(timeout=25)
    button(app, "Run cohort replay").click().run(timeout=25)
    assert not calls and len(Coordinator(tmp_path / "analysis").list_jobs(LUAD)) == 1
    app.radio(key="vht-workspace").set_value("Patient workspace").run()
    assert app.selectbox(key="replay-patient").value is None and not calls
    app.radio(key="vht-workspace").set_value("Cohort research").run()
    _process_and_refresh(app, tmp_path)
    assert len(calls) == 1 and calls[0].operation == Operation.PROJECT
    generation = control(app.selectbox, "Completed cohort generation").value
    assert control(app.metric, "Roster patients").value == "585"
    assert not any("Retrospective comparison" in heading.value for heading in app.subheader)
    assert not any("Issued forecast" in frame.value for frame in app.dataframe)
    control(app.selectbox, "Result cutoff").set_value(365).run()
    policy = next(key for key in calls[0].policies if key.max_age_days == 180)
    control(app.selectbox, "Result policy").set_value(policy.key).run()
    control(app.checkbox, "Only policy changes").check().run()
    control(app.text_input, "Find patient").set_value("TCGA-05-5420").run()
    assert control(app.selectbox, "Inspect cohort patient").value == "TCGA-05-5420"
    rows = next(frame.value for frame in app.dataframe if "Observation age (days)" in frame.value)
    assert rows["Patient"].tolist() == ["TCGA-05-5420"]
    assert rows["Observation age (days)"].tolist() == [334]
    button(app, "Open patient at selected cutoff and policy").click().run()
    assert app.radio(key="vht-workspace").value == "Patient workspace"
    assert app.selectbox(key="replay-patient").value == "TCGA-05-5420"
    assert control(app.slider, "Clinical timeline").value == control(app.number_input, "Clinical cutoff day").value == 365
    assert control(app.selectbox, "Evidence policy").value == "Maximum age 180 days"
    assert "exceeds the policy age limit" in markdown(app)
    assert "With Tumor" not in markdown(app)
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    button(app, "Return to cohort research").click().run()
    assert control(app.selectbox, "Completed cohort generation").value == generation
    assert control(app.selectbox, "Result cutoff").value == 365
    assert control(app.selectbox, "Result policy").value == policy.key
    assert control(app.text_input, "Find patient").value == "TCGA-05-5420"
    assert control(app.checkbox, "Only policy changes").value
    assert len(calls) == 1 and not app.exception and not app.error
    fresh = open_cohort(tmp_path, monkeypatch)
    assert control(fresh.selectbox, "Completed cohort generation").value == generation
    assert control(fresh.metric, "Roster patients").value == "585"
    assert len(calls) == 1


def test_cohort_review_targets_stay_separate_and_return_to_review(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert control(app.slider, "Simulated arrival cutoff").value == 1
    app.radio(key="vht-workspace").set_value("Cohort research").run()
    button(app, "Run cohort replay").click().run(timeout=25)
    _process_and_refresh(app, tmp_path)
    restricted_generation = control(app.selectbox, "Completed cohort generation").value
    assert not any("evaluate" in option.lower() for option in control(app.selectbox, "Cohort computation").options)
    app.radio(key="cohort-visibility").set_value("Retrospective review").run()
    app.checkbox(key="cohort-first-usable").check().run()
    button(app, "Run cohort replay").click().run(timeout=25)
    assert control(app.selectbox, "Completed cohort generation").value == restricted_generation
    assert all(metric.label != "Usable subsequent target" for metric in app.metric)
    _process_and_refresh(app, tmp_path)
    reviewed = control(app.selectbox, "Completed cohort generation").value
    assert reviewed != restricted_generation
    assert control(app.metric, "Issued forecasts").value == "458"
    assert control(app.metric, "Usable subsequent target").value == "258 of 458"
    assert control(app.metric, "Agreements among targets").value == "205 of 258"
    control(app.text_input, "Find patient").set_value("TCGA-05-5420").run()
    assert "With Tumor on day 457" in markdown(app)
    button(app, "Open patient at selected cutoff and policy").click().run()
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    assert control(app.number_input, "Clinical cutoff day").value == 31
    assert "With Tumor" not in markdown(app)
    button(app, "Return to cohort research").click().run()
    assert app.radio(key="cohort-visibility").value == "Cutoff-restricted replay"
    assert control(app.selectbox, "Completed cohort generation").value == restricted_generation
    assert reviewed not in control(app.selectbox, "Completed cohort generation").options
    assert "With Tumor on day 457" not in markdown(app)
    assert all(metric.label != "Usable subsequent target" for metric in app.metric)
    app.radio(key="cohort-visibility").set_value("Retrospective review").run()
    assert app.radio(key="cohort-visibility").value == "Retrospective review"
    assert control(app.selectbox, "Completed cohort generation").value == reviewed
    assert control(app.text_input, "Find patient").value == "TCGA-05-5420"
    app.radio(key="vht-workspace").set_value("Patient workspace").run()
    assert app.selectbox(key="replay-patient").value is None
    assert not app.number_input
    # AppTest selects the result of the browser's searchable patient selector.
    app.selectbox(key="replay-patient").set_value("TCGA-05-5420").run()
    assert app.radio(key="replay-section").value == "Overview"
    exact = control(app.number_input, "Clinical cutoff day")
    assert exact.value == 31
    exact.set_value(None).run()
    assert not app.exception
    assert control(app.number_input, "Clinical cutoff day").value == 31
    for invalid in (None, -1, "365"):
        app.session_state["replay-cutoff"] = invalid
        app.run()
        assert control(app.number_input, "Clinical cutoff day").value == 31
    app.selectbox(key="replay-patient").set_value(None).run()
    assert not app.number_input and not app.exception
    app.radio(key="vht-workspace").set_value("Cohort research").run()
    app.radio(key="cohort-visibility").set_value("Cutoff-restricted replay").run()
    assert control(app.selectbox, "Completed cohort generation").value == restricted_generation
    assert all("evaluate" not in option.lower() for option in control(app.selectbox, "Completed cohort generation").options)
    assert all("evaluate" not in option.lower() for option in control(app.selectbox, "Cohort request").options)
    assert "With Tumor on day 457" not in markdown(app)
    assert all(metric.label != "Usable subsequent target" for metric in app.metric)
    store = CohortStore(tmp_path / "analysis")
    assert len(store.list_generations(LUAD)) == 2
    assert store.get_generation(reviewed)["specification"]["cutoff_rule"] == CutoffRule.FIRST_USABLE
    assert not app.exception and not app.error


def test_cohort_incomplete_retry_and_mode_selection(tmp_path, monkeypatch):
    app = open_cohort(tmp_path, monkeypatch)
    control(app.selectbox, "Execution mode").set_value(ExecutionMode.PROCESSES).run()
    button(app, "Run cohort replay").click().run(timeout=25)
    key = control(app.selectbox, "Cohort request").value
    store = Coordinator(tmp_path / "analysis")
    assert store.status(key)["config"]["mode"] == ExecutionMode.PROCESSES
    with monkeypatch.context() as patch:
        patch.setattr(coordinator, "_dispatch", lambda *args: ([], "Controlled interruption"))
        assert store.run_next()["status"] == "incomplete"
    button(app, "Refresh cohort status").click().run()
    assert any("Incomplete" in warning.value for warning in app.warning)
    assert all(select.label != "Completed cohort generation" for select in app.selectbox)
    button(app, "Retry incomplete generation").click().run(timeout=25)
    assert store.status(key)["status"] == "pending"
    subprocess.run([sys.executable, "-B", "-m", "lakehouse_poc.vht_replay.coordinator", "--root", str(store.root), "--once"],
                   check=True, timeout=30)
    assert store.status(key)["status"] == "complete", store.status(key).get("error")
    button(app, "Refresh cohort status").click().run(timeout=25)
    assert control(app.selectbox, "Completed cohort generation").value == key
    assert not app.exception and not app.error


def test_cohort_http_readiness_is_explicit(tmp_path, monkeypatch):
    from lakehouse_poc.vht_replay.worker import compatibility
    import vht_cohort_view

    calls = []

    def readiness(url, timeout):
        calls.append((url, timeout))
        return {**compatibility(), "host_alias": "host-a", "worker_alias": "test-worker",
                "python_version": "3.14.3", "ready": True}

    monkeypatch.setenv("VHT_REPLAY_SAME_HOST_WORKERS", "http://127.0.0.1:8765")
    monkeypatch.setattr(vht_cohort_view, "check_worker", readiness)
    app = open_cohort(tmp_path, monkeypatch)
    control(app.selectbox, "Execution mode").set_value(ExecutionMode.SAME_HOST_HTTP).run()
    assert not calls
    button(app, "Check worker readiness").click().run()
    assert calls == [("http://127.0.0.1:8765", 1)]
    assert any("test-worker" in caption.value and "Ready" in caption.value for caption in app.caption)
    assert not Coordinator(tmp_path / "analysis").list_jobs(LUAD)
