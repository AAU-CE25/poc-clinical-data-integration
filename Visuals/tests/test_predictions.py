"""Real packaged outputs, with isolated widget and selection failure checks."""
import copy
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lakehouse_poc.lakehouse.predictions import load_export
from legacy.vht_predictions import PredictionPanel


@lru_cache
def outputs():
    return load_export(Path(__file__).resolve().parents[2]/'ML/exports/survival_predictions.json')


def snap(row):
    return SimpleNamespace(root=Path('.'),bundle_id='selected-xml-publication',
        participant=dict(participant_id=row['patient_id'],project_id=row['cohort_id']))


def test_real_output_has_curve_horizons_and_explicit_input_source():
    p=next(p for p in outputs() if p['mode']=='out_of_fold')
    with patch('legacy.vht_predictions.read_predictions',return_value=[p]):
        ui=PredictionPanel(snap(p))
        try:
            assert ui.last_error is None
            assert ui.record['patient_id']==p['patient_id']
            assert list(ui.figure_widget.data[0].y)==p['survival_curve']['probabilities']
            text=''.join(getattr(w,'value','') for w in ui._content)
            assert 'not recalculated' in text and 'not model inputs' in text
            assert 'Held-out prediction' in ui.status.value
        finally:ui.close()


def test_multiple_versions_are_explicit_and_clearing_removes_curve():
    p=next(p for p in outputs() if p['mode']=='out_of_fold')
    q=copy.deepcopy(p);q['model']['version']+='-second'
    with patch('legacy.vht_predictions.read_predictions',return_value=[p,q]):
        ui=PredictionPanel(snap(p))
        try:
            assert ui.record is None and not ui.body.children
            ui.version.value=p['model']['version']
            assert ui.figure_widget is not None
            ui.version.value=None
            assert ui.record is None and ui.figure_widget is None and not ui.body.children
        finally:ui.close()


def test_unavailable_has_no_probability_widgets():
    p=next(p for p in outputs() if p['status']=='unavailable')
    with patch('legacy.vht_predictions.read_predictions',return_value=[p]):
        ui=PredictionPanel(snap(p))
        try:
            assert ui.figure_widget is None and not ui.body.children
            assert 'Insufficient model inputs' in ui.status.value
        finally:ui.close()


def test_lusc_is_not_given_a_luad_prediction():
    p=copy.deepcopy(outputs()[0]);p['cohort_id']='TCGA-LUSC'
    with patch('legacy.vht_predictions.read_predictions') as read:
        ui=PredictionPanel(snap(p))
        try:
            read.assert_not_called()
            assert ui.record is None and not ui.body.children
            assert 'not been validated for TCGA-LUSC' in ui.status.value
        finally:ui.close()


def test_corruption_and_missing_outputs_do_not_crash_the_patient_view():
    p=outputs()[0]
    for kwargs,expected in [({'return_value':[]},'No published survival'),
                            ({'side_effect':ValueError('checksum mismatch')},'Prediction unavailable')]:
        with patch('legacy.vht_predictions.read_predictions',**kwargs):
            ui=PredictionPanel(snap(p))
            try:
                assert ui.record is None and not ui.body.children
                assert expected in ui.status.value
            finally:ui.close()


def test_refit_inference_label_does_not_claim_oof_evaluation():
    p=next(p for p in outputs() if p['mode']=='refit_unseen_patient')
    with patch('legacy.vht_predictions.read_predictions',return_value=[p]):
        ui=PredictionPanel(snap(p))
        try:
            assert ui.last_error is None and ui.figure_widget is not None
            assert 'not an evaluated result' in ui.status.value
            assert not ui.record['evaluation_eligible']
        finally:ui.close()


def test_synthetic_clinic_snapshot_does_not_load_cached_patient_predictions():
    p=outputs()[0]
    s=snap(p)
    s.bundle={'execution':{'clinic_profile':{
        'format':'clinical-demographics-diagnosis-1','is_synthetic':True,'clinic_id':'B',
        'local_patient_id':'B-001','local_diagnosis_id':'B-001-diagnosis','revision':1,
        'previous_export_sha256':None,'mapping_version':'clinic-mapping-1',
        **{key:'0'*64 for key in ('export_sha256','manifest_sha256','mapping_sha256',
            'identity_mapping_id','validation_id','seed_sha256','generator_sha256','adapter_sha256')},
    }}}
    with patch('legacy.vht_predictions.read_predictions') as read:
        ui=PredictionPanel(s)
        try:
            read.assert_not_called()
            assert ui.record is None and ui.figure_widget is None and not ui.body.children
            assert 'Simulated clinical export' in ui.status.value
            assert 'not a model-input publication' in ui.status.value
        finally:ui.close()
