"""Synthetic cases exercise geometry independently of the real clinical dataset."""
import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pydicom
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.sequence import Sequence
from pydicom.pixels import pack_bits
from pydicom.uid import ExplicitVRLittleEndian
import trimesh

from prepare_imaging import decode_seg, run, SEG_UID
from vht_imaging import load_imaging, imaging_figure, study_description, ImagingPanel
from legacy.vht_replay import load_cohorts

ROOT = Path(__file__).resolve().parent.parent


def dataset(patient='TEST-1', study='1.2.3.4', sop='1.2.3.4.5', missing_tumour=False, empty_tumour=False):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = SEG_UID
    meta.MediaStorageSOPInstanceUID = sop
    ds = FileDataset(None, {}, file_meta=meta, preamble=b'\0'*128)
    ds.SOPClassUID = SEG_UID
    ds.SOPInstanceUID = sop
    ds.PatientID = patient
    ds.StudyInstanceUID = study
    ds.SeriesInstanceUID = sop+'.1'
    ds.FrameOfReferenceUID = '1.2.3.999'
    ds.StudyDate = '20000101'
    ds.SegmentationType = 'BINARY'
    ds.Modality = 'SEG'
    ds.Rows, ds.Columns = 4, 5
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = 'MONOCHROME2'
    ds.BitsAllocated = ds.BitsStored = 1
    ds.HighBit = 0
    ds.PixelRepresentation = 0
    shared = Dataset()
    orientation = Dataset()
    # Oblique to the usual axial stack; normal is +X. Row/column spacing differ.
    orientation.ImageOrientationPatient = [0,1,0,0,0,1]
    shared.PlaneOrientationSequence = Sequence([orientation])
    spacing = Dataset()
    spacing.PixelSpacing = [2,3]
    spacing.SpacingBetweenSlices = 4
    spacing.SliceThickness = 4
    shared.PixelMeasuresSequence = Sequence([spacing])
    ds.SharedFunctionalGroupsSequence = Sequence([shared])
    ds.SegmentSequence = Sequence()
    ds.PerFrameFunctionalGroupsSequence = Sequence()
    arrays = []
    specs = [(7,'Left Lung','lung')] + ([] if missing_tumour else [(19,'FDG-Avid Tumor','tumour')])
    for num, label, role in specs:
        seg = Dataset()
        seg.SegmentNumber = num
        seg.SegmentLabel = label
        seg.SegmentAlgorithmType = 'AUTOMATIC'
        seg.SegmentAlgorithmName = 'Synthetic test fixture'
        ds.SegmentSequence.append(seg)
        for z in [2,0,1]:  # Deliberately scrambled frame order.
            frame = Dataset()
            pos = Dataset(); pos.ImagePositionPatient = [10+z*4,20,30]
            ref = Dataset(); ref.ReferencedSegmentNumber = num
            frame.PlanePositionSequence = Sequence([pos])
            frame.SegmentIdentificationSequence = Sequence([ref])
            ds.PerFrameFunctionalGroupsSequence.append(frame)
            a = np.zeros((4,5), np.uint8)
            if role == 'lung': a[1:3,1:4] = 1
            elif not empty_tumour and z == 1: a[1,2] = 1
            arrays.append(a)
    ds.NumberOfFrames = len(arrays)
    ds.PixelData = pack_bits(np.stack(arrays))
    return ds


def write_case(root, ds, name='case.dcm'):
    incoming = root/'incoming'; incoming.mkdir(exist_ok=True)
    ds.save_as(incoming/name, enforce_file_format=True)
    (root/'patients.csv').write_text('patient_id\nTEST-1\nTEST-2\n')
    (root/'cohorts.json').write_text(json.dumps({'cohorts':[{'cohort_id':'TCGA-LUAD','patients':'patients.csv'}]}))
    return incoming, root/'cohorts.json', root/'imaging_manifest.json'


