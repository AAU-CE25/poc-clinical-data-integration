"""Regression checks for imaging preparation without legacy clinical CSVs."""
import copy
import json
from pathlib import Path
import shutil
from uuid import uuid4

import pytest

from vht_cohort_index import patient_index_from_plan, idc_patient_pairs
from prepare_imaging import run
from tests.test_prepare_imaging import dataset


def plan(cases=None):
    return {
        'format': 'vht-full-clinical-1',
        'projects': ['TCGA-LUAD', 'TCGA-LUSC'],
        'cases': cases if cases is not None else [
            {'case_id': str(uuid4()), 'submitter_id': 'TCGA-AA-0001',
             'project': {'project_id': 'TCGA-LUAD'}},
            {'case_id': str(uuid4()), 'submitter_id': 'TCGA-BB-0002',
             'project': {'project_id': 'TCGA-LUSC'}},
        ],
        'files': [],  # No XML required for identity lookup.
    }


def write_plan(root, value):
    path = root/'database/data/full_cohort/plan.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


def test_both_cohorts_and_case_only_without_csv(tmp_path):
    p = write_plan(tmp_path, plan())
    assert patient_index_from_plan(p) == {
        'TCGA-AA-0001': {'TCGA-LUAD'}, 'TCGA-BB-0002': {'TCGA-LUSC'}}
    assert idc_patient_pairs(p) == {
        ('tcga_luad','TCGA-AA-0001'), ('tcga_lusc','TCGA-BB-0002')}
    assert not list(tmp_path.rglob('*.csv'))


def test_missing_plan_gives_actionable_error(tmp_path):
    with pytest.raises(FileNotFoundError, match='Run notebook 08'):
        patient_index_from_plan(tmp_path/'absent.json')


@pytest.mark.parametrize('error', ['format', 'empty', 'duplicate_patient',
                                  'duplicate_case', 'wrong_project', 'bad_barcode'])
def test_bad_identities_fail(tmp_path, error):
    value = plan()
    if error == 'format': value['format']='unknown'
    if error == 'empty': value['cases']=[]
    if error == 'duplicate_patient': value['cases'][1]['submitter_id']='TCGA-AA-0001'
    if error == 'duplicate_case': value['cases'][1]['case_id']=value['cases'][0]['case_id']
    if error == 'wrong_project': value['cases'][1]['project']['project_id']='TCGA-BRCA'
    if error == 'bad_barcode': value['cases'][0]['submitter_id']='../bad'
    with pytest.raises(ValueError): patient_index_from_plan(write_plan(tmp_path,value))


def test_prepare_reuse_and_unknown_patient_without_csv(tmp_path):
    p = write_plan(tmp_path, plan())
    visuals=tmp_path/'Visuals'
    incoming=visuals/'data/dicom_incoming'
    incoming.mkdir(parents=True)
    dataset(patient='TCGA-BB-0002').save_as(incoming/'seg.dcm', enforce_file_format=True)
    manifest=visuals/'imaging_manifest.json'
    missing_config=visuals/'does_not_exist.json'
    first=run(incoming, missing_config, manifest, cohort_plan=p)
    assert first['prepared']==1 and first['errors']==0
    record=json.loads(manifest.read_text())['studies'][0]
    assert record['cohort_id']=='TCGA-LUSC'
    assert record['patient_id']=='TCGA-BB-0002'
    assert run(incoming, missing_config, manifest, cohort_plan=p)['reused']==1
    dataset(patient='TCGA-CC-0003', sop='1.2.3.7').save_as(
        incoming/'unknown.dcm', enforce_file_format=True)
    assert run(incoming, missing_config, manifest, cohort_plan=p)['errors']==1
    assert len(json.loads(manifest.read_text())['studies'])==1
    assert not list(tmp_path.rglob('*.csv'))


def execute_notebook(name, namespace=None):
    nb=json.loads((Path(__file__).resolve().parent.parent/name).read_text())
    ns={} if namespace is None else namespace
    for cell in nb['cells']:
        if cell['cell_type']=='code': exec(compile(''.join(cell['source']),name,'exec'),ns)
    return ns


def test_05_bundled_restore_selection_without_legacy_csv(tmp_path, monkeypatch):
    write_plan(tmp_path,plan())
    visuals=tmp_path/'Visuals'; visuals.mkdir()
    inventory=[]
    for pid, collection, group, sop in [
        ('TCGA-AA-0001','tcga_luad','fdg','1.2.3.8'),
        ('TCGA-BB-0002','tcga_lusc','nodules','1.2.3.9')]:
        ds=dataset(patient=pid,sop=sop)
        folder=visuals/'data'/('dicom_incoming' if group=='fdg' else 'dicom_nodules')
        folder.mkdir(parents=True)
        dest=folder/'seg.dcm'; ds.save_as(dest,enforce_file_format=True)
        import hashlib
        inventory.append(dict(patient_id=pid,collection_id=collection,annotation_group=group,
            series_uid=str(ds.SeriesInstanceUID),study_uid=str(ds.StudyInstanceUID),
            sop_uid=sop,sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),
            series_description='Synthetic SEG',series_size_MB=.001))
    outside=copy.deepcopy(inventory[0]); outside['patient_id']='TCGA-CC-0003'
    outside['series_uid']='1.2.3.10'; inventory.append(outside)
    wrong=copy.deepcopy(inventory[0]); wrong['collection_id']='tcga_lusc'
    wrong['series_uid']='1.2.3.11'; inventory.append(wrong)
    (visuals/'SOURCE_INVENTORY.json').write_text(json.dumps(inventory))
    monkeypatch.chdir(visuals)
    ns=execute_notebook('05_download_imaging.ipynb')
    assert set(ns['selected']['PatientID'])=={'TCGA-AA-0001','TCGA-BB-0002'}
    assert all(not pending for pending in ns['pending'].values())
    assert ns['client'] is None  # No network needed to reuse verified sources.
    assert not (visuals/'cohorts.json').exists()
    assert not (visuals/'data/luad/patient_baseline.csv').exists()


def test_04_clean_start_one_group_and_rerun(tmp_path,monkeypatch):
    write_plan(tmp_path,plan())
    visuals=tmp_path/'Visuals'; visuals.mkdir()
    for name in ('prepare_imaging.py','vht_cohort_index.py'):
        shutil.copy(Path(__file__).resolve().parent.parent/name,visuals/name)
    incoming=visuals/'data/dicom_nodules'; incoming.mkdir(parents=True)
    ds=dataset(patient='TCGA-BB-0002'); ds.SegmentSequence[1].SegmentLabel='Nodule'
    ds.save_as(incoming/'seg.dcm',enforce_file_format=True)
    monkeypatch.chdir(visuals)
    ns=execute_notebook('04_prepare_imaging.ipynb')
    assert ns['combined']['prepared']==1
    assert ns['summary']=={'patients_with_imaging':1,'imaging_studies':1,'annotation_sets':1}
    ns=execute_notebook('04_prepare_imaging.ipynb')
    assert ns['combined']['reused']==1 and ns['combined']['errors']==0
    assert not list(visuals.rglob('*.csv'))
