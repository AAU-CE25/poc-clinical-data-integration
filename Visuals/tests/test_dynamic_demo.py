import numpy as np
import pytest
import trimesh
from vht_dynamic_demo import OBSERVATIONS, SCENARIOS, snapshot, forecast, verification, lesion_mesh, anatomy_figure


def test_replay_does_not_expose_future_observations():
    for version in range(len(OBSERVATIONS)):
        assert snapshot(version, version) == OBSERVATIONS[:version+1]
    with pytest.raises(ValueError):
        snapshot(2, 1)


def test_forecast_version_is_frozen_and_rebased():
    for version, obs in enumerate(OBSERVATIONS):
        assert forecast(version, version) == forecast(version, len(OBSERVATIONS)-1)
        for points in forecast(version, version).values():
            assert points[0] == (obs.day, obs.volume)
            assert all(day >= obs.day for day, _ in points)


def test_later_observation_comparison_requires_arrival():
    assert not verification(0, 0, SCENARIOS[1])
    rows = verification(0, 2, SCENARIOS[1])
    assert [r[0] for r in rows] == [30, 60]
    assert all(np.isclose(o-p, e) for _, p, o, e in rows)


def test_synthetic_geometry_matches_declared_volumes():
    for obs in OBSERVATIONS:
        v,f = lesion_mesh(obs)
        mesh = trimesh.Trimesh(vertices=v, faces=f, process=False)
        assert np.isclose(abs(mesh.volume)/1000, obs.volume)
    fig = anatomy_figure([("Example", OBSERVATIONS[0], 8.0, "#ee9944")])
    assert len(fig.data) == 3
