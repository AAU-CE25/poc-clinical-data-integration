import pytest
from vht_dynamic_demo import OBSERVATIONS
from vht_dynamic_clinical import clinical_history, survival_samples, risk_samples, SITES, SCENARIOS


def test_clinical_history_is_aligned_and_version_limited():
    for version, observation in enumerate(OBSERVATIONS):
        history = clinical_history(version)
        assert len(history) == version+1
        assert history[-1].day == observation.day
    with pytest.raises(ValueError):
        clinical_history(len(OBSERVATIONS))


def test_versioned_example_probability_ranges():
    for version in range(len(OBSERVATIONS)):
        survival = [p for _,p in survival_samples(version)]
        assert survival[0] == 100
        assert all(0 <= b <= a <= 100 for a,b in zip(survival,survival[1:]))
        for scenario in SCENARIOS:
            for site in SITES:
                risk = [p for _,p in risk_samples(version,scenario,site)]
                assert risk[0] == 0
                assert all(0 <= a <= b <= 100 for a,b in zip(risk,risk[1:]))