class PreparationTests(unittest.TestCase):
    def test_oblique_anisotropic_geometry_and_scrambled_frames(self):
        meshes, audit = decode_seg(dataset())
        # Lung occupies slice centers 10,14,18; Y(column) 23,26,29; Z(row) 32,34.
        np.testing.assert_allclose(meshes['lung'].bounds, [[8,21.5,31],[20,30.5,35]])
        # Tumour's single voxel center is (14,26,32).
        np.testing.assert_allclose(meshes['tumour'].bounds, [[12,24.5,31],[16,27.5,33]])
        self.assertEqual(audit['grid_shape'],[3,4,5])
        self.assertTrue(all(m.is_watertight and m.volume > 0 for m in meshes.values()))
        self.assertEqual([s['number'] for s in audit['segments']],[7,19])

    def test_missing_and_empty_annotations(self):
        for kwargs, state in [({'missing_tumour':True},'not_available'),({'empty_tumour':True},'empty_annotation')]:
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                args=write_case(Path(tmp), dataset(**kwargs))
                result=run(*args)
                self.assertEqual(result['prepared'],1)
                record=load_imaging(args[2])['TCGA-LUAD','TEST-1'][0]
                self.assertEqual(record['annotation_status']['tumour'],state)
                fig=imaging_figure(record)
                self.assertEqual(len(fig.data),1)
                self.assertIn('does not establish clinical absence',study_description(record))

    def test_tumour_only_and_unknown_label(self):
        ds=dataset()
        ds.SegmentSequence[0].SegmentLabel='Unknown organ'
        with tempfile.TemporaryDirectory() as tmp:
            args=write_case(Path(tmp),ds)
            result=run(*args)
            self.assertEqual(result['prepared'],1)
            record=load_imaging(args[2])['TCGA-LUAD','TEST-1'][0]
            self.assertEqual(len(imaging_figure(record).layout.sliders),0)
            self.assertIn('Unknown organ',result['files'][0]['ignored_labels'])

    def test_invalid_geometry_fractional_and_voxel_limit(self):
        examples=[]
        ds=dataset(); ds.SegmentationType='FRACTIONAL'; examples.append(ds)
        ds=dataset(); ds.PerFrameFunctionalGroupsSequence[0].PlanePositionSequence[0].ImagePositionPatient[1]=24; examples.append(ds)
        ds=dataset(); ds.SharedFunctionalGroupsSequence[0].PlaneOrientationSequence[0].ImageOrientationPatient=[1,0,0,1,0,0]; examples.append(ds)
        ds=dataset(); ds.PerFrameFunctionalGroupsSequence[0].PlanePositionSequence[0].ImagePositionPatient[0]=19; examples.append(ds)
        ds=dataset(); ds.PerFrameFunctionalGroupsSequence[0].PlanePositionSequence[0].ImagePositionPatient=[14,20,30]; examples.append(ds)
        for i,ds in enumerate(examples):
            with self.subTest(i=i), self.assertRaises(ValueError):decode_seg(ds)
        with self.assertRaises(ValueError):decode_seg(dataset(),max_voxels=10)

    def test_omitted_empty_plane_is_not_compressed(self):
        ds=dataset(missing_tumour=True)
        arr=ds.pixel_array[[0,1]]  # Keep positions 18 and 10; omitted plane at 14 is empty.
        ds.PerFrameFunctionalGroupsSequence=Sequence(list(ds.PerFrameFunctionalGroupsSequence)[:2])
        ds.NumberOfFrames=2; ds.PixelData=pack_bits(arr)
        meshes,audit=decode_seg(ds)
        self.assertEqual(audit['grid_shape'][0],3)
        self.assertEqual(len(meshes['lung'].split()),2)

    def test_patient_identity_rejection_and_batch_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=write_case(Path(tmp),dataset(patient='NOT-IN-COHORT'),'bad.dcm')
            dataset().save_as(args[0]/'good.dcm',enforce_file_format=True)
            result=run(*args)
            self.assertEqual(result['errors'],1);self.assertEqual(result['prepared'],1)
            records=load_imaging(args[2])
            self.assertEqual(list(records),[('TCGA-LUAD','TEST-1')])

    def test_rerun_cache_repair_and_multiple_studies(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=write_case(Path(tmp),dataset())
            dataset(study='1.2.3.6',sop='1.2.3.6.1').save_as(args[0]/'second.dcm',enforce_file_format=True)
            self.assertEqual(run(*args)['prepared'],2)
            self.assertEqual(run(*args)['reused'],2)
            records=load_imaging(args[2]);studies=records['TCGA-LUAD','TEST-1']
            self.assertEqual(len(studies),2)
            Path(studies[0]['lung_mesh']).write_bytes(b'broken')
            self.assertEqual(run(*args)['prepared'],1)
            panel=ImagingPanel(load_imaging(args[2]))
            try:
                panel.select_patient('TCGA-LUAD','TEST-1')
                panel.selector.value=1
                self.assertEqual(panel.active_study['study_uid'],'1.2.3.6')
                panel.select_patient('TCGA-LUAD','TEST-2')
                self.assertIsNone(panel.figure_widget)
            finally:panel.close()

    def test_variants_same_study_and_conflicting_sop(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=write_case(Path(tmp),dataset())
            dataset(sop='1.2.3.4.9').save_as(args[0]/'variant.dcm',enforce_file_format=True)
            self.assertEqual(run(*args)['prepared'],2)
            self.assertEqual(len(load_imaging(args[2])['TCGA-LUAD','TEST-1']),2)
            before=args[2].read_bytes()
            changed=dataset(empty_tumour=True)
            changed.save_as(args[0]/'case.dcm',enforce_file_format=True)
            self.assertEqual(run(*args)['errors'],1)
            self.assertEqual(before,args[2].read_bytes())

    def test_real_seg_reference_bounds(self):
        root=ROOT/'data/imaging/TCGA-50-6590'
        meshes,audit=decode_seg(pydicom.dcmread(root/'source_seg.dcm'))
        self.assertEqual([s['positive_voxels'] for s in audit['segments']],[38394,96])
        for role,mesh in meshes.items():
            reference=trimesh.load_mesh(root/f'{role}.stl')
            np.testing.assert_allclose(mesh.bounds,reference.bounds,atol=.02,rtol=0)
            self.assertTrue(mesh.is_watertight)

    def test_all_patients_visible_without_changing_split(self):
        limited=load_cohorts(ROOT/'cohorts.json')['TCGA-LUAD']
        all_patients=load_cohorts(ROOT/'cohorts.json',include_all_patients=True)['TCGA-LUAD']
        self.assertEqual(len(all_patients.selectable_patients),len(all_patients.patients))
        self.assertGreater(len(all_patients.selectable_patients),len(limited.selectable_patients))


if __name__=='__main__': unittest.main()
