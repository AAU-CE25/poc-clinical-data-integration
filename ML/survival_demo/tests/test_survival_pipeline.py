"""Checks for the patient/endpoint boundary and prediction contract."""
import sys
import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vht_survival as v

ROOT = Path(__file__).resolve().parents[1]


class SurvivalPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = v.load_tables(ROOT / 'data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz')
        cls.cohort, cls.screening, cls.audit = v.build_cohort(cls.tables)
        cls.train, cls.valid = train_test_split(cls.cohort, test_size=.2,
            random_state=42, stratify=cls.cohort.event)
        cls.model = v.make_pipeline('Cox_clinical').fit(
            cls.train[v.FEATURES], v.survival_target(cls.train))

    def test_source_snapshot_and_patient_unit(self):
        self.assertEqual((len(self.cohort), int(self.cohort.event.sum())), (509,183))
        self.assertTrue(self.cohort.patient_id.is_unique)
        self.assertTrue(set(self.train.patient_id).isdisjoint(self.valid.patient_id))

    def test_repeated_export_rows_do_not_inflate_patient_count(self):
        changed = dict(self.tables)
        changed['clinical.tsv'] = pd.concat([changed['clinical.tsv'], changed['clinical.tsv']])
        c, _, _ = v.build_cohort(changed)
        pd.testing.assert_frame_equal(c, self.cohort)

    def test_unknown_death_dates_are_not_relabelled_as_censored(self):
        rows = self.screening.loc[self.screening.vital_status.eq('Dead') & self.screening.death_day.isna()]
        self.assertEqual(len(rows), 4)
        self.assertTrue((~rows.eligible).all())
        self.assertTrue(rows.duration_days.isna().all())

    def test_horizon_administrative_censoring_preserves_boundary(self):
        y = v.Surv.from_arrays([True, True, True, False], [730., 731., 900., 100.])
        z = v.evaluation_target(y)
        np.testing.assert_array_equal(z['event'], [True,True,False,False])
        np.testing.assert_allclose(z['time'], [730,731,731,100])

    def test_preprocessing_is_fitted_only_to_training_patients(self):
        imp = self.model.named_steps['preprocess'].named_transformers_['numeric'].named_steps['impute']
        np.testing.assert_allclose(imp.statistics_, self.train[['age','pack_years']].median().to_numpy())
        before = imp.statistics_.copy()
        unusual = self.valid[v.FEATURES].copy(); unusual['age'] = 99.
        self.model.predict(unusual)
        np.testing.assert_array_equal(imp.statistics_, before)

    def test_final_outcomes_are_not_features(self):
        x = self.valid[v.FEATURES].copy()
        original = v.survival_probabilities(self.model, x, v.HORIZONS)
        x['event'] = True; x['duration_days'] = 1.; x['future_tumor_state'] = 'WT'
        np.testing.assert_allclose(original, v.survival_probabilities(self.model, x, v.HORIZONS))

    def test_roundtrip_and_probability_contract(self):
        x = self.valid[v.FEATURES]
        p = v.survival_probabilities(self.model, x, v.CURVE_TIMES)
        self.assertTrue(np.isfinite(p).all())
        self.assertTrue(((p >= 0) & (p <= 1)).all())
        self.assertTrue((np.diff(p, axis=1) <= 1e-10).all())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'model.joblib'; joblib.dump(self.model, path)
            np.testing.assert_allclose(p, v.survival_probabilities(joblib.load(path), x, v.CURVE_TIMES))

    def test_new_input_schema(self):
        row = {'age':65,'sex':'female','stage':'II','smoking_status':'former_recent','pack_years':None}
        self.assertTrue(pd.isna(v.validate_new_patients([row]).iloc[0].pack_years))
        with self.assertRaises(ValueError):
            v.validate_new_patients([dict(row, stage='Stage 9')])
        with self.assertRaises(ValueError):
            v.validate_new_patients([dict(row, pack_years=-1)])
        with self.assertRaises(ValueError):
            v.validate_new_patients([dict(row, age=float('inf'))])
        with self.assertRaises(ValueError):
            v.validate_new_patients([{'age':65}])

    def test_benchmark_predictions_are_once_per_patient_and_complete(self):
        path=ROOT/'results/out_of_fold_predictions.csv'
        if not path.exists(): self.skipTest('Run benchmark first')
        pred=pd.read_csv(path)
        self.assertTrue(pred.groupby(['patient_id','model']).size().eq(1).all())
        self.assertEqual(len(pred), len(self.cohort)*4)
        for name in v.MODEL_NAMES:
            self.assertEqual(set(pred.loc[pred.model.eq(name),'patient_id']), set(self.cohort.patient_id))
        self.assertTrue(pred[['survival_12m','survival_24m']].notna().all().all())
        self.assertTrue(pred.survival_12m.ge(pred.survival_24m).all())


if __name__ == '__main__': unittest.main(verbosity=2)
