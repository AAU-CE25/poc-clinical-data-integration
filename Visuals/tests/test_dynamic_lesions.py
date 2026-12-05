import numpy as np
from vht_dynamic_demo import LESIONS, OBSERVATIONS, snapshot, forecast, verification, lesion_mesh, lesion_center


def test_selecting_lesion_changes_history_and_forecast():
    for version in range(len(OBSERVATIONS)):
        primary=snapshot(version,version,LESIONS[0])
        nodule=snapshot(version,version,LESIONS[1])
        assert len(primary)==len(nodule)==version+1
        assert primary[-1].volume != nodule[-1].volume
        for lesion,history in zip(LESIONS,(primary,nodule)):
            for points in forecast(version,version,lesion).values():
                assert points[0]==(history[-1].day,history[-1].volume)
            assert forecast(version,version,lesion)==forecast(version,len(OBSERVATIONS)-1,lesion)
            assert not verification(version,version,"Treatment A",lesion)


def test_separate_lesion_centers_and_exact_volume():
    import trimesh
    primary,nodule=[snapshot(0,0,lesion)[0] for lesion in LESIONS]
    assert np.linalg.norm(lesion_center(primary,None)-lesion_center(nodule,None))>0
    for obs in (primary,nodule):
        v,f=lesion_mesh(obs)
        assert np.isclose(abs(trimesh.Trimesh(vertices=v,faces=f,process=False).volume)/1000,obs.volume)
