"""Exercise the normal Streamlit entry point and reopen records in a fresh session."""

from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest


APP = Path(__file__).resolve().parents[1] / "vht_app.py"


def open_replay():
    app = AppTest.from_file(str(APP)).run(timeout=20)
    app.radio(key="vht-workspace").set_value("Patient evolution").run(timeout=20)
    assert not app.exception and not app.error
    return app


def button(app, label):
    return next(element for element in app.button if element.label == label)


def markdown(app):
    return "\n".join(node.value for node in app.markdown)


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
        assert first.number_input(key="replay-day").value == 31
        assert "Tumor Free on day 31" in markdown(first)
        assert any("line 1479" in item.value for item in first.caption)
        assert not records.exists()
        button(first, "Pin active cutoff and policy").click().run()
        first.number_input(key="replay-day").set_value(365).run()
        first.selectbox(key="replay-policy").set_value("Maximum age 180 days").run()
        assert "age 334 days" in markdown(first)
        assert "exceeds the policy age limit" in markdown(first)
        assert button(first, "Run persistence baseline").disabled
        assert any("Pinned state · day 31" == title.value for title in first.subheader)
        assert not records.exists()

        first.number_input(key="replay-day").set_value(31).run()
        first.selectbox(key="replay-policy").set_value("No age limit").run()
        button(first, "Run persistence baseline").click().run()
        assert not first.exception and not first.error
        run_id = first.selectbox(key="replay-run").value
        assert run_id
        assert "Issued output:** Tumor Free · day 31" in markdown(first)
        path = next(records.glob("runs/*/*.json"))
        original_bytes = path.read_bytes()
        button(first, "Run persistence baseline").click().run()
        assert len(list(records.glob("runs/*/*.json"))) == 1
        assert not list(records.glob("evaluations/*/*.json"))

        fresh = open_replay()
        fresh.selectbox(key="replay-run").set_value(run_id).run()
        assert "Issued output:** Tumor Free · day 31" in markdown(fresh)
        fresh.number_input(key="replay-day").set_value(457).run()
        assert "Disagreement" not in markdown(fresh)
        button(fresh, "Compare with later evidence").click().run()
        assert "Disagreement:** With Tumor on day 457 · 426 days after issuance" in markdown(fresh)
        assert any(set(frame.value["Source row"]) == {1480, 1482}
                   for frame in fresh.dataframe if "Source row" in frame.value)
        button(fresh, "Return to issued cutoff").click().run()
        assert not fresh.exception and not fresh.error
        assert fresh.number_input(key="replay-day").value == 31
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
    button(app, "Run persistence baseline").click().run()
    assert "Issued output:** Tumor Free · day 10" in markdown(app)
    app.number_input(key="replay-day").set_value(20).run()
    app.slider(key="replay-arrival").set_value(3).run()
    button(app, "Compare with later evidence").click().run()
    assert "Disagreement:** With Tumor on day 20" in markdown(app)
    app.slider(key="replay-arrival").set_value(4).run()
    assert "Disagreement" not in markdown(app)
    app.radio(key="replay-presentation").set_value("Tabular").run()
    assert not app.get("plotly_chart")
    assert any(item.label == "Inspect observation" for item in app.selectbox)
    button(app, "Compare with later evidence").click().run()
    assert "Agreement:** Tumor Free on day 20" in markdown(app)
    assert "Issued output:** Tumor Free · day 10" in markdown(app)
    assert len(list(tmp_path.glob("analysis/evaluations/*/*.json"))) == 2
    app.slider(key="replay-arrival").set_value(3).run()
    assert "Disagreement:** With Tumor on day 20" in markdown(app)
    app.number_input(key="replay-day").set_value(25).run()
    app.slider(key="replay-arrival").set_value(6).run()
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
        app.checkbox(key="replay-show-publication").check().run()
        assert len(app.selectbox(key="replay-publication").options) == 2
        app.selectbox(key="replay-publication").set_value("luad-real").run()
        reader.assert_called_once_with("TCGA-05-5420", "luad-real")
        assert "Published XML context:** 1 explicit offsets" in markdown(app)
        assert "Tumor Free on day 31" in markdown(app)
        app.checkbox(key="replay-show-cox").check().run()
        assert any("Overall survival from recorded diagnosis" in item.value for item in app.caption)
        assert any("Model input archive" in item.value for item in app.caption)
        assert len(app.get("plotly_chart")) == 2
        assert not app.exception and not app.error
