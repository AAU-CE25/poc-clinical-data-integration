"""Prediction storage must not change clinical publications or cross identities."""
import copy
import json

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

from lakehouse_poc.lakehouse.pilot_inputs import identity
from lakehouse_poc.lakehouse.predictions import (CONTEXT, TABLE, load_export,
    prediction_identity, publish_export, read_predictions, validate_prediction)


def prediction():
    features=dict(age=57.,sex='female',stage='II',smoking_status=None,pack_years=None)
    source=dict(kind='clinical_tsv_model_snapshot',archive_sha256='a'*64,
                feature_pipeline_sha256='b'*64)
    source['snapshot_id']=identity('TCGA-LUAD','TCGA-TEST',source['archive_sha256'],
                                    source['feature_pipeline_sha256'],features)
    row=dict(schema_version=1,patient_id='TCGA-TEST',cohort_id='TCGA-LUAD',
        model=dict(name='Cox_clinical',version='synthetic-v1',training_cohort='TCGA-LUAD',artifact_sha256='c'*64),
        endpoint='overall_survival',time_origin='recorded_diagnosis',time_unit='days',
        horizon_reference='time_origin',prediction_context=CONTEXT,prediction_day=None,
        input_cutoff_day=None,input_bundle_id=None,view_binding='patient_identity_only',
        input_snapshot=source,features=features,missing_inputs=['smoking_status','pack_years'],
        status='available',mode='out_of_fold',reason=None,evaluation_eligible=True,
        patient_excluded_from_model_fit=True,outer_fold=2,
        generation_source=dict(kind='stored_out_of_fold_curves',artifact_sha256='d'*64,fold_map_sha256='e'*64),
        survival_curve=dict(days=[0,365,730],probabilities=[1.,.8,.6],
            sampling='15_day_grid_plus_horizons',day_zero_anchor='one_before_positive_followup'),
        horizons=[dict(day=365,probability=.8),dict(day=730,probability=.6)])
    return seal(row)


def seal(row):
    row['prediction_id']=prediction_identity(row)
    return row


def export(tmp_path, rows):
    path=tmp_path/'export.json'
    path.write_text(json.dumps(dict(schema_version=1,predictions=rows)),encoding='utf-8')
    return path


@pytest.fixture
def lakehouse(tmp_path):
    root=tmp_path/'lakehouse'
    bundle=dict(participant_id='TCGA-TEST',records=dict(participants=[
        dict(participant_id='TCGA-TEST',project_id='TCGA-LUAD')]),predictions=None)
    write_deltalake(str(root/'gold/patient_bundles'),pa.Table.from_pylist([
        dict(bundle_id=identity(bundle),participant_id='TCGA-TEST',bundle_json=json.dumps(bundle))]))
    return root


@pytest.mark.parametrize('mutation',[
    lambda p:p.update(cohort_id='TCGA-LUSC'),
    lambda p:p.update(input_bundle_id='pretend-current-xml-is-input'),
    lambda p:p.update(input_cutoff_day=0),
    lambda p:p.update(prediction_day=0),
    lambda p:p.update(evaluation_eligible=False),
    lambda p:p.update(patient_excluded_from_model_fit=False),
    lambda p:p['survival_curve'].update(probabilities=[1.,.6,.8]),
    lambda p:p['survival_curve'].update(probabilities=[1.,float('nan'),.6]),
    lambda p:p['survival_curve'].update(days=[0,730,365]),
    lambda p:p['horizons'][0].update(probability=.2),
    lambda p:p['features'].update(age=999),
    lambda p:p['features'].update(stage='IV'),
])
def test_rejects_invalid_or_misrepresented_outputs(mutation):
    p=prediction();mutation(p)
    with pytest.raises(ValueError):
        seal(p)
        validate_prediction(p)


def test_checksum_detects_value_change():
    p=prediction();p['model']['version']='changed'
    with pytest.raises(ValueError,match='identity'):validate_prediction(p)


def test_idempotent_append_preserves_clinical_bundle(tmp_path,lakehouse):
    gold=lakehouse/'gold/patient_bundles'
    before={str(p.relative_to(gold)):p.read_bytes() for p in gold.rglob('*') if p.is_file()}
    path=export(tmp_path,[prediction()])
    first=publish_export(path,lakehouse);second=publish_export(path,lakehouse)
    assert first['new_predictions']==1 and second['new_predictions']==0
    assert first['delta_version']==second['delta_version']==0
    assert read_predictions(lakehouse,'TCGA-LUAD','TCGA-TEST')==[prediction()]
    assert read_predictions(lakehouse,'TCGA-LUSC','TCGA-TEST')==[]
    assert read_predictions(lakehouse,'TCGA-LUAD','another-patient')==[]
    after={str(p.relative_to(gold)):p.read_bytes() for p in gold.rglob('*') if p.is_file()}
    assert before==after


def test_unknown_patient_rejected_before_writing(tmp_path,lakehouse):
    p=prediction();p['patient_id']='UNKNOWN'
    s=p['input_snapshot'];s['snapshot_id']=identity(p['cohort_id'],p['patient_id'],
        s['archive_sha256'],s['feature_pipeline_sha256'],p['features']);seal(p)
    with pytest.raises(ValueError,match='not published'):publish_export(export(tmp_path,[p]),lakehouse)
    assert not (lakehouse/TABLE).exists()


def test_changed_output_requires_new_version(tmp_path,lakehouse):
    p=prediction();publish_export(export(tmp_path,[p]),lakehouse)
    changed=copy.deepcopy(p);changed['outer_fold']=3;seal(changed)
    with pytest.raises(ValueError,match='same patient/model version'):
        publish_export(export(tmp_path,[changed]),lakehouse)
    changed['model']['version']='synthetic-v2';seal(changed)
    assert publish_export(export(tmp_path,[changed]),lakehouse)['new_predictions']==1
    assert len(read_predictions(lakehouse,'TCGA-LUAD','TCGA-TEST'))==2


def test_duplicate_export_rejected(tmp_path):
    with pytest.raises(ValueError,match='Duplicate'):load_export(export(tmp_path,[prediction(),prediction()]))


def test_mismatched_stored_row_fails_closed(tmp_path,lakehouse):
    publish_export(export(tmp_path,[prediction()]),lakehouse)
    table=DeltaTable(str(lakehouse/TABLE)).to_pyarrow_table()
    row=table.to_pylist()[0];row['model_version']='not-the-payload-version'
    write_deltalake(str(lakehouse/TABLE),pa.Table.from_pylist([row],schema=table.schema),mode='overwrite')
    with pytest.raises(ValueError,match='row/payload'):read_predictions(lakehouse,'TCGA-LUAD','TCGA-TEST')


def test_unavailable_cannot_retain_a_previous_probability():
    p=prediction();p.update(status='unavailable',mode='unavailable',reason='Missing inputs',outer_fold=None,
        evaluation_eligible=False,generation_source=None);seal(p)
    with pytest.raises(ValueError,match='must not contain'):validate_prediction(p)


def test_refit_inference_cannot_claim_validation():
    p=prediction();p.update(mode='refit_unseen_patient',outer_fold=None,
        generation_source=dict(kind='refit_model',artifact_sha256=p['model']['artifact_sha256']));seal(p)
    with pytest.raises(ValueError,match='not an evaluated'):validate_prediction(p)
