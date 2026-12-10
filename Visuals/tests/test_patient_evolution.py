"""Exercise the normal Streamlit entry point and reopen records in a fresh session."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest


APP = Path(__file__).resolve().parents[1] / "vht_app.py"


def open_replay(*, select_patient=True):
    app = AppTest.from_file(str(APP), default_timeout=20).run()
    if app.radio(key="vht-workspace").value != "Patient workspace":
        app.radio(key="vht-workspace").set_value("Patient workspace").run()
    if app.radio(key="vht-patient-source").value != "Patient replay":
        app.radio(key="vht-patient-source").set_value("Patient replay").run()
    assert not app.exception and not app.error
    patients = [w for w in app.selectbox if w.key == "replay-patient"]
    if select_patient and patients:
        patients[0].set_value("TCGA-05-5420").run()
        app.radio(key="replay-section").set_value("Evolution").run()
    return app


def section(app, name):
    return app.radio(key="replay-section").set_value(name).run()


def button(app, label):
    return next(element for element in app.button if element.label == label)


def markdown(app):
    return "\n".join(node.value for node in app.markdown)


def control(widgets, label):
    return next(widget for widget in widgets if widget.label == label)


def test_real_patient_issue_reopen_compare_and_return(tmp_path, monkeypatch):
    records = tmp_path / "analysis"
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(records))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    monkeypatch.setitem(sys.modules, "vht_imaging", None)
    with patch(
        "vht_data_source.IsolatedLakehouseDataSource.publications",
        side_effect=AssertionError("Source replay must not request publications"),
    ):
        first = open_replay()
        assert first.selectbox(key="replay-patient").value == "TCGA-05-5420"
        assert control(first.number_input, "Clinical cutoff day").value == 31
        assert "Tumor Free on day 31" in markdown(first)
        assert any("line 1479" in item.value for item in first.caption)
        assert not records.exists()
        button(first, "Pin current state for comparison").click().run()
        control(first.number_input, "Clinical cutoff day").set_value(365).run()
        control(first.selectbox, "Evidence policy").set_value("Maximum age 180 days").run()
        comparison = first.table[0].value.set_index("Property")
        assert comparison.loc["Clinical cutoff"].tolist() == ["Day 31", "Day 365"]
        assert comparison.loc["Evidence age"].tolist() == ["0 days", "334 days"]
        assert "exceeds the policy age limit" in comparison.loc["Computational eligibility", "Active state"]
        button(first, "Open Models and outputs").click().run()
        assert button(first, "Run persistence baseline").disabled
        assert not records.exists()

        control(first.number_input, "Clinical cutoff day").set_value(31).run()
        control(first.selectbox, "Evidence policy").set_value("No age limit").run()
        button(first, "Run persistence baseline").click().run()
        assert not first.exception and not first.error
        run_id = control(first.selectbox, "Issued run").value
        assert run_id
        assert "Issued output:** Tumor Free · day 31" in markdown(first)
        path = next(records.glob("runs/*/*.json"))
        original_bytes = path.read_bytes()
        button(first, "Run persistence baseline").click().run()
        assert len(list(records.glob("runs/*/*.json"))) == 1
        assert not list(records.glob("evaluations/*/*.json"))

        fresh = open_replay()
        button(fresh, "Open Models and outputs").click().run()
        control(fresh.selectbox, "Issued run").set_value(run_id).run()
        assert "Issued output:** Tumor Free · day 31" in markdown(fresh)
        control(fresh.number_input, "Clinical cutoff day").set_value(457).run()
        assert "Disagreement" not in markdown(fresh)
        button(fresh, "Compare with later evidence").click().run()
        assert "Disagreement:** With Tumor on day 457 · 426 days after issuance" in markdown(fresh)
        assert any(set(frame.value["Source row"]) == {1480, 1482}
                   for frame in fresh.dataframe if "Source row" in frame.value)
        button(fresh, "Return to issued cutoff").click().run()
        assert not fresh.exception and not fresh.error
        assert control(fresh.number_input, "Clinical cutoff day").value == 31
        assert "Issued output:** Tumor Free · day 31" in markdown(fresh)
        assert "Disagreement" not in markdown(fresh)
        assert path.read_bytes() == original_bytes
        assert len(list(records.glob("evaluations/*/*.json"))) == 1
        fresh.selectbox(key="replay-patient").set_value("TCGA-05-5425").run()
        assert "Issued output" not in markdown(fresh)
        assert all(item.label != "Issued run" for item in fresh.selectbox)


def test_synthetic_arrival_correction_review_and_tabular_presentation(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert any("Synthetic fixture" in item.value for item in app.warning)
    assert json.loads(app.get("plotly_chart")[0].proto.spec)["layout"]["xaxis"]["range"][-1] == 30
    button(app, "Open Models and outputs").click().run()
    button(app, "Run persistence baseline").click().run()
    assert "Issued output:** Tumor Free · day 10" in markdown(app)
    control(app.number_input, "Clinical cutoff day").set_value(20).run()
    control(app.slider, "Simulated arrival cutoff").set_value(3).run()
    button(app, "Compare with later evidence").click().run()
    assert "Disagreement:** With Tumor on day 20" in markdown(app)
    control(app.slider, "Simulated arrival cutoff").set_value(4).run()
    assert "Disagreement" not in markdown(app)
    app.radio(key="replay-presentation").set_value("Tabular").run()
    section(app, "Evolution")
    assert not app.get("plotly_chart")
    assert any(item.label == "Inspect observation" for item in app.selectbox)
    button(app, "Open Models and outputs").click().run()
    button(app, "Compare with later evidence").click().run()
    assert "Agreement:** Tumor Free on day 20" in markdown(app)
    assert "Issued output:** Tumor Free · day 10" in markdown(app)
    assert len(list(tmp_path.glob("analysis/evaluations/*/*.json"))) == 2
    control(app.slider, "Simulated arrival cutoff").set_value(3).run()
    assert "Disagreement:** With Tumor on day 20" in markdown(app)
    control(app.number_input, "Clinical cutoff day").set_value(25).run()
    control(app.slider, "Simulated arrival cutoff").set_value(6).run()
    assert any("delivered twice" in item.value for item in app.caption)
    assert button(app, "Run persistence baseline").disabled
    assert not app.exception and not app.error


def test_xml_context_is_patient_scoped_and_cox_retains_diagnosis_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    patient = SimpleNamespace(
        patient_id="TCGA-05-5420", cohort_id="TCGA-LUAD", publication_id="luad-real", simulated=False,
        timeline={"events": [{"day": 245, "label": "Last follow-up", "time_origin": "XML source time",
                              "source_record_id": "record-xml"}], "undated_records": []}, studies=[],
    )
    publications = pd.DataFrame([
        ("luad-real", "TCGA-05-5420", "2026-10-02", "TCGA-LUAD", ""),
        ("luad-fixture", "TCGA-05-5420", "2026-10-02", "TCGA-LUAD", "synthetic"),
        ("other-patient", "TCGA-05-5425", "2026-10-02", "TCGA-LUAD", ""),
    ], columns=["bundle_id", "participant_id", "published_at", "project_id", "source_label"])
    with patch("vht_data_source.IsolatedLakehouseDataSource.publications", return_value=publications), patch(
        "vht_data_source.IsolatedLakehouseDataSource.patient", return_value=patient,
    ) as reader:
        app = open_replay()
        app.radio(key="replay-section").set_value("History and provenance").run()
        assert all(item.label != "Choose a same-patient lakehouse publication" for item in app.checkbox)
        reader.assert_not_called()
        app.radio(key="replay-visibility").set_value("Retrospective review").run()
        control(app.checkbox, "Choose a same-patient lakehouse publication").check().run()
        assert len(control(app.selectbox, "Context publication").options) == 2
        control(app.number_input, "Clinical cutoff day").set_value(0).run()
        control(app.selectbox, "Context publication").set_value("luad-real").run()
        reader.assert_called_once_with("TCGA-05-5420", "luad-real")
        assert "Published XML context:** 1 explicit offsets" in markdown(app)
        assert any("Offset" in table.value and 245 in table.value["Offset"].values for table in app.dataframe)
        app.radio(key="replay-section").set_value("Models and outputs").run()
        control(app.checkbox, "Show archived diagnosis-origin Cox output").check().run()
        assert any("Overall survival from recorded diagnosis" in item.value for item in app.caption)
        assert any("Model input archive" in item.value for item in app.caption)
        assert len(app.get("plotly_chart")) == 1
        for presentation in ("Tabular", "Coordinated"):
            app.radio(key="replay-visibility").set_value("Cutoff-restricted replay").run()
            app.radio(key="replay-presentation").set_value(presentation).run()
            assert "Published XML context" not in markdown(app)
            assert not app.dataframe and not app.get("plotly_chart")
            assert all(item.label != "Show archived diagnosis-origin Cox output" for item in app.checkbox)
        reader.assert_called_once()
        assert not app.exception and not app.error


def test_rewind_hides_future_runs_pins_comparisons_and_chart_points(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    initial_spec = json.loads(app.get("plotly_chart")[0].proto.spec)
    button(app, "Open Models and outputs").click().run()
    button(app, "Run persistence baseline").click().run()
    first = control(app.selectbox, "Issued run").value
    section(app, "Evolution")
    control(app.slider, "Clinical timeline").set_value(457).run()
    assert control(app.number_input, "Clinical cutoff day").value == 457
    assert json.loads(app.get("plotly_chart")[0].proto.spec)["layout"]["xaxis"]["range"] == initial_spec["layout"]["xaxis"]["range"]
    button(app, "Pin current state for comparison").click().run()
    button(app, "Open Models and outputs").click().run()
    button(app, "Compare with later evidence").click().run()
    button(app, "Run persistence baseline").click().run()
    future = control(app.selectbox, "Issued run").value
    assert first != future
    records = {path: path.read_bytes() for path in tmp_path.glob("analysis/**/*.json")}

    control(app.number_input, "Clinical cutoff day").set_value(180).run()
    assert control(app.slider, "Clinical timeline").value == 180
    assert control(app.selectbox, "Issued run").value is None
    control(app.selectbox, "Issued run").set_value(first).run()
    section(app, "Evolution")
    coordinated_spec = json.loads(app.get("plotly_chart")[0].proto.spec)
    assert all(457 not in trace.get("x", ()) for trace in coordinated_spec["data"])
    for presentation in ("Coordinated", "Tabular"):
        app.radio(key="replay-presentation").set_value(presentation).run()
        assert not app.table
        assert bool(app.get("plotly_chart")) == (presentation == "Coordinated")
        button(app, "Open Models and outputs").click().run()
        assert all("457" not in label for label in control(app.selectbox, "Issued run").options)
        assert all(item.label != "Comparison scope" for item in app.selectbox)
        assert "Disagreement" not in markdown(app)
        assert "Issued output:** Tumor Free · day 31" in markdown(app)
        section(app, "Evolution")

    app.radio(key="replay-visibility").set_value("Retrospective review").run()
    assert app.table[0].value.set_index("Property").loc["Clinical cutoff", "Pinned reference"] == "Day 457"
    button(app, "Open Models and outputs").click().run()
    assert any("457" in label for label in control(app.selectbox, "Issued run").options)
    comparison = next(item for item in app.selectbox if item.label == "Comparison scope")
    comparison.set_value(next(tmp_path.glob("analysis/evaluations/*/*.json")).stem).run()
    assert "Disagreement" in markdown(app)
    control(app.selectbox, "Issued run").set_value(future).run()
    assert button(app, "Compare with later evidence").disabled
    app.radio(key="replay-visibility").set_value("Cutoff-restricted replay").run()
    assert control(app.selectbox, "Issued run").value == first
    assert future[:10] not in " ".join(control(app.selectbox, "Issued run").options)
    assert all(path.read_bytes() == contents for path, contents in records.items())
    assert not app.exception and not app.error


def test_fixture_scope_hides_future_arrival_even_at_same_event_day(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    button(app, "Open Models and outputs").click().run()
    button(app, "Run persistence baseline").click().run()
    first = control(app.selectbox, "Issued run").value
    control(app.number_input, "Clinical cutoff day").set_value(20).run()
    control(app.slider, "Simulated arrival cutoff").set_value(3).run()
    button(app, "Compare with later evidence").click().run()
    section(app, "Evolution")
    button(app, "Pin current state for comparison").click().run()
    for presentation in ("Coordinated", "Tabular"):
        app.radio(key="replay-presentation").set_value(presentation).run()
        control(app.slider, "Simulated arrival cutoff").set_value(4).run()
        values = app.table[0].value.set_index("Property")
        assert values.loc["Simulated arrival cutoff"].tolist() == ["3", "4"]
        assert values.loc["Recorded tumor status"].tolist() == ["With Tumor", "Tumor Free"]
        control(app.slider, "Simulated arrival cutoff").set_value(3).run()
    button(app, "Open Models and outputs").click().run()
    button(app, "Run persistence baseline").click().run()
    assert "Issued output:** With Tumor · day 20" in markdown(app)
    control(app.slider, "Simulated arrival cutoff").set_value(2).run()
    control(app.selectbox, "Issued run").set_value(first).run()
    assert all("Day 20" not in label for label in control(app.selectbox, "Issued run").options)
    assert all(item.label != "Comparison scope" for item in app.selectbox)
    section(app, "Evolution")
    assert not app.table
    button(app, "Open Models and outputs").click().run()
    control(app.slider, "Simulated arrival cutoff").set_value(3).run()
    assert "Disagreement" in markdown(app)
    control(app.number_input, "Clinical cutoff day").set_value(10).run()
    assert all("Day 20" not in label for label in control(app.selectbox, "Issued run").options)
    section(app, "Evolution")
    assert not app.table
    assert not app.exception and not app.error


def test_full_extract_comparison_requires_review_at_any_cutoff(tmp_path, monkeypatch):
    from lakehouse_poc.vht_replay.execution import NO_AGE_LIMIT, ComparisonSelector, prepare_request
    from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, load_luad_archive
    from lakehouse_poc.vht_replay.records import AnalysisStore
    from lakehouse_poc.vht_replay.state import StateSelector, project

    archive = APP.parents[1] / "ML/survival_demo/data/raw" / ARCHIVE_NAME
    dataset = load_luad_archive(archive)
    history = dataset.histories["TCGA-05-5420"]
    selector = StateSelector.for_history(history, 457)
    store = AnalysisStore(tmp_path / "analysis")
    run = store.issue(prepare_request(project(selector, history), NO_AGE_LIMIT), selector, history, NO_AGE_LIMIT, dataset=dataset)
    evaluation = store.evaluate(run["run_id"], history, ComparisonSelector(selector, full_reviewed_extract=True))
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(store.root))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()
    control(app.number_input, "Clinical cutoff day").set_value(457).run()
    button(app, "Open Models and outputs").click().run()
    control(app.selectbox, "Issued run").set_value(run["run_id"]).run()
    assert all(item.label != "Comparison scope" for item in app.selectbox)
    app.radio(key="replay-visibility").set_value("Retrospective review").run()
    next(item for item in app.selectbox if item.label == "Comparison scope").set_value(evaluation["evaluation_id"]).run()
    assert any("No later usable record was found in the reviewed extract" in item.value for item in app.info)


def test_cutoff_controls_and_marker_follow_the_same_day_across_bands(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(tmp_path / "analysis"))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    app = open_replay()

    def assert_day(day, horizon):
        slider = control(app.slider, "Clinical timeline")
        assert slider.value == control(app.number_input, "Clinical cutoff day").value == day
        assert slider.proto.max == horizon
        assert any(node.value == f"Active state · day {day}" for node in app.subheader)
        spec = json.loads(app.get("plotly_chart")[0].proto.spec)
        assert spec["layout"]["xaxis"]["range"][-1] == horizon
        assert next(trace["x"] for trace in spec["data"] if trace["name"] == "Active cutoff") == [day]
        assert not app.exception and not app.error

    control(app.number_input, "Clinical cutoff day").set_value(354).run()
    assert_day(354, 730)
    control(app.slider, "Clinical timeline").set_value(730).run()
    assert_day(730, 1460)
    control(app.number_input, "Clinical cutoff day").set_value(2001).run()
    assert_day(2001, 2190)
    control(app.slider, "Clinical timeline").set_value(2190).run()
    assert_day(2190, 2920)
    app.run()
    assert_day(2190, 2920)
    control(app.slider, "Clinical timeline").set_value(729).run()
    assert_day(729, 730)
    app.radio(key="replay-mode").set_value("Synthetic fixture").run()
    assert_day(10, 30)
    control(app.slider, "Clinical timeline").set_value(30).run()
    assert_day(30, 60)
    control(app.number_input, "Clinical cutoff day").set_value(20).run()
    assert_day(20, 30)


def test_run_widgets_remount_on_source_and_patient_changes(tmp_path, monkeypatch):
    from lakehouse_poc.vht_replay.execution import NO_AGE_LIMIT, ComparisonSelector, prepare_request
    from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, load_luad_archive, synthetic_history
    from lakehouse_poc.vht_replay.records import AnalysisStore
    from lakehouse_poc.vht_replay.state import StateSelector, project

    root = tmp_path / "analysis"
    monkeypatch.setenv("VHT_REPLAY_ROOT", str(root))
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "source-only"))
    dataset = load_luad_archive(APP.parents[1] / "ML/survival_demo/data/raw" / ARCHIVE_NAME)
    store = AnalysisStore(root)
    run_ids = []
    evaluations = {}
    cases = [(dataset.histories["TCGA-05-5420"], 31, None, 457, None, dataset),
             (synthetic_history(), 10, 1, 20, 3, None),
             (dataset.histories["TCGA-05-5425"], 90, None, 882, None, dataset)]
    for history, issue_day, issue_arrival, evaluation_day, evaluation_arrival, source in cases:
        selector = StateSelector.for_history(history, issue_day, issue_arrival)
        run = store.issue(prepare_request(project(selector, history), NO_AGE_LIMIT), selector, history, NO_AGE_LIMIT,
                          dataset=source)
        run_id = run["run_id"]
        evaluation = store.evaluate(run_id, history,
                                    ComparisonSelector(StateSelector.for_history(history, evaluation_day, evaluation_arrival)),
                                    dataset=source)
        run_ids.append(run_id)
        evaluations[run_id] = evaluation["evaluation_id"]
    recorded = {path: path.read_bytes() for path in root.rglob("*.json")}
    app = open_replay()
    button(app, "Open Models and outputs").click().run()
    app.radio(key="replay-visibility").set_value("Retrospective review").run()

    def enter_scope(expected, previous_widget=None):
        current = control(app.selectbox, "Issued run")
        assert current.value is None
        assert len(current.options) == 2 and expected[:10] in current.options[1]
        assert current.id != previous_widget
        assert "Issued output" not in markdown(app)
        assert all(widget.label != "Comparison scope" for widget in app.selectbox)
        assert all("Pinned state" not in node.value for node in app.subheader)
        return current.id

    for presentation in ("Coordinated", "Tabular"):
        app.radio(key="replay-visibility").set_value("Retrospective review").run()
        app.radio(key="replay-presentation").set_value(presentation).run()
        real = enter_scope(run_ids[0])
        for transition, source, expected, previous in (
            ("replay-mode", "Synthetic fixture", run_ids[1], real),
            ("replay-mode", "TCGA-LUAD records", run_ids[0], None),
            ("replay-patient", "TCGA-05-5425", run_ids[2], None),
        ):
            widget = control(app.selectbox, "Issued run")
            own_run = next(run for run in run_ids if run[:10] in widget.options[1])
            widget.set_value(own_run).run()
            compare_scope = control(app.selectbox, "Comparison scope")
            assert len(compare_scope.options) == 2
            compare_scope.set_value(evaluations[own_run]).run()
            assert "Disagreement" in markdown(app)
            section(app, "Evolution")
            button(app, "Pin current state for comparison").click().run()
            if transition == "replay-mode":
                app.radio(key=transition).set_value(source).run()
                if source == "TCGA-LUAD records":
                    assert app.selectbox(key="replay-patient").value is None
                    app.selectbox(key="replay-patient").set_value("TCGA-05-5420").run()
                    app.radio(key="replay-section").set_value("Evolution").run()
            else:
                app.selectbox(key=transition).set_value(source).run()
            assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"
            assert not app.table and "replay-pin" not in app.session_state
            button(app, "Open Models and outputs").click().run()
            assert all(w.label != "Comparison scope" for w in app.selectbox)
            app.radio(key="replay-visibility").set_value("Retrospective review").run()
            enter_scope(expected, previous or widget.id)
        app.selectbox(key="replay-patient").set_value("TCGA-05-5420").run()
    assert all(path.read_bytes() == contents for path, contents in recorded.items())
    assert not app.exception and not app.error


def test_cleared_clinical_cutoff_keeps_last_valid_day():
    app = open_replay()
    app.run()
    exact = control(app.number_input, "Clinical cutoff day")
    assert exact.value == 31
    exact.set_value(None).run()
    assert not app.exception
    assert control(app.number_input, "Clinical cutoff day").value == 31
