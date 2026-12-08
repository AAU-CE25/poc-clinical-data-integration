"""Request plans preserve identity and blockers without becoming predictions."""
import json

import pytest

from vht_model_catalog import load_catalog
from vht_model_requests import build_request, input_template, parse_inputs, request_json


@pytest.mark.parametrize("text", ["[]", "null", '{"age": NaN}', '{"age": Infinity}',
                                 '{"age": 1e999}', '{"age": 60, "age": 70}'])
def test_ambiguous_or_nonfinite_input_drafts_are_rejected(text):
    with pytest.raises(ValueError):
        parse_inputs(text)


def test_all_models_can_be_planned_without_invented_inputs_or_results():
    for model in load_catalog():
        inputs = input_template(model["id"])
        assert inputs and all(value is None for value in inputs.values())
        plan = build_request(model["id"], inputs)
        assert plan["status"] == "planned"
        assert plan["result"] is None
        assert not plan["execution"]["submitted"] and not plan["execution"]["executed"]
        assert plan["execution"]["blockers"]
        assert plan["input_check"]["missing"]
        assert plan["artifact_sha256"] is None and plan["model_version"] is None
        assert json.loads(request_json(plan)) == plan


def test_complete_tabular_draft_still_cannot_claim_runtime_execution():
    inputs = dict(age=60, sex="male", egfr=35, uacr=100,
                  calibration_region="North America", eligibility_confirmed=True)
    plan = build_request("kfre", inputs, patient="P-1", publication_id="publication-1")
    assert plan["input_check"]["complete"]
    assert plan["execution"]["blockers"] and not plan["execution"]["executed"]
    assert plan["patient_context"]["binding"] == "display_context_only"
    assert plan["input_provenance"] == "user_entered_unverified_draft"


def test_each_plan_has_distinct_identity_and_fingerprint_tracks_input_context():
    first = build_request("kfre", {}, patient="A", publication_id="v1")
    repeat = build_request("kfre", {}, patient="A", publication_id="v1")
    other_patient = build_request("kfre", {}, patient="B", publication_id="v1")
    other_publication = build_request("kfre", {}, patient="A", publication_id="v2")
    changed = build_request("kfre", {"age": 55}, patient="A", publication_id="v1")
    assert first["request_id"] != repeat["request_id"]
    assert first["input_fingerprint"] == repeat["input_fingerprint"]
    assert len({p["input_fingerprint"] for p in
                (first, other_patient, other_publication, changed)}) == 4


def test_publication_requires_patient_and_inputs_cannot_embed_nonfinite_numbers():
    with pytest.raises(ValueError):
        build_request("kfre", {}, publication_id="v1")
    with pytest.raises(ValueError):
        build_request("kfre", {"age": float("nan")})
    with pytest.raises(ValueError):
        build_request("kfre", {}, patient=" ")


def test_unknown_fields_remain_visible_blockers_in_the_downloaded_plan():
    plan = build_request("kfre", {"egfr_typo": 35})
    assert any("egfr_typo" in error for error in plan["input_check"]["invalid"])
    assert any("egfr_typo" in error for error in plan["execution"]["blockers"])


def test_image_reference_is_not_a_verified_image_or_run():
    plan = build_request("sybil", {"ldct_series": "example/series", "eligibility_confirmed": True})
    assert not plan["input_check"]["complete"]
    assert any("not verified" in error for error in plan["input_check"]["invalid"])
    assert plan["result"] is None
