"""Replay boundaries, known examples, and widget isolation checks."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import pandas as pd
from legacy.vht_replay import load_cohorts, patient_snapshot, visible_observations
from legacy.vht_dashboard import PatientDashboard

ROOT = Path(__file__).resolve().parent.parent

class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohorts = load_cohorts(ROOT / 'cohorts.json')
        cls.c = cls.cohorts['TCGA-LUAD']

    def test_saved_selection(self):
        self.assertEqual(len(self.c.selectable_patients), 100)
        self.assertNotIn('TCGA-50-5931', self.c.selectable_patients)

    def test_known_transition_and_missing_response(self):
        states = [patient_snapshot(self.c, 'TCGA-86-8278', d)['last_recorded_state']
                  for d in [0,22,23,29,475,476]]
        self.assertEqual(states, ['Unknown','Unknown','TF-Tumor Free','TF-Tumor Free','TF-Tumor Free','WT-With Tumor'])
        s = patient_snapshot(self.c, 'TCGA-86-8278', 475)
        self.assertEqual(s['days_since_state_observation'],452)
        self.assertEqual(s['model_status'],'Model not connected')
        self.assertNotIn('state_hazard_multiplier_vs_TF',s)

    def test_unknown_and_stable_examples(self):
        self.assertEqual(patient_snapshot(self.c,'TCGA-05-4396',303)['last_recorded_state'],'Unknown')
        for d in [43,362,411]:
            s = patient_snapshot(self.c,'TCGA-69-7980',d)
            self.assertEqual(s['last_recorded_state'],'TF-Tumor Free')
            self.assertEqual(s['last_state_observation_day'],d)

    def test_conflict_is_not_voted_away(self):
        self.assertEqual(patient_snapshot(self.c,'TCGA-50-5931',434)['last_recorded_state'],'Conflicting observations')

    def test_filter_boundaries(self):
        for d in [-1,float('nan'),float('inf')]:
            with self.assertRaises(ValueError): patient_snapshot(self.c,'TCGA-86-8278',d)
        with self.assertRaises(KeyError): patient_snapshot(self.c,'absent',0)
        for pid in self.c.selectable_patients:
            for d in [0,30,365,730]:
                r = visible_observations(self.c,pid,d)
                self.assertTrue(r['day'].between(0,d).all())
                self.assertTrue(r['patient_id'].eq(pid).all())

    def test_navigation_and_patient_reset(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ui=PatientDashboard(self.cohorts)
            try:
                ui.patient_select.value='TCGA-86-8278'
                ui.day.value=475
                ui.next.click()
                self.assertEqual(ui.day.value,476)
                self.assertEqual(ui.last_snapshot['last_recorded_state'],'WT-With Tumor')
                ui.previous.click()
                self.assertEqual(ui.day.value,29)
                ui.patient_select.value='TCGA-05-4396'
                self.assertEqual(ui.day.value,0)
                ui.day.value=303
                self.assertEqual(ui.last_snapshot['last_recorded_state'],'Unknown')
                self.assertIn('Model not connected',ui.model.value)
            finally: ui.close()

    def test_synthetic_cohort_isolation_and_schema_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            pd.DataFrame({'patient_id':['shared']}).to_csv(p/'patients.csv',index=False)
            rows_a=[('shared','a1',2,'TF-Tumor Free'),('shared','a2',2,'WT-With Tumor'),('shared','a3',4,'TF-Tumor Free')]
            rows_b=[('shared','b1',2,'WT-With Tumor')]
            specs=[]
            for name,rows in [('fixture-A',rows_a),('fixture-B',rows_b)]:
                pd.DataFrame(rows,columns=['patient_id','follow_up_id','day','disease_response']).to_csv(p/f'{name}.csv',index=False)
                specs.append(dict(cohort_id=name,label=name,time_reference='fixture index',patients='patients.csv',observations=f'{name}.csv'))
            (p/'cohorts.json').write_text(json.dumps({'cohorts':specs}))
            cohorts=load_cohorts(p/'cohorts.json')
            self.assertEqual(patient_snapshot(cohorts['fixture-A'],'shared',2)['last_recorded_state'],'Conflicting observations')
            self.assertEqual(patient_snapshot(cohorts['fixture-A'],'shared',4)['last_recorded_state'],'TF-Tumor Free')
            self.assertEqual(patient_snapshot(cohorts['fixture-B'],'shared',4)['last_recorded_state'],'WT-With Tumor')
            with contextlib.redirect_stdout(io.StringIO()):
                ui=PatientDashboard(cohorts)
                try:
                    ui.day.value=4
                    ui.cohort_select.value='fixture-B'
                    self.assertEqual(ui.day.value,0)
                    ui.day.value=2
                    self.assertEqual(ui.last_snapshot['cohort_id'],'fixture-B')
                    self.assertEqual(ui.last_snapshot['last_recorded_state'],'WT-With Tumor')
                finally: ui.close()
            pd.DataFrame({'patient_id':['shared'],'cohort_id':['wrong']}).to_csv(p/'patients.csv',index=False)
            with self.assertRaisesRegex(ValueError,'disagree'): load_cohorts(p/'cohorts.json')
            pd.DataFrame({'incorrect_column':['shared']}).to_csv(p/'patients.csv',index=False)
            with self.assertRaisesRegex(ValueError,'missing columns'): load_cohorts(p/'cohorts.json')

if __name__=='__main__': unittest.main()
