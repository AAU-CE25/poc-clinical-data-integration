import numpy as np
import trimesh
from vht_progression_geometry import (
    comparison_pairs, transformed_vertices, mesh_comparison, SCENARIOS, DAYS, SITE_EXAMPLES,
)


def test_comparison_requires_distinct_dated_study_and_same_role_algorithm():
    earlier = dict(patient_id="p", study_uid="a", study_date="20000211",
                   algorithm="CT example", nodule_mesh="a.stl")
    later = dict(earlier, study_uid="b", study_date="20000419", nodule_mesh="b.stl")
    assert comparison_pairs([later, earlier], "Nodules") == [(earlier, later)]
    assert not comparison_pairs([earlier, dict(later, study_uid="a")], "Nodules")
    assert not comparison_pairs([earlier, dict(later, algorithm="PET example")], "Nodules")
    assert not comparison_pairs([earlier, dict(later, study_date="not a date")], "Nodules")
    assert not comparison_pairs([earlier, dict(later, patient_id="q")], "Nodules")


def test_volume_preserving_aspect_change_and_baseline():
    m = trimesh.creation.icosphere(subdivisions=2, radius=5)
    v = m.vertices + [7, 9, 4]
    np.testing.assert_array_equal(transformed_vertices(v, 1, True, 0), v)
    for ratio in (.64, 1., 1.95):
        for shape in (False, True):
            changed = transformed_vertices(v, ratio, shape, 84)
            volume = trimesh.Trimesh(vertices=changed, faces=m.faces, process=False).volume
            np.testing.assert_allclose(volume/m.volume, ratio)
            np.testing.assert_allclose((changed.min(0)+changed.max(0))/2, (v.min(0)+v.max(0))/2)


def test_fixed_scale_and_sample_shapes():
    m = trimesh.creation.icosphere(subdivisions=1)
    v,f = m.vertices,m.faces
    fig = mesh_comparison([("A",v,f,"red"),("B",2*v,f,"blue")],(v,f),20)
    assert len(fig.data) == 4
    assert fig.layout.scene.xaxis.range == fig.layout.scene2.xaxis.range == (-20,20)
    for _,values in SCENARIOS.values():
        assert len(values)==len(DAYS) and values[0]==100
    for series in SITE_EXAMPLES.values():
        assert all(len(s)==len(DAYS) and s[0]==0 for s in series)


def test_five_observations_and_signed_change():
    from vht_progression_geometry import percent_change
    studies=[dict(patient_id="p",study_uid=str(i),study_date=f"2000{i:02d}01",
                  algorithm="CT example",nodule_mesh=f"{i}.stl") for i in range(1,6)]
    pairs=comparison_pairs(studies,"Nodules")
    assert len(pairs)==10
    assert (studies[0],studies[-1]) in pairs
    assert percent_change(50,25)==-50
    assert percent_change(25,50)==100
    assert percent_change(0,5) is None
    assert percent_change(None,5) is None
    assert percent_change(5,None) is None
    np.testing.assert_allclose(percent_change(6.5414,8.5738),31.07,atol=.02)


def test_cumulative_risk_and_interval_change():
    from vht_progression_geometry import risk_change_rates
    for series in SITE_EXAMPLES.values():
        for values in series:
            assert all(0 <= v <= 100 for v in values)
            rates=risk_change_rates(values)
            assert rates[0] is None
            np.testing.assert_allclose(rates[1:],np.diff(values))
    assert risk_change_rates([0,5,15],[0,14,42])==[None,5.,5.]
    import pytest
    with pytest.raises(ValueError):
        risk_change_rates([0,5,3],[0,14,28])
