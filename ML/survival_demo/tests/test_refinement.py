"""Checks for censoring-aware calibration and additional feature provenance."""
import json
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from sksurv.metrics import brier_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vht_survival as v
import vht_refinement as r

ROOT = Path(__file__).resolve().parents[1]


class RefinementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = v.load_tables(ROOT/'data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz')
        cls.cohort = r.build_extended_cohort(cls.tables)
        cls.fold = pd.read_csv(ROOT/'results/patient_folds.csv').set_index('patient_id')
        cls.ids = cls.fold.loc[cls.cohort.patient_id, 'outer_validation_fold'].to_numpy()

    def test_extended_join_preserves_original_patients_and_outcomes(self):
        old, _, _ = v.build_cohort(self.tables)
        pd.testing.assert_frame_equal(self.cohort[old.columns], old)
        changed = dict(self.tables)
        changed['clinical.tsv'] = pd.concat([changed['clinical.tsv'], changed['clinical.tsv']])
        pd.testing.assert_frame_equal(r.build_extended_cohort(changed), self.cohort)

    def test_unknown_tnm_is_not_absence_of_disease(self):
        for col in ['path_t', 'path_n', 'path_m']:
            unknown = self.cohort[col+'_raw'].str.endswith('X').fillna(False)
            self.assertGreater(int(unknown.sum()), 0)
            self.assertTrue(self.cohort.loc[unknown,col].isna().all())
        metastatic = self.cohort.path_m_raw.isin(['M1', 'M1a', 'M1b'])
        self.assertTrue(self.cohort.loc[metastatic,'path_m'].eq('M1').all())

    def test_per_patient_ipcw_losses_match_reference_brier(self):
        y = v.survival_target(self.cohort)
        for fold in range(1,6):
            train, valid = y[self.ids!=fold], y[self.ids==fold]
            truth, weights = r.ipcw_targets(train, valid)
            p = np.tile([.83, .68], (len(valid), 1))
            expected = brier_score(train, v.evaluation_target(valid), p, v.HORIZONS)[1]
            np.testing.assert_allclose((weights*(p-truth)**2).mean(axis=0), expected, rtol=1e-12)
            for k,horizon in enumerate(v.HORIZONS):
                early_censored = (~valid['event']) & (valid['time']<=horizon)
                self.assertTrue((weights[early_censored,k]==0).all())

    def test_calibration_fit_cannot_use_labels_with_zero_weight(self):
        p = np.array([[.95,.8],[.8,.6],[.6,.4],[.9,.7]])
        z = np.array([[1.,1.],[1.,0.],[0.,0.],[0.,0.]])
        w = np.array([[1.,1.],[1.,1.],[1.,1.],[0.,0.]])
        before = r.fit_hazard_multiplier(p,z,w)
        z[-1]=1.
        after = r.fit_hazard_multiplier(p,z,w)
        self.assertAlmostEqual(before['factor'],after['factor'],places=10)
        self.assertLessEqual(before['weighted_logloss_after'],before['weighted_logloss_before']+1e-8)

    def test_recalibration_preserves_probability_time_and_risk_order(self):
        p = np.array([[1.,.9,.8,0.],[1.,.7,.5,0.]])
        for factor in [.25,.7,1.,2.,4.]:
            q = r.recalibrate(p,factor)
            self.assertTrue(((q>=0)&(q<=1)).all())
            self.assertTrue((np.diff(q,axis=1)<=0).all())
            self.assertTrue((q[0]>=q[1]).all())
        for bad in [0,-1,float('nan')]:
            with self.assertRaises(ValueError): r.recalibrate(p,bad)

    def test_all_calibration_training_and_tuning_exclude_outer_validation(self):
        path = ROOT/'results_followup/calibration_fits.json'
        if not path.exists(): self.skipTest('Run follow-up benchmark first')
        all_ids = set(self.cohort.patient_id)
        for fit in json.loads(path.read_text()):
            outer_val = set(fit['outer_validation_ids'])
            expected_val = set(self.cohort.loc[self.ids==fit['outer_fold'],'patient_id'])
            self.assertEqual(outer_val,expected_val)
            seen = []
            for inner in fit['crossfit']:
                train,cal = set(inner['training_ids']),set(inner['calibration_ids'])
                self.assertTrue(train.isdisjoint(cal))
                self.assertTrue(outer_val.isdisjoint(train|cal))
                self.assertEqual(train|cal,all_ids-outer_val)
                seen.extend(inner['calibration_ids'])
            self.assertEqual(set(seen),all_ids-outer_val)
            self.assertEqual(len(seen),len(set(seen)))

    def test_held_out_predictions_are_complete_and_recalibration_keeps_ranking(self):
        path = ROOT/'results_followup/out_of_fold_predictions.csv'
        if not path.exists(): self.skipTest('Run follow-up benchmark first')
        pred = pd.read_csv(path)
        self.assertEqual(len(pred),len(self.cohort)*len(r.ORDER))
        self.assertTrue(pred.groupby(['model','patient_id']).size().eq(1).all())
        self.assertTrue(pred.survival_12m.ge(pred.survival_24m).all())
        self.assertTrue(pred[['survival_12m','survival_24m']].ge(0).all().all())
        self.assertTrue(pred[['survival_12m','survival_24m']].le(1).all().all())
        scores=pd.read_csv(ROOT/'results_followup/fold_metrics.csv')
        old=scores.loc[scores.model.eq('Cox_clinical')].sort_values('fold')
        new=scores.loc[scores.model.eq(r.CALIBRATED)].sort_values('fold')
        np.testing.assert_allclose(old.uno_c_24m,new.uno_c_24m,rtol=1e-10)

    def test_saved_candidate_models_and_strict_schema(self):
        for name in list(r.VARIANTS)[1:]+[r.CALIBRATED]:
            path = ROOT/'models_followup'/f'{name}.joblib'
            if not path.exists(): self.skipTest('Run follow-up benchmark first')
            features=r.VARIANTS['Cox_clinical' if name==r.CALIBRATED else name]
            record=self.cohort.iloc[0][features].where(self.cohort.iloc[0][features].notna(),None).to_dict()
            ans=r.predict(path,[record])
            self.assertTrue(ans.survival_12m.ge(ans.survival_24m).all())
            dirty=dict(record,event=False,duration_days=999999,future_response='CR')
            pd.testing.assert_frame_equal(ans,r.predict(path,[dirty]))
            bad=dict(record)
            bad[features[2]]='invalid category'
            with self.assertRaises(ValueError): r.predict(path,[bad])


if __name__=='__main__': unittest.main(verbosity=2)
