"""UI filter tests: real bundled assets, with explicitly synthetic cohort variants."""
import contextlib
import copy
import io
from pathlib import Path
import unittest
from dataclasses import replace
from legacy.vht_dashboard import PatientDashboard
from legacy.vht_replay import load_cohorts
from vht_imaging import load_imaging

ROOT=Path(__file__).resolve().parent.parent
PID='TCGA-50-6590'
OTHER='TCGA-05-4396'

class ImagingFilterTests(unittest.TestCase):
    def setUp(self):
        self.output=contextlib.redirect_stdout(io.StringIO());self.output.__enter__()
        self.cohorts=load_cohorts(ROOT/'cohorts.json',include_all_patients=True)
        loaded=load_imaging(ROOT/'imaging_manifest.json')
        # Isolate the reference patient so downloading more cases cannot alter test expectations.
        self.records={('TCGA-LUAD',PID):[loaded['TCGA-LUAD',PID][0]]}
        self.ui=None

    def tearDown(self):
        if self.ui:self.ui.close()
        self.output.__exit__(None,None,None)

    def test_filter_preserves_selected_patient_and_replay_day(self):
        self.ui=PatientDashboard(self.cohorts,imaging=self.records)
        self.ui.patient_select.value=PID;self.ui.day.value=1288
        figure=self.ui.imaging_panel.figure_widget
        self.ui.imaging_only.value=True
        self.assertEqual(list(self.ui.patient_select.options),[PID])
        self.assertEqual(self.ui.day.value,1288)
        self.assertIs(self.ui.imaging_panel.figure_widget,figure)
        self.ui.imaging_only.value=False
        self.assertEqual(len(self.ui.patient_select.options),585)
        self.assertEqual(self.ui.patient_select.value,PID)
        self.assertIn('1 of 585',self.ui.imaging_coverage.value)

    def test_filter_changes_non_imaged_selection_and_resets_day(self):
        self.ui=PatientDashboard(self.cohorts,imaging=self.records)
        self.ui.patient_select.value=OTHER;self.ui.day.value=10
        self.ui.imaging_only.value=True
        self.assertEqual(self.ui.patient_select.value,PID)
        self.assertEqual(self.ui.day.value,0)
        self.assertIn('Available scans: 1',self.ui.scan_count.value)

    def test_empty_cohort_clears_previous_patient_and_recovers(self):
        base=self.cohorts['TCGA-LUAD']
        self.cohorts['EMPTY']=replace(base,cohort_id='EMPTY',label='Synthetic empty-imaging cohort')
        self.ui=PatientDashboard(self.cohorts,imaging=self.records)
        self.ui.imaging_only.value=True
        self.ui.cohort_select.value='EMPTY'
        self.assertIsNone(self.ui.patient_select.value)
        self.assertIsNone(self.ui.last_snapshot)
        self.assertIsNone(self.ui.imaging_panel.figure_widget)
        self.assertTrue(self.ui.patient_select.disabled)
        self.assertTrue(self.ui.day.disabled)
        self.assertIn('0 of 585',self.ui.imaging_coverage.value)
        self.assertEqual(self.ui.summary.value,'')
        self.ui.jump(True)  # No-op when empty.
        self.ui.imaging_only.value=False
        self.assertIsNotNone(self.ui.patient_select.value)
        self.assertIsNotNone(self.ui.last_snapshot)
        self.ui.cohort_select.value='TCGA-LUAD'
        self.ui.imaging_only.value=True
        self.assertEqual(self.ui.patient_select.value,PID)

    def test_scan_count_uses_distinct_studies_not_annotation_variants(self):
        original=self.records['TCGA-LUAD',PID][0]
        variant=dict(original,seg_sop_uid='synthetic-variant')
        second=dict(original,study_uid='synthetic-second-study',seg_sop_uid='synthetic-second-seg')
        self.records['TCGA-LUAD',PID]=[original,variant,second]
        # Records outside the clinical table must not inflate coverage.
        self.records['TCGA-LUAD','NOT-A-CLINICAL-PATIENT']=[original]
        self.ui=PatientDashboard(self.cohorts,imaging=self.records)
        self.ui.patient_select.value=PID
        self.assertIn('Available scans: 2',self.ui.scan_count.value)
        self.assertIn('3 annotation sets',self.ui.scan_count.value)
        self.assertIn('1 of 585',self.ui.imaging_coverage.value)
        self.assertIn('2 scans',self.ui.imaging_coverage.value)

    def test_split_filter_remains_respected(self):
        base=self.cohorts['TCGA-LUAD']
        self.cohorts['TCGA-LUAD']=replace(base,selectable_patients=[OTHER])
        self.ui=PatientDashboard(self.cohorts,imaging=self.records)
        self.ui.imaging_only.value=True
        self.assertIsNone(self.ui.patient_select.value)
        self.assertIn('1 of 585',self.ui.imaging_coverage.value)
        self.assertIn('Showing 0 of 1',self.ui.imaging_coverage.value)

if __name__=='__main__':unittest.main()
