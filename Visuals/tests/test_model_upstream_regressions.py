"""Preserve upstream anatomy and reference comparisons during catalog integration."""

import numpy as np
import pytest

import vht_imaging
from vht_feature_comparison import segment_values, tcga_reference


def test_hiding_lungs_preserves_anatomical_scale(monkeypatch):
    faces = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]])
    surfaces = {
        "lung": np.array([[0, 0, 0], [100, 0, 0], [0, 200, 0], [0, 0, 400]]),
        "tumour": np.array([[30, 40, 80], [40, 40, 80], [30, 50, 80], [30, 40, 90]]),
    }
    monkeypatch.setattr(vht_imaging, "read_surface", lambda path: (surfaces[path], faces))
    figure = vht_imaging.imaging_figure({
        "study_uid": "synthetic-study", "lung_mesh": "lung", "tumour_mesh": "tumour",
    })
    scene = figure.layout.scene
    assert scene.aspectmode == "manual"
    assert (scene.aspectratio.x, scene.aspectratio.y, scene.aspectratio.z) == pytest.approx((0.25, 0.5, 1))
    assert scene.xaxis.range == pytest.approx((-8, 108))
    assert scene.yaxis.range == pytest.approx((-16, 216))
    assert scene.zaxis.range == pytest.approx((-32, 432))
    original_scene = scene.to_plotly_json()
    original_tumour = np.column_stack((figure.data[1].x, figure.data[1].y, figure.data[1].z))

    for label, expected_visibility in (("Tumour only", (False, True)), ("Show all", (True, True))):
        button = next(button for button in figure.layout.updatemenus[0].buttons if button.label == label)
        assert button.method == "restyle"
        figure.plotly_restyle(button.args[0])
        assert tuple(trace.visible for trace in figure.data) == expected_visibility
        assert figure.layout.scene.to_plotly_json() == original_scene
        np.testing.assert_array_equal(
            np.column_stack((figure.data[1].x, figure.data[1].y, figure.data[1].z)),
            original_tumour,
        )


def test_reference_uses_other_patients_earliest_matching_measurement():
    def study(patient, date, voxels, **overrides):
        record = {
            "patient_id": patient,
            "study_date": date,
            "seg_sop_uid": "seg-a",
            "cohort_id": "TCGA-LUAD",
            "algorithm": "source-algorithm",
            "units": "mm",
            "preparation": {
                "spacing_mm": [1, 2, 3],
                "segments": [{"role": "tumour", "label": "Tumour", "positive_voxels": voxels}],
            },
        }
        return {**record, **overrides}

    selected = study("selected", "20200101", 1000)
    feature = "Tumour · annotated volume (cm³)"
    assert segment_values(selected) == {feature: pytest.approx(6.0)}
    candidates = [
        study("reference-2", "20200301", 900),
        study("reference-1", "20200103", 800),
        study("selected", "20180101", 9999),
        study("reference-2", "20190101", 7777, algorithm="different-algorithm"),
        study("reference-2", "20190102", 6666, cohort_id="TCGA-LUSC"),
        study("reference-1", "20200101", 5555, preparation={
            "spacing_mm": [1, 2, 3],
            "segments": [{"role": "lung", "label": "Lung", "positive_voxels": 5555}],
        }),
        study("reference-1", "20200102", 400, seg_sop_uid="seg-b"),
        study("reference-1", "20200102", 200),
        study("reference-2", "20200201", 500),
        study("wrong-units", "20180101", 3333, units="cm"),
        study("", "20180101", 2222),
    ]
    assert tcga_reference(selected, feature, candidates) == pytest.approx([1.2, 3.0])
    assert tcga_reference(selected, feature, list(reversed(candidates))) == pytest.approx([1.2, 3.0])
