"""Verify packaged outputs, real patient joins and dashboard switching offline."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from deltalake import DeltaTable

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'database/src'))
sys.path.insert(0,str(ROOT/'Visuals'))
from lakehouse_poc.lakehouse.predictions import TABLE, load_export, validate_prediction
from vht_lakehouse import list_publications
from legacy.vht_lakehouse_browser import LakehouseBrowser


def verify(output=None):
    db=ROOT/'database/data/lakehouse_pilot'
    exported=load_export(ROOT/'ML/exports/survival_predictions.json')
    stored=DeltaTable(str(db/TABLE)).to_pyarrow_table().to_pylist()
    current={p['prediction_id']:p for p in exported}
    stored_ids=set()
    for row in stored:
        p=validate_prediction(json.loads(row['prediction_json']))
        assert (p['patient_id'],p['cohort_id'],p['model']['version'],p['status']) == (
            row['participant_id'],row['project_id'],row['model_version'],row['status'])
        assert p['prediction_id']==row['prediction_id']
        if p['prediction_id'] in current:
            assert p==current[p['prediction_id']]
        stored_ids.add(p['prediction_id'])
    assert set(current)<=stored_ids
    publications=list_publications(db)
    patients=publications[['project_id','participant_id']].drop_duplicates()
    published_ids=set(map(tuple,patients.to_numpy()))
    assert all((p['cohort_id'],p['patient_id']) in published_ids for p in exported)

    # Independently match all held-out positive-day curves and horizon values.
    source=ROOT/'ML/survival_demo/results'
    curves=np.load(source/'out_of_fold_curves.npz',allow_pickle=False)
    by_id={pid:i for i,pid in enumerate(curves['patient_id'].tolist())}
    horizon=pd.read_csv(source/'out_of_fold_predictions.csv')
    horizon=horizon.loc[horizon.model.eq('Cox_clinical')].set_index('patient_id')
    training=set(pd.read_csv(source/'patient_cohort.csv').patient_id)
    for p in exported:
        if p['mode']=='out_of_fold':
            assert p['patient_id'] in training
            np.testing.assert_array_equal(p['survival_curve']['days'],curves['times'])
            np.testing.assert_array_equal(p['survival_curve']['probabilities'][1:],
                                           curves['Cox_clinical'][by_id[p['patient_id']],1:])
            np.testing.assert_allclose([h['probability'] for h in p['horizons']],
                horizon.loc[p['patient_id'],['survival_12m','survival_24m']].to_numpy(float),atol=1e-10,rtol=1e-10)
        elif p['mode']=='refit_unseen_patient':
            assert p['patient_id'] not in training and not p['evaluation_eligible']
        else:
            assert p['survival_curve'] is None and p['horizons']==[]

    # Exercise the actual Delta readers and widget lifecycle for each mode.
    ui=LakehouseBrowser(db,ROOT/'Visuals')
    checks=[]
    try:
        imaging_pid='TCGA-50-5045'
        modes=[('out_of_fold',imaging_pid)]+[(mode,next(p['patient_id'] for p in exported if p['mode']==mode))
                    for mode in ['refit_unseen_patient','unavailable']]
        lusc=patients.loc[patients.project_id.eq('TCGA-LUSC'),'participant_id'].iloc[0]
        modes.append(('unsupported_cohort',lusc))
        old=None
        for expected,pid in modes:
            ui.patient.value=pid
            bids=publications.loc[publications.participant_id.eq(pid),'bundle_id'].sort_values()
            if ui.publication.value is None:
                ui.publication.value=bids.iloc[0]
            assert ui.last_error is None and ui.dashboard is not None,(pid,ui.last_error)
            assert old is None or old.prediction_panel._closed
            panel=ui.dashboard.prediction_panel
            assert panel.last_error is None,(pid,panel.last_error)
            if expected=='unsupported_cohort':
                assert panel.record is None and panel.figure_widget is None
            else:
                assert panel.record['patient_id']==pid and panel.record['mode']==expected
                assert (panel.figure_widget is not None)==(expected!='unavailable')
            if pid==imaging_pid:
                assert ui.dashboard.imaging_panel.active_study['patient_id']==pid
                assert len(ui.dashboard.imaging_panel.figure_widget.data)>0
                previous=ui.dashboard
                ui.cohort.value='TCGA-LUAD'
                assert ui.dashboard is previous
                ui.cohort.value='all'
                assert ui.dashboard is previous
            checks.append(dict(patient_id=pid,mode=expected,passed=True))
            old=ui.dashboard
        ui.patient.value=None
        assert ui.dashboard is None and not ui.body.children and old.prediction_panel._closed
    finally:
        ui.close()
    imaging=set(publications.loc[publications.has_declared_model,'participant_id'])
    available={p['patient_id'] for p in exported if p['status']=='available'}
    report=dict(verified_at=datetime.now(timezone.utc).isoformat(),
        published_patients=len(patients),clinical_publications=len(publications),
        cohort_counts=patients.project_id.value_counts().to_dict(),
        exported_patients=len(exported),prediction_modes=dict(Counter(p['mode'] for p in exported)),
        model_version=exported[0]['model']['version'],
        patients_with_declared_imaging=len(imaging),patients_with_predictions_and_declared_imaging=len(imaging&available),
        oof_horizons_and_positive_day_curves_match=True,refit_patients_excluded_from_training=True,
        dashboard_checks=checks,validation_scope='Python widgets and actual Delta/asset readers; not a browser interaction test',
        export_sha256=hashlib.sha256((ROOT/'ML/exports/survival_predictions.json').read_bytes()).hexdigest())
    text=json.dumps(report,indent=2)
    if output:
        path=Path(output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text+'\n',encoding='utf-8')
    print(text)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'ML/verification/integration_checks.json')
    verify(parser.parse_args().output)
