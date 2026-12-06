"""Integration check for the optional local I3LUNG release."""
from pathlib import Path
import pytest
from vht_i3lung import load_cohort

def test_published_sample():
    base = Path(__file__).resolve().parents[1] / "data/i3lung"
    data, results = base / "I3LUNG_DATA.zip", base / "i3lung_prediction_sample.zip"
    if not all(p.is_file() for p in (data, results)):
        pytest.skip("Optional I3LUNG release is not installed")
    cb, out, _, features, predictions = load_cohort(data, results)
    assert len(cb) == 2075 and len(predictions) == 98
    assert sum(len(v) == 3 for v in predictions.values()) == 71
    assert "105" in features["Radiomics"] and out["105"]["OS_24"] == "1.0"
    assert predictions["105"]["OS_24"][""] == pytest.approx(.4306086356)
    assert predictions["105"]["OS_24"]["cb-only/"] == pytest.approx(.5985270372)
