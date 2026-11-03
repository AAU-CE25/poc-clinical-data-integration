"""Full-cohort profile: case coverage, identity, failure reporting and idempotency."""
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock
import pytest
from lakehouse_poc.lakehouse import full_cohort as f
from lakehouse_poc.lakehouse import prototype as p
from test_prototype import pilot, PID, CASE, XML

FILE='10000000-0000-0000-0000-000000000001'
OTHER='TCGA-34-5231'
OTHER_CASE='00000000-0000-0000-0000-000000000002'


def plan():
    c=dict(case_id=CASE,submitter_id=PID,project={'project_id':'TCGA-LUAD'})
    other=dict(case_id=OTHER_CASE,submitter_id=OTHER,project={'project_id':'TCGA-LUSC'})
    item=dict(file_id=FILE,file_name='patient.xml',file_size=len(XML),md5sum=hashlib.md5(XML).hexdigest(),
              access='open',data_type='Clinical Supplement',data_format='BCR XML',cases=[copy.deepcopy(c)])
    return dict(format=f.FORMAT,projects=list(f.PROJECTS),cases=[c,other],files=[item])


def land_fixture(plan,root):
    path=f.target_path(root,f.file_row(plan['files'][0]))
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(XML)


def test_case_coverage_does_not_require_imaging_or_other_modalities():
    value=plan(); f.validate_plan(value)
    assert f.summary(value)['cases_total']==2
    assert f.summary(value)['cases_without_xml']==1


@pytest.mark.parametrize('change', ['duplicate_case','wrong_patient','wrong_cohort','unsafe_file','bad_hash'])
def test_plan_rejects_contradictions(change):
    value=plan()
    if change=='duplicate_case': value['cases'].append(value['cases'][0])
    if change=='wrong_patient': value['files'][0]['cases'][0]['submitter_id']=OTHER
    if change=='wrong_cohort': value['files'][0]['cases'][0]['project']['project_id']='TCGA-LUSC'
    if change=='unsafe_file': value['files'][0]['file_name']='../bad.xml'
    if change=='bad_hash': value['files'][0]['md5sum']='bad'
    with pytest.raises(ValueError):f.validate_plan(value)


def test_pagination_reads_every_page_and_rejects_duplicates():
    responses=[]
    for items in [[{'case_id':'a'}],[{'case_id':'b'}]]:
        r=Mock();r.json.return_value={'data':{'pagination':{'total':2},'hits':items}};responses.append(r)
    client=Mock();client.get.side_effect=responses
    assert len(f.pages(client,'cases',{},'case_id',1))==2
    client.get.side_effect=[responses[0],responses[0]]
    with pytest.raises(ValueError,match='Duplicate'):f.pages(client,'cases',{},'case_id',1)


def test_download_reuses_verified_file_and_reports_missing_xml(tmp_path):
    value=plan();land_fixture(value,tmp_path/'raw');client=Mock()
    rows=f.download_plan(value,tmp_path/'raw',tmp_path/'report.json',client)
    assert {r['status'] for r in rows}=={'already_verified','no_clinical_xml'}
    client.get.assert_not_called()


def test_download_failure_reported_and_other_cases_retained(tmp_path):
    value=plan();client=Mock();client.get.side_effect=f.requests.ConnectionError('offline')
    rows=f.download_plan(value,tmp_path/'raw',tmp_path/'report.json',client)
    assert {r['status'] for r in rows}=={'download_failed','no_clinical_xml'}
    assert json.loads((tmp_path/'report.json').read_text())['processed']==2


def test_full_publish_case_only_patient_and_repeat(pilot,tmp_path):
    archive,kwargs,_,_=pilot
    value=plan();land_fixture(value,kwargs['raw_root'])
    args=(value,archive,kwargs['raw_root'],kwargs['output'],tmp_path/'report.json')
    first=f.publish_plan(*args)
    assert all(r['status']=='published' for r in first)
    assert len(first)==2
    other=next(r for r in first if r['patient_id']==OTHER)
    b=p.read_bundle(kwargs['output'],other['bundle_id'])
    assert b['records']['clinical_facts']==[]
    assert b['records']['participants'][0]['project_id']=='TCGA-LUSC'
    assert 'case.json' in b['sources'] and 'clinical.xml' not in b['sources']
    assert f.publish_plan(*args)==first


def test_ambiguous_xml_gets_explicit_case_only_status(pilot):
    archive,kwargs,_,_=pilot
    value=plan();dup=dict(value['files'][0],file_id='20000000-0000-0000-0000-000000000001')
    value['files'].append(dup);f.validate_plan(value)
    raw=archive.read_bytes();export=f.read_export(raw)
    inputs,status=f.patient_inputs(value['cases'][0],value['files'],raw,export,kwargs['raw_root'])
    assert status=='ambiguous_clinical_xml' and not inputs['clinical']
    assert inputs['clinical_source']=='case.json'


def test_failed_parse_not_disguised_as_case_only(pilot,tmp_path):
    archive,kwargs,_,_=pilot
    value=plan();land_fixture(value,kwargs['raw_root'])
    bad=XML.replace(PID.encode(),OTHER.encode())
    value['files'][0].update(file_size=len(bad),md5sum=hashlib.md5(bad).hexdigest())
    f.target_path(kwargs['raw_root'],f.file_row(value['files'][0])).write_bytes(bad)
    rows=f.publish_plan(value,archive,kwargs['raw_root'],kwargs['output'],tmp_path/'report.json')
    assert next(r for r in rows if r['patient_id']==PID)['status']=='failed'
    assert next(r for r in rows if r['patient_id']==OTHER)['status']=='published'
