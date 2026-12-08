"""Exercise the data-free library and prevent stale request/patient displays."""
import json
from types import SimpleNamespace

from streamlit.testing.v1 import AppTest

from vht_model_catalog import load_catalog
from vht_model_library import _context_key


APP = "from vht_model_library import render_model_library\nrender_model_library()"


def element(elements, label):
    return next(item for item in elements if item.label == label)


def downloads(app):
    return [item.proto.label for item in app.get("download_button")]


def test_every_registered_model_is_selectable_without_patient_database():
    app = AppTest.from_string(APP).run(timeout=15)
    assert not app.exception
    assert len(element(app.selectbox, "Model").options) == 12
    for model in load_catalog():
        element(app.selectbox, "Model").set_value(model["id"]).run()
        assert not app.exception
        assert element(app.selectbox, "Model").value == model["id"]
        assert element(app.button, "Run model").disabled
        draft = json.loads(element(app.text_area, "Input draft (JSON)").value)
        assert draft and all(value is None for value in draft.values())
        assert "Download prepared request" not in downloads(app)


def test_organ_and_task_filters_limit_model_selection():
    app = AppTest.from_string(APP).run()
    element(app.selectbox, "Organ / system").set_value("Kidneys").run()
    assert len(element(app.selectbox, "Model").options) == 2  # KFRE + anatomy
    element(app.selectbox, "Task").set_value("Future risk").run()
    assert element(app.selectbox, "Model").value == "kfre"
    assert len(element(app.selectbox, "Model").options) == 1
    element(app.text_input, "Search models").set_value("no matching model").run()
    assert not app.exception
    assert not any(item.label == "Model" for item in app.selectbox)
    assert not app.get("download_button")


def test_only_complete_request_is_planned_and_edited_draft_removes_stale_download():
    app = AppTest.from_string(APP).run()
    element(app.selectbox, "Model").set_value("kfre").run()
    assert all(value is None for value in json.loads(element(app.text_area, "Input draft (JSON)").value).values())
    assert element(app.button, "Prepare request").disabled
    element(app.text_area, "Input draft (JSON)").set_value(json.dumps(dict(age=60, sex="male", egfr=35, uacr=100, calibration_region="North America", eligibility_confirmed=True))).run()
    assert not element(app.button, "Prepare request").disabled
    element(app.button, "Prepare request").click().run()
    key = _context_key("global", None) + "-kfre-prepared"
    request = app.session_state[key]["request"]
    assert request["status"] == "planned" and request["result"] is None
    assert request["execution"]["executed"] is False
    assert request["input_check"]["complete"]
    assert not request["execution"]["submitted"]
    assert element(app.button, "Run model").disabled
    assert "Download prepared request" in downloads(app)
    element(app.text_area, "Input draft (JSON)").set_value('{"age": NaN}').run()
    assert not app.exception
    assert app.error
    assert element(app.button, "Prepare request").disabled
    assert key not in app.session_state
    assert "Download prepared request" not in downloads(app)


def test_patient_switch_does_not_reuse_another_patients_prepared_request():
    source = '''
import streamlit as st
from types import SimpleNamespace
from vht_model_library import render_model_library
pid = st.selectbox("Test patient", ["A", "B"])
patient = SimpleNamespace(patient_id=pid, publication_id="pub-"+pid,
                          cohort_id="TCGA-LUAD", simulated=False)
render_model_library(patient=patient, scope="test")
'''
    app = AppTest.from_string(source).run()
    element(app.selectbox, "Model").set_value("kfre").run()
    assert all(value is None for value in json.loads(element(app.text_area, "Input draft (JSON)").value).values())
    assert element(app.button, "Prepare request").disabled
    element(app.text_area, "Input draft (JSON)").set_value(json.dumps(dict(age=60, sex="male", egfr=35, uacr=100, calibration_region="North America", eligibility_confirmed=True))).run()
    assert not element(app.button, "Prepare request").disabled
    element(app.button, "Prepare request").click().run()
    assert "Download prepared request" in downloads(app)
    element(app.selectbox, "Test patient").set_value("B").run()
    element(app.selectbox, "Model").set_value("kfre").run()
    assert not app.exception
    assert "Download prepared request" not in downloads(app)
    assert all(value is None for value in json.loads(element(app.text_area, "Input draft (JSON)").value).values())
    assert element(app.button, "Prepare request").disabled
    element(app.text_area, "Input draft (JSON)").set_value(json.dumps(dict(age=60, sex="male", egfr=35, uacr=100, calibration_region="North America", eligibility_confirmed=True))).run()
    assert not element(app.button, "Prepare request").disabled
    element(app.button, "Prepare request").click().run()
    context = SimpleNamespace(patient_id="B", publication_id="pub-B",
                              cohort_id="TCGA-LUAD", simulated=False)
    key = _context_key("test", context) + "-kfre-prepared"
    assert app.session_state[key]["request"]["patient_context"]["patient_id"] == "B"


def test_survival_rejects_outside_cohort_before_loading_published_predictions():
    source = '''
from types import SimpleNamespace
from vht_model_library import render_model_library
def forbidden_loader(patient):
    raise AssertionError("LUSC must not load a LUAD survival curve")
patient = SimpleNamespace(patient_id="test", publication_id="test-pub",
                          cohort_id="TCGA-LUSC", simulated=False)
render_model_library(patient=patient, published_loader=forbidden_loader)
'''
    app = AppTest.from_string(source).run()
    assert not app.exception and not app.error
    assert any("No output is assigned to this cohort" in item.value for item in app.info)
