"""Keep the I3LUNG release outputs separate from future catalog requests.

Small synthetic archives exercise the real release reader and Streamlit view;
they do not stand in for external model inference or clinical validation.
"""
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from streamlit.testing.v1 import AppTest

from vht_i3lung import ENDPOINTS, FEATURES, VARIANTS
from vht_model_library import _context_key


def element(elements, label):
    return next(item for item in elements if item.label == label)


@pytest.fixture
def release(tmp_path):
    with ZipFile(tmp_path / "I3LUNG_DATA.zip", "w") as archive:
        archive.writestr("I3LUNG_DATA/cb.csv", "Subject,CENTER,SET\n105,1,TEST\n106,2,EXVAL\n")
        archive.writestr("I3LUNG_DATA/outcomes.csv",
                         "Subject,OS_6,OS_24,DCR\n105,1,0,1\n106,1,1,0\n")
        archive.writestr("I3LUNG_DATA/genomics.csv", "Subject\n105\n106\n")
        for feature in FEATURES:
            archive.writestr(f"I3LUNG_DATA/{feature}.csv", "Subject,example_feature\n105,2\n106,3\n")
    with ZipFile(tmp_path / "i3lung_prediction_sample.zip", "w") as archive:
        for endpoint in ENDPOINTS:
            for variant in VARIANTS:
                for subject, split in (("105", "TEST"), ("106", "EXVAL")):
                    outcome = int((subject, endpoint) not in (("105", "OS_24"), ("106", "DCR")))
                    probability = {"OS_6": .84, "OS_24": .43, "DCR": .68}[endpoint]
                    if variant:
                        probability -= .1
                    archive.writestr(
                        f"mlef_pipeline/results/{endpoint}/C2/CB_DP_PYRAD/{variant}prediction_{split}.csv",
                        f"Subject,y_true,y_proba\n{subject},{outcome},{probability}\n")
    return tmp_path


def app_for(directory):
    app = AppTest.from_string('''
from pathlib import Path
import streamlit as st
from vht_i3lung_views import render_i3lung
if "i3-page" not in st.session_state:
    st.session_state["i3-page"] = "Predictions"
render_i3lung(Path(st.session_state["release_path"]))
''')
    app.session_state["release_path"] = str(directory)
    app.run(timeout=20)
    if (directory / "I3LUNG_DATA.zip").is_file():
        assert element(app.selectbox, "Subject").value is None
        assert not app.dataframe and not app.get("plotly_chart")
        element(app.selectbox, "Subject").set_value("105").run()
    return app


def request_key(subject):
    context = SimpleNamespace(patient_id=f"I3LUNG:{subject}", cohort_id="I3LUNG",
                              publication_id=None, simulated=False)
    return _context_key("i3lung", context) + "-kfre-prepared"


def test_published_outputs_survive_catalog_navigation_and_subject_switch(release):
    app = app_for(release)
    assert not app.exception
    output_type = element(app.radio, "Output type")
    assert output_type.value == "Published survival"
    assert output_type.options == [
        "Published survival", "Published disease control", "Illustrative lesion & treatment progression",
        "Illustrative spatial field", "Illustrative metastatic progression", "Model library",
    ]
    assert any(node.value == "Models and outputs" for node in app.subheader)
    table = app.dataframe[0].value
    assert list(table["Endpoint"]) == ["6-month survival", "24-month survival"]
    assert list(table["Clinical + blood + pathology + radiomics"]) == ["84.0%", "43.0%"]
    assert any("No continuous survival curve" in item.value for item in app.caption)

    element(app.radio, "Output type").set_value("Published disease control").run()
    assert not app.exception
    assert list(app.dataframe[0].value["Endpoint"]) == ["Disease control"]
    assert app.dataframe[0].value.iloc[0]["Clinical + blood + pathology + radiomics"] == "68.0%"
    assert app.dataframe[0].value.iloc[0]["Recorded outcome"] == "Disease control recorded"

    element(app.radio, "Output type").set_value("Model library").run()
    assert not app.exception
    assert any("No output is assigned to this cohort" in item.value for item in app.info)
    assert not any(item.label == "Estimated survival" for item in app.metric)
    element(app.selectbox, "Organ / system").set_value("All organs").run()
    assert len(element(app.selectbox, "Model").options) == 12
    element(app.selectbox, "Model").set_value("kfre").run()
    assert all(value is None for value in json.loads(element(app.text_area, "Input draft (JSON)").value).values())
    assert element(app.button, "Prepare request").disabled
    element(app.text_area, "Input draft (JSON)").set_value(json.dumps(dict(age=60, sex="male", egfr=35, uacr=100, calibration_region="North America", eligibility_confirmed=True))).run()
    assert not element(app.button, "Prepare request").disabled
    element(app.button, "Prepare request").click().run()
    request = app.session_state[request_key("105")]["request"]
    assert request["patient_context"] == {
        "patient_id": "I3LUNG:105", "publication_id": None, "binding": "display_context_only"}
    assert request["status"] == "planned" and request["result"] is None
    assert request["execution"]["executed"] is False
    assert element(app.button, "Run model").disabled

    element(app.selectbox, "Subject").set_value("106").run()
    element(app.radio, "Output type").set_value("Model library").run()
    element(app.selectbox, "Organ / system").set_value("All organs").run()
    element(app.selectbox, "Model").set_value("kfre").run()
    assert not app.exception
    assert not any(item.proto.label == "Download prepared request" for item in app.get("download_button"))
    element(app.radio, "Output type").set_value("Published survival").run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[1]["Recorded outcome"] == "Alive at 24 months"


def test_i3lung_catalog_remains_available_without_prediction_sample(release):
    (release / "i3lung_prediction_sample.zip").unlink()
    app = app_for(release)
    assert not app.exception
    assert any("No published prediction" in item.value for item in app.info)
    element(app.radio, "Output type").set_value("Model library").run()
    assert not app.exception
    assert element(app.button, "Run model").disabled
    assert any("I3LUNG:105" in item.value for item in app.caption)


def test_missing_i3lung_release_reports_required_archive(tmp_path):
    app = app_for(tmp_path)
    assert not app.exception
    assert any("Place I3LUNG_DATA.zip" in item.value for item in app.info)
    assert not app.get("download_button")
