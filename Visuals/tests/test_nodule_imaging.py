"""Nodule semantics, geometry, provenance and backward-compatible imaging."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from tests.test_prepare_imaging import dataset, write_case
from prepare_imaging import decode_seg, run
from vht_imaging import load_imaging, imaging_figure, study_description, ImagingPanel


class NoduleTests(unittest.TestCase):
    def nodule(self):
        ds = dataset()
        ds.SegmentSequence[1].SegmentLabel = 'Nodule'
        ds.SeriesDescription = 'AIMI lung and nodule radiologist 1 corrected segmentation'
        for segment in ds.SegmentSequence:
            segment.SegmentAlgorithmType = 'SEMIAUTOMATIC'
        return ds

    def test_nodule_is_separate_role_with_same_geometry(self):
        meshes, audit = decode_seg(self.nodule())
        self.assertEqual(set(meshes), {'lung', 'nodule'})
        self.assertEqual(audit['annotation_status']['tumour'], 'not_available')
        np.testing.assert_allclose(meshes['nodule'].bounds, [[12,24.5,31],[16,27.5,33]])
        self.assertEqual(audit['ignored_labels'], [])

    def test_empty_nodule_is_not_clinical_absence(self):
        ds = dataset(empty_tumour=True)
        ds.SegmentSequence[1].SegmentLabel = 'Nodule'
        meshes, audit = decode_seg(ds)
        self.assertEqual(set(meshes), {'lung'})
        self.assertEqual(audit['annotation_status']['nodule'], 'empty_annotation')

    def test_versions_controls_and_cache_repair(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            corrected = self.nodule()
            incoming, config, manifest = write_case(root, corrected)
            ai = dataset(sop='1.2.3.4.6')
            ai.SegmentSequence[1].SegmentLabel = 'Nodule'
            ai.SeriesDescription = 'AIMI lung and nodule AI segmentation'
            ai.save_as(incoming/'ai.dcm', enforce_file_format=True)
            self.assertEqual(run(incoming, config, manifest)['prepared'], 2)
            records = load_imaging(manifest)
            versions = records['TCGA-LUAD','TEST-1']
            self.assertEqual(len({r['study_uid'] for r in versions}), 1)
            self.assertEqual(len(versions), 2)
            record = next(r for r in versions if 'radiologist 1' in r['series_description'])
            description = study_description(record)
            self.assertIn('radiologist 1 corrected', description)
            self.assertIn('does not establish', description)
            self.assertNotIn('Tumour annotation is unavailable', description)
            self.assertIn('not filtered by the clinical day', description)
            figure = imaging_figure(record)
            self.assertTrue(any('Nodule' in t.name for t in figure.data))
            buttons = {b.label:b for b in figure.layout.updatemenus[0].buttons}
            self.assertEqual(list(buttons['Nodules only'].args[0]['visible']), [False,True])
            self.assertNotIn('Tumour only', buttons)
            panel = ImagingPanel(records)
            try:
                panel.select_patient('TCGA-LUAD','TEST-1')
                self.assertTrue(any('radiologist 1' in label for label, _ in panel.selector.options))
                panel.select_patient('TCGA-LUAD','MISSING')
                self.assertIsNone(panel.active_study)
            finally:
                panel.close()
            self.assertEqual(run(incoming, config, manifest)['reused'], 2)
            Path(record['nodule_mesh']).write_bytes(b'corrupted')
            repaired = run(incoming, config, manifest)
            self.assertEqual((repaired['prepared'], repaired['reused']), (1,1))
            load_imaging(manifest)

    def test_nodule_only_record_and_lung_only_source_description(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ds = self.nodule()
            ds.SegmentSequence[0].SegmentLabel = 'Unrecognised background'
            incoming, config, manifest = write_case(root, ds)
            self.assertEqual(run(incoming, config, manifest)['prepared'], 1)
            r = load_imaging(manifest)['TCGA-LUAD','TEST-1'][0]
            self.assertEqual(len(imaging_figure(r).data), 1)
            self.assertIn('Nodule', imaging_figure(r).data[0].name)
            self.assertEqual(len(imaging_figure(r).layout.sliders), 0)
            # A source can name the nodule task while declaring only a lung segment.
            r.pop('nodule_mesh')
            r['preparation']['segments'] = []
            text = study_description(r)
            self.assertIn('Nodule annotation is unavailable', text)
            self.assertNotIn('Tumour annotation is unavailable', text)


if __name__ == '__main__':
    unittest.main()
