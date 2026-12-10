"""Exercise the real app entry point with no local clinical dataset."""
from pathlib import Path
import sys
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "vht_app.py"


def test_code_only_checkout_opens_catalog_without_database_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "absent"))
    with patch.dict(sys.modules, {"lakehouse_poc.vht_replay": None}), \
         patch("vht_data_source.IsolatedLakehouseDataSource.publications",
               side_effect=AssertionError("Catalog must not query a missing database")):
        app = AppTest.from_file(str(APP)).run(timeout=20)
        assert not app.exception
        assert app.radio(key="vht-workspace").value == "Research resources"
        assert app.radio(key="vht-resource").value == "Computational model catalogue"
        selector = next(item for item in app.selectbox if item.label == "Model")
        assert len(selector.options) == 12
        assert app.metric[0].value == "12"


def test_i3lung_route_does_not_require_tcga_database_or_imaging_stack(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "absent"))
    with patch.dict(sys.modules, {"vht_imaging": None, "lakehouse_poc.vht_replay": None}), \
         patch("vht_data_source.IsolatedLakehouseDataSource.publications") as publications, \
         patch("vht_i3lung_views.render_i3lung") as render_i3lung:
        app = AppTest.from_file(str(APP)).run(timeout=20)
        assert not app.exception
        app.radio(key="vht-workspace").set_value("Patient workspace").run()
        assert any("full Visuals/requirements.txt" in item.value for item in app.error)
        app.radio(key="vht-patient-source").set_value("I3LUNG").run()
        assert not app.exception
        assert not app.error
        render_i3lung.assert_called_once_with(APP.parent / "data/i3lung")
        publications.assert_not_called()


def test_anatomical_navigation_includes_new_registered_regions():
    from vht_body import body_figure, REGIONS
    assert "Breast" in REGIONS and "Prostate" in REGIONS
    figure = body_figure(0)
    for trace in figure.data:
        assert "Breast" in trace.customdata and "Prostate" in trace.customdata
    assert all("Verified local thoracic annotations" not in text
               for trace in figure.data for text in trace.hovertext)


def test_real_published_curve_is_preserved_in_the_new_library():
    import json
    rows = json.loads((APP.parents[1] / "ML/exports/survival_predictions.json").read_text())["predictions"]
    output = next(row for row in rows if row["mode"] == "out_of_fold")
    app = AppTest.from_string('''
import streamlit as st
from types import SimpleNamespace
from vht_model_library import render_model_library
p = st.session_state["output"]
patient = SimpleNamespace(patient_id=p["patient_id"], cohort_id=p["cohort_id"],
                          publication_id="test-publication", simulated=False)
render_model_library(patient=patient, scope="published-regression", published_loader=lambda _: [p])
''')
    app.session_state["output"] = output
    app.run(timeout=20)
    assert not app.exception
    metrics = [item.value for item in app.metric if item.label == "Estimated survival"]
    for horizon in output["horizons"]:
        assert f"{horizon['probability']:.1%}" in metrics
    assert any("Held-out prediction" in item.value for item in app.markdown)


def test_multiple_published_versions_still_require_explicit_selection():
    import copy
    import json
    rows = json.loads((APP.parents[1] / "ML/exports/survival_predictions.json").read_text())["predictions"]
    first = next(row for row in rows if row["mode"] == "out_of_fold")
    second = copy.deepcopy(first)
    second["model"]["version"] += "-test-second-version"
    app = AppTest.from_string('''
import streamlit as st
from types import SimpleNamespace
from vht_model_library import render_model_library
rows = st.session_state["outputs"]
patient = SimpleNamespace(patient_id=rows[0]["patient_id"], cohort_id="TCGA-LUAD",
                          publication_id="test-publication", simulated=False)
render_model_library(patient=patient, scope="versions", published_loader=lambda _: rows)
''')
    app.session_state["outputs"] = [first, second]
    app.run(timeout=20)
    assert not app.exception
    versions = next(item for item in app.selectbox if item.label == "Published model output")
    assert versions.value is None
    assert not [item for item in app.metric if item.label == "Estimated survival"]
    versions.set_value(first["model"]["version"]).run()
    assert not app.exception
    assert [item for item in app.metric if item.label == "Estimated survival"]


def test_organ_library_keeps_survival_connection_when_filters_change(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    import pandas as pd
    rows = json.loads((APP.parents[1] / "ML/exports/survival_predictions.json").read_text())["predictions"]
    output = next(row for row in rows if row["mode"] == "out_of_fold")
    pid = output["patient_id"]
    root = tmp_path / "lakehouse"
    (root / "gold/patient_bundles").mkdir(parents=True)
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(root))
    publications = pd.DataFrame([dict(participant_id=pid, project_id="TCGA-LUAD",
                                     bundle_id="publication-test", published_at="2026-12-06",
                                     source_label="", has_declared_model=False)])
    patient = SimpleNamespace(patient_id=pid, cohort_id="TCGA-LUAD",
                              publication_id="publication-test", simulated=False,
                              studies=[], annotation_count=0,
                              summary={"clinical_record_count": 0, "cards": [], "followup": []},
                              timeline={"events": [], "undated_records": []})
    with patch("vht_data_source.IsolatedLakehouseDataSource.publications", return_value=publications), \
         patch("vht_data_source.IsolatedLakehouseDataSource.patient", return_value=patient), \
         patch("vht_data_source.IsolatedLakehouseDataSource.predictions", return_value=[output]):
        app = AppTest.from_file(str(APP)).run(timeout=20)
        app.radio(key="vht-patient-source").set_value("TCGA publications").run(timeout=20)
        next(item for item in app.button if item.label == "Open retrospective TCGA publications").click().run()
        next(item for item in app.selectbox if item.label == "Patient").set_value(pid).run()
        assert not app.exception
        app.radio(key="patient_view_page").set_value("Imaging").run()
        next(item for item in app.selectbox if item.label == "Region").set_value("Kidneys").run()
        assert not app.exception
        next(item for item in app.selectbox if item.label == "Organ / system").set_value("Lungs").run()
        next(item for item in app.selectbox if item.label == "Model").set_value("survival_cox").run()
        assert not app.exception
        assert any(item.label == "Estimated survival" for item in app.metric)
        app.radio(key="patient_view_page").set_value("Predictions").run()
        assert not app.exception
        assert app.radio(key="prediction-workspace-publication-test").value == "Model library"
        assert len(next(item for item in app.selectbox if item.label == "Model").options) == 12
        assert any(item.label == "Estimated survival" for item in app.metric)
