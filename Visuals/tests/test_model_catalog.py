"""Catalogue integration and preflight checks must never invent readiness."""
import copy

import pytest

from vht_model_catalog import check_inputs, filter_models, get_model, load_catalog


EXPECTED_IDS = {
    "survival_cox", "kfre", "amap", "prevent", "sybil", "mirai",
    "totalsegmentator", "brock", "picai", "brainager", "meld3", "monai_lung_nodule",
}


def kfre_inputs():
    return {"age": 65, "sex": "female", "egfr": 35, "uacr": 150,
            "calibration_region": "Non-North America", "eligibility_confirmed": True}


def test_complete_portfolio_has_sources_requirements_and_honest_readiness():
    models = load_catalog()
    assert {m["id"] for m in models} == EXPECTED_IDS
    assert len(models) == len(EXPECTED_IDS)
    for model in models:
        assert model["source_url"].startswith("https://")
        assert model["organs"] and model["input_requirements"] and model["limitations"]
        assert model["next_steps"] and model["runtime"] and model["access"]
        assert model["runtime_ready"] is False
        assert model["artifact_version"] is None
        if model["id"] == "survival_cox":
            assert model["integration_kind"] == "published_results"
        else:
            assert model["integration_kind"] == "planned_adapter"
            assert "execution pending" in model["readiness"]


def test_catalogue_reads_do_not_share_mutable_state():
    first = get_model("kfre")
    first["input_requirements"][0]["required"] = False
    assert get_model("kfre")["input_requirements"][0]["required"] is True


def test_unknown_model_fails_explicitly():
    with pytest.raises(KeyError, match="Unknown model"):
        get_model("unknown")


def test_model_filter_combines_organ_task_and_search():
    assert [m["id"] for m in filter_models("Kidneys", "Future risk")] == ["kfre"]
    assert [m["id"] for m in filter_models("Lungs", "Future risk", " SYBIL ")] == ["sybil"]
    assert filter_models("Breast", "Segmentation") == []
    assert [m["id"] for m in filter_models("Whole body")] == ["totalsegmentator"]
    assert {m["id"] for m in filter_models("Prostate")} == {"picai", "totalsegmentator"}


def test_empty_payload_reports_exact_required_fields_without_fake_defaults():
    result = check_inputs("kfre", {})
    assert set(result["missing"]) == set(kfre_inputs())
    assert result["supplied"] == []
    assert result["invalid"] == []
    assert result["complete"] is False


def test_compatible_scalar_payload_passes_preflight_but_runtime_is_still_pending():
    result = check_inputs("kfre", kfre_inputs())
    assert result["complete"]
    assert not result["missing"] and not result["invalid"]
    assert not get_model("kfre")["runtime_ready"]


@pytest.mark.parametrize("value", [True, False, "35", float("nan"), float("inf"),
                                   float("-inf"), -1, 0, 60, 10**1000])
def test_invalid_renal_function_is_not_coerced_or_accepted(value):
    inputs = kfre_inputs()
    inputs["egfr"] = value
    result = check_inputs("kfre", inputs)
    assert not result["complete"]
    assert result["invalid"]


def test_units_are_explicit_and_never_silently_converted():
    inputs = kfre_inputs()
    inputs["uacr"] = {"value": 150, "unit": "mg/g"}
    assert check_inputs("kfre", inputs)["complete"]
    inputs["uacr"]["unit"] = "mg/mmol"
    result = check_inputs("kfre", inputs)
    assert not result["complete"]
    assert any("no conversion" in error for error in result["invalid"])


def test_unconfirmed_population_remains_blocked():
    inputs = kfre_inputs()
    inputs["eligibility_confirmed"] = False
    result = check_inputs("kfre", inputs)
    assert "eligibility_confirmed" in result["supplied"]
    assert "eligibility_confirmed" not in result["missing"]
    assert not result["complete"]


def test_unknown_fields_and_invalid_enums_are_reported():
    inputs = kfre_inputs()
    inputs["eGFR"] = 35
    inputs["sex"] = "unknown"
    result = check_inputs("kfre", inputs)
    assert any("Unknown input: eGFR" in error for error in result["invalid"])
    assert any("choose one of" in error for error in result["invalid"])


def test_optional_missing_survival_inputs_are_not_replaced_with_zero():
    result = check_inputs("survival_cox", {"age": 60, "sex": "male", "stage": "II"})
    assert result["complete"]
    assert set(result["supplied"]) == {"age", "sex", "stage"}


@pytest.mark.parametrize("reference", ["scan.nii.gz", "existing-asset-001",
                                       {"asset_id": "001", "verified": True}])
def test_image_reference_cannot_claim_verified_pixels_or_preprocessing(reference):
    result = check_inputs("sybil", {"ldct_series": reference, "eligibility_confirmed": True})
    assert not result["complete"]
    assert result["invalid"]


def test_prevent_thirty_year_horizon_checks_age_independently_of_other_missing_inputs():
    result = check_inputs("prevent", {"age": 60, "risk_horizon": "30 years"})
    assert any("30-year" in error for error in result["invalid"])
    younger = check_inputs("prevent", {"age": 59, "risk_horizon": "30 years"})
    assert not any("30-year" in error for error in younger["invalid"])


def test_boolean_false_is_a_supplied_value():
    result = check_inputs("prevent", {"diabetes": False})
    assert "diabetes" in result["supplied"]
    assert "diabetes" not in result["missing"]
    assert not result["invalid"]


def test_nodule_count_requires_whole_number():
    result = check_inputs("brock", {"nodule_count": 1.5})
    assert any("whole number" in error for error in result["invalid"])


def test_score_segmentation_and_detection_semantics_remain_distinct():
    assert get_model("amap")["output_kind"] == "score"
    assert get_model("meld3")["output_kind"] == "score"
    assert get_model("totalsegmentator")["output_kind"] == "segmentation"
    assert get_model("picai")["output_kind"] == "detection_map"
    assert get_model("monai_lung_nodule")["output_kind"] == "detection_boxes"


@pytest.mark.parametrize("payload", [None, [], "{}", 1])
def test_non_object_payload_is_rejected_without_exception(payload):
    result = check_inputs("kfre", payload)
    assert not result["complete"]
    assert result["invalid"] == ["Inputs must be a JSON object."]
