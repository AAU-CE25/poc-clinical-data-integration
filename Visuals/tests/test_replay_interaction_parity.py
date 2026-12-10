"""Software walkthrough of the scored clinical tasks with identical saved records."""

import json

import pytest

from lakehouse_poc.vht_replay.execution import ComparisonSelector, NO_AGE_LIMIT, prepare_request
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, load_luad_archive, synthetic_history
from lakehouse_poc.vht_replay.records import AnalysisStore
from lakehouse_poc.vht_replay.state import StateSelector, project
from tests.test_patient_evolution import APP, button, control, markdown, open_replay, section

ROOT = APP.parents[1]
ORACLE = json.loads((ROOT / "experiments/vht_replay/oracle.json").read_text(encoding="utf-8"))
MODES = ("Coordinated", "Tabular")


def saved_baseline(store, history, day, arrival=None, dataset=None):
    selector = StateSelector.for_history(history, day, arrival)
    decision = prepare_request(project(selector, history), NO_AGE_LIMIT)
    return store.issue(decision, selector, history, NO_AGE_LIMIT, dataset=dataset)


def test_e3_real_evidence_and_stale_comparison_in_both_modes(tmp_path, monkeypatch):
    reference = ORACLE["real"]
    dataset = load_luad_archive(ROOT / "ML/survival_demo/data/raw" / ARCHIVE_NAME)
    assert dataset.archive_sha256 == ORACLE["archive_sha256"]
    history = dataset.histories[reference["patient_id"]]
    store = AnalysisStore(tmp_path / "analysis")
    run = saved_baseline(store, history, reference["issue_day"], dataset=dataset)
    run_id = run["run_id"]
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))

    observations = None
    for mode in MODES:
        app = open_replay()
        app.radio(key="replay-presentation").set_value(mode).run()
        assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
        assert app.selectbox(key="replay-patient").value == reference["patient_id"]
        assert app.session_state["replay-case"].revision == history.revision
        assert control(app.number_input, "Clinical cutoff day").value == reference["issue_day"]
        assert control(app.selectbox, "Evidence policy").value == "No age limit"
        assert bool(app.get("plotly_chart")) == (mode == "Coordinated")
        assert any("line 1479" in item.value for item in app.caption)
        if observations is None:
            observations = app.dataframe[0].value
        else:
            assert observations.equals(app.dataframe[0].value)
        button(app, "Open Clinical evidence").click().run()
        assert "Raw value" in app.dataframe[0].value
        assert not app.get("plotly_chart")
        section(app, "Evolution")
        button(app, "Open Models and outputs").click().run()
        assert button(app, "Run persistence baseline").disabled is False
        assert any("next usable dated recorded status" in item.value for item in app.caption)
        control(app.selectbox, "Issued run").set_value(run_id).run()
        assert "Issued output:** Tumor Free · day 31" in markdown(app)

        section(app, "Evolution")
        control(app.number_input, "Clinical cutoff day").set_value(reference["stale_cutoff"]).run()
        control(app.selectbox, "Evidence policy").set_value("Maximum age 180 days").run()
        assert f"age {reference['stale_age']} days" in markdown(app)
        assert "exceeds the policy age limit" in markdown(app)
        assert bool(app.get("plotly_chart")) == (mode == "Coordinated")
        button(app, "Open Models and outputs").click().run()
        assert button(app, "Run persistence baseline").disabled
        assert control(app.selectbox, "Issued run").value == run_id
        button(app, "Compare with later evidence").click().run()
        assert any("No later usable record is visible" in node.value for node in app.info)
        assert "With Tumor" not in markdown(app)
        assert not app.exception and not app.error
        assert store.get_run(history.patient_key, run_id) == run


@pytest.mark.parametrize("mode", MODES)
def test_e3_synthetic_original_and_corrected_comparison(tmp_path, monkeypatch, mode):
    reference = ORACLE["synthetic"]
    history = synthetic_history()
    store = AnalysisStore(tmp_path / "analysis")
    run = saved_baseline(store, history, reference["issue_day"], reference["issue_arrival"])
    run_id = run["run_id"]
    results = [store.evaluate(run_id, history, ComparisonSelector(
        StateSelector.for_history(history, reference["target_day"], reference[arrival])))
        for arrival in ("first_target_arrival", "corrected_target_arrival")]
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    app = open_replay()
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    app.radio(key="replay-presentation").set_value(mode).run()
    assert app.session_state["replay-case"].revision == history.revision
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
    assert control(app.selectbox, "Evidence policy").value == "No age limit"
    assert bool(app.get("plotly_chart")) == (mode == "Coordinated")
    control(app.number_input, "Clinical cutoff day").set_value(reference["target_day"]).run()
    control(app.slider, "Simulated arrival cutoff").set_value(reference["corrected_target_arrival"]).run()
    section(app, "History and provenance")
    assert all(w.label != "Compare with later evidence" for w in app.button)
    control(app.selectbox, "Issued run").set_value(run_id).run()
    assert "Issued output:** Tumor Free · day 10" in markdown(app)
    assert any("Issued at simulated arrival 1" in node.value for node in app.caption)
    assert "Agreement:** Tumor Free on day 20" in markdown(app)
    control(app.selectbox, "Comparison scope").set_value(results[0]["evaluation_id"]).run()
    assert "Disagreement:** With Tumor on day 20" in markdown(app)
    control(app.selectbox, "Comparison scope").set_value(results[1]["evaluation_id"]).run()
    assert "Agreement:** Tumor Free on day 20" in markdown(app)
    button(app, "Open Models and outputs").click().run()
    assert control(app.selectbox, "Comparison scope").value == results[1]["evaluation_id"]
    assert not button(app, "Compare with later evidence").disabled
    button(app, "Return to issued cutoff").click().run()
    assert control(app.slider, "Simulated arrival cutoff").value == reference["issue_arrival"]
    assert control(app.number_input, "Clinical cutoff day").value == reference["issue_day"]
    assert not any(w.label == "Comparison scope" for w in app.selectbox)
    assert store.get_run(history.patient_key, run_id) == run
    assert not app.exception and not app.error
