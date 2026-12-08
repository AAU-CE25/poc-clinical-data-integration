import contextlib
import io
import json
from pathlib import Path
import unittest
import numpy as np
import pydicom
from vht_imaging import load_imaging, imaging_figure, read_surface, ImagingPanel
from legacy.vht_dashboard import PatientDashboard
from legacy.vht_replay import load_cohorts

ROOT=Path(__file__).resolve().parent.parent
class ImagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=load_imaging(ROOT/'imaging_manifest.json')
        cls.r=cls.records['TCGA-LUAD','TCGA-50-6590'][0]

    def test_source_identity(self):
        d=pydicom.dcmread(self.r['source_seg'])
        self.assertEqual(str(d.PatientID), self.r['patient_id'])
        self.assertEqual(str(d.StudyInstanceUID),self.r['study_uid'])
        self.assertEqual(str(d.SeriesInstanceUID),self.r['seg_series_uid'])
        self.assertEqual([s.SegmentLabel for s in d.SegmentSequence],['Lung','FDG-Avid Tumor'])
        self.assertTrue(all(s.SegmentAlgorithmType=='AUTOMATIC' for s in d.SegmentSequence))
        self.assertIsNone(self.r['clinical_day'])

    def test_same_spatial_transform_and_explicit_triangles(self):
        fig=imaging_figure(self.r)
        for trace,key in zip(fig.data,['lung_mesh','tumour_mesh']):
            v,f=read_surface(self.r[key])
            np.testing.assert_allclose(np.column_stack([trace.x,trace.y,trace.z]),v)
            np.testing.assert_array_equal(np.column_stack([trace.i,trace.j,trace.k]),f)
        self.assertEqual(fig.layout.scene.aspectmode, 'manual')
        self.assertGreater(min(fig.data[1].x),0) # Source negative-LPS-X -> patient right.

    def test_imaging_switch_and_cohort_isolation(self):
        panel=ImagingPanel(self.records)
        try:
            panel.select_patient('TCGA-LUAD','TCGA-50-6590')
            self.assertIsNotNone(panel.active_study)
            self.assertIsNotNone(panel.figure_widget)
            panel.select_patient('TCGA-LUSC','TCGA-50-6590')
            self.assertIsNone(panel.active_study)
            self.assertEqual(len(panel.body.children),0)
            self.assertIn('No imaging available',panel.note.value)
            panel.select_patient('TCGA-LUAD','TCGA-05-4396')
            self.assertIsNone(panel.figure_widget)
        finally:panel.close()

    def test_followup_does_not_change_scan_and_patient_switch_clears_it(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ui=PatientDashboard(load_cohorts(ROOT/'cohorts.json'),imaging=self.records)
            try:
                ui.patient_select.value='TCGA-50-6590'
                fig=ui.imaging_panel.figure_widget
                self.assertIsNotNone(fig)
                ui.day.value=1288
                self.assertEqual(ui.last_snapshot['last_recorded_state'],'TF-Tumor Free')
                self.assertIs(ui.imaging_panel.figure_widget,fig)
                self.assertIn('not filtered',ui.imaging_panel.note.value)
                ui.patient_select.value='TCGA-05-4396'
                self.assertIsNone(ui.imaging_panel.active_study)
                self.assertEqual(len(ui.imaging_panel.body.children),0)
            finally:ui.close()

if __name__=='__main__':unittest.main()
