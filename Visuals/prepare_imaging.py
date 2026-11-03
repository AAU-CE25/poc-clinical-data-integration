"""Batch conversion of supported DICOM BINARY SEG objects to patient-linked meshes.

Geometry: DICOM PS3.3 C.7.6.2.1.1. Surfaces: skimage marching_cubes, level 0.5.
No registration, segmentation inference, smoothing, or clinical time alignment.
"""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import re
import shutil
import tempfile

import numpy as np
import pydicom
from pydicom.errors import InvalidDicomError
from skimage.measure import marching_cubes
import trimesh

SEG_UID = '1.2.840.10008.5.1.4.1.1.66.4'
VERSION = '1.1'
DEFAULT_LABELS = {
    'lung': 'lung', 'lungs': 'lung', 'left lung': 'lung', 'right lung': 'lung',
    'lung left': 'lung', 'lung right': 'lung',
    'fdg avid tumor': 'tumour', 'fdg avid tumour': 'tumour',
    'tumor': 'tumour', 'tumour': 'tumour',
    'nodule': 'nodule', 'nodules': 'nodule',
}


def normalise(label):
    return re.sub(r'[^a-z0-9]+', ' ', str(label).lower()).strip()


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     suffix='.tmp', delete=False) as f:
        tmp = Path(f.name)
        json.dump(payload, f, indent=2, allow_nan=False)
        f.write('\n')
    tmp.replace(path)


def patient_index(config):
    """Map exact patient IDs to configured cohorts; do not guess cohort from TCGA ID."""
    config = Path(config).resolve()
    index = {}
    for spec in json.loads(config.read_text(encoding='utf-8'))['cohorts']:
        with (config.parent / spec['patients']).open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if 'patient_id' not in (reader.fieldnames or []):
                raise ValueError('Patient table must have a patient_id column.')
            for row in reader:
                pid = row['patient_id'].strip()
                if not pid:
                    raise ValueError('Empty patient ID in clinical table.')
                if row.get('cohort_id') and row['cohort_id'] != spec['cohort_id']:
                    raise ValueError('Patient table cohort does not match configuration.')
                index.setdefault(pid, set()).add(spec['cohort_id'])
    return index


def functional_group(ds, frame, name):
    for group in (frame, ds.SharedFunctionalGroupsSequence[0]):
        seq = getattr(group, name, None)
        if seq:
            return seq[0]
    raise ValueError(f'Missing {name}; cannot establish patient-space geometry.')


def role_for(segment, aliases):
    # Exact audited labels first; only the specific Lung code is recognised as fallback.
    label = normalise(segment.SegmentLabel)
    if label in aliases:
        return aliases[label]
    for code in getattr(segment, 'SegmentedPropertyTypeCodeSequence', []):
        if (str(code.CodingSchemeDesignator), str(code.CodeValue)) in {
                ('SCT', '39607008'), ('SRT', 'T-28000')}:
            return 'lung'
    return None


def decode_seg(ds, aliases=None, max_voxels=100_000_000):
    """Reconstruct one regular parallel stack, including omitted empty planes.

    Returns role meshes in LPS mm and metadata. Reject uncertain geometry instead
    of sorting on InstanceNumber, assuming identity orientation, or guessing a grid.
    """
    aliases = DEFAULT_LABELS if aliases is None else aliases
    if str(getattr(ds, 'SOPClassUID', '')) != SEG_UID:
        raise ValueError('Not a DICOM Segmentation Storage object.')
    if getattr(ds, 'SegmentationType', '') != 'BINARY':
        raise ValueError('Only BINARY SEG supported; fractional/labelmap data need another importer.')
    if getattr(ds, 'AnatomicalOrientationType', 'BIPED') != 'BIPED':
        raise ValueError('Only BIPED patient coordinates supported.')
    for field in ('PatientID', 'StudyInstanceUID', 'SeriesInstanceUID', 'SOPInstanceUID',
                  'FrameOfReferenceUID'):
        if not str(getattr(ds, field, '')).strip():
            raise ValueError(f'Missing required identity field: {field}')
    if not getattr(ds, 'SharedFunctionalGroupsSequence', None):
        raise ValueError('Missing shared functional groups.')
    frames = list(ds.PerFrameFunctionalGroupsSequence)
    n, rows, cols = int(ds.NumberOfFrames), int(ds.Rows), int(ds.Columns)
    if len(frames) != n or n < 1 or rows < 1 or cols < 1 or n*rows*cols > max_voxels:
        raise ValueError('Invalid frame dimensions or decoded voxel limit exceeded.')
    segments = {}
    for seg in ds.SegmentSequence:
        number = int(seg.SegmentNumber)
        if number in segments:
            raise ValueError('Duplicate segment number.')
        segments[number] = dict(number=number, label=str(seg.SegmentLabel),
            role=role_for(seg, aliases), algorithm_type=str(seg.SegmentAlgorithmType),
            algorithm=str(getattr(seg, 'SegmentAlgorithmName', 'Not recorded')))
    positions, orientations, spacings, declared_steps, numbers = [], [], [], [], []
    for frame in frames:
        positions.append(np.asarray(functional_group(ds, frame, 'PlanePositionSequence').ImagePositionPatient, float))
        orientations.append(np.asarray(functional_group(ds, frame, 'PlaneOrientationSequence').ImageOrientationPatient, float))
        measures = functional_group(ds, frame, 'PixelMeasuresSequence')
        spacings.append(np.asarray(measures.PixelSpacing, float))
        declared_steps.append(float(measures.SpacingBetweenSlices) if hasattr(measures, 'SpacingBetweenSlices') else None)
        number = int(functional_group(ds, frame, 'SegmentIdentificationSequence').ReferencedSegmentNumber)
        if number not in segments:
            raise ValueError('Frame references undeclared segment.')
        numbers.append(number)
    positions, orientations, spacings = map(np.asarray, (positions, orientations, spacings))
    if (positions.shape != (n, 3) or orientations.shape != (n, 6) or spacings.shape != (n, 2)
            or not all(np.isfinite(x).all() for x in (positions, orientations, spacings))):
        raise ValueError('Invalid or non-finite geometry.')
    if not np.allclose(orientations, orientations[0], atol=1e-5, rtol=0):
        raise ValueError('Changing frame orientations are unsupported.')
    if not np.allclose(spacings, spacings[0], atol=1e-5, rtol=0) or (spacings <= 0).any():
        raise ValueError('Invalid or changing pixel spacing.')
    col_dir, row_dir = orientations[0, :3], orientations[0, 3:]
    if (not np.isclose(np.linalg.norm(col_dir), 1, atol=1e-5)
            or not np.isclose(np.linalg.norm(row_dir), 1, atol=1e-5)
            or abs(np.dot(col_dir, row_dir)) > 1e-5):
        raise ValueError('Orientation vectors must be orthonormal.')
    normal = np.cross(col_dir, row_dir)
    depth = positions @ normal
    origin = positions[np.argmin(depth)]
    offsets = depth - depth.min()
    if not np.allclose(positions, origin + offsets[:, None]*normal, atol=1e-3, rtol=0):
        raise ValueError('Shifted/tilted stacks are unsupported; registration must not be guessed.')
    declared = [v for v in declared_steps if v is not None]
    if declared:
        step = declared[0]
        if len(declared) != n or not np.isfinite(step) or step <= 0 or not np.allclose(declared, step, atol=1e-4, rtol=0):
            raise ValueError('Invalid or inconsistent SpacingBetweenSlices.')
        step_source = 'SpacingBetweenSlices'
    else:
        unique = np.sort(np.unique(np.round(offsets, 4)))
        gaps = np.diff(unique)
        if not len(gaps) or not np.allclose(gaps, gaps[0], atol=1e-3, rtol=0):
            raise ValueError('Slice spacing ambiguous: need declared spacing or uniformly sampled positions.')
        step = float(gaps[0])
        step_source = 'Uniform encoded frame positions; no finer omitted grid can be established'
    indices = np.rint(offsets / step).astype(int)
    if not np.allclose(indices * step, offsets, atol=1e-3, rtol=0):
        raise ValueError('Frame positions do not lie on the declared slice grid.')
    depth_size = int(indices.max()) + 1
    if (depth_size+2)*(rows+2)*(cols+2) > max_voxels:
        raise ValueError('Reconstructed grid exceeds voxel limit.')
    pairs = list(zip(numbers, indices.tolist()))
    if len(set(pairs)) != len(pairs):
        raise ValueError('Repeated segment/position: duplicate or temporal frames unsupported.')
    pixels = np.asarray(ds.pixel_array)
    if n == 1 and pixels.ndim == 2:
        pixels = pixels[None]
    if pixels.shape != (n, rows, cols) or not np.isin(pixels, [0, 1]).all():
        raise ValueError('Decoded pixels are not the expected binary frames.')
    for number, seg in segments.items():
        seg['positive_voxels'] = int(pixels[np.array(numbers) == number].sum())
    meshes, statuses = {}, {}
    # Index order is (slice,row,column); DICOM PixelSpacing is (row,column).
    affine = np.column_stack((normal*step, row_dir*spacings[0, 0], col_dir*spacings[0, 1]))
    for role in ('lung', 'tumour', 'nodule'):
        matching = [i for i, num in enumerate(numbers) if segments[num]['role'] == role]
        declared_role = any(seg['role'] == role for seg in segments.values())
        if not declared_role:
            statuses[role] = 'not_available'
            continue
        volume = np.zeros((depth_size, rows, cols), dtype=np.uint8)
        for i in matching:
            volume[indices[i]] |= pixels[i]
        count = int(volume.sum())
        if not count:
            statuses[role] = 'empty_annotation'
            continue
        # Pad with zero so a mask touching a border still has a closed surface.
        verts, faces, _, _ = marching_cubes(np.pad(volume, 1), level=.5, allow_degenerate=False)
        verts = (verts - 1) @ affine.T + origin
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        # Keep geometry fixed; correct winding for the index-to-LPS handedness.
        if mesh.volume < 0:
            mesh.invert()
        meshes[role] = mesh
        statuses[role] = 'available'
    audit = dict(segments=list(segments.values()), annotation_status=statuses,
        grid_shape=[depth_size, rows, cols], spacing_mm=[*spacings[0].tolist(), step],
        slice_spacing_source=step_source, origin_lps_mm=origin.tolist(),
        index_to_lps_matrix=affine.tolist(), mesh_method='marching_cubes level 0.5, zero-padded, unsmoothed',
        ignored_labels=[s['label'] for s in segments.values() if s['role'] not in ('lung', 'tumour', 'nodule')])
    return meshes, audit


def record_identity(record):
    return (record['cohort_id'], record['patient_id'], record['study_uid'], record.get('seg_sop_uid', ''))


def run(input_dir, config, manifest, aliases=None, max_voxels=100_000_000, *, cohort_plan=None):
    input_dir, manifest = Path(input_dir).resolve(), Path(manifest).resolve()
    if not input_dir.is_dir():
        raise ValueError('Input must be an existing directory.')
    if cohort_plan is not None:
        from vht_cohort_index import patient_index_from_plan
        index = patient_index_from_plan(cohort_plan)
    else:
        index = patient_index(config)  # Backward compatibility for standalone 03/tests.
    payload = json.loads(manifest.read_text()) if manifest.exists() else {'schema_version': 1, 'studies': []}
    if payload.get('schema_version') != 1:
        raise ValueError('Unsupported existing imaging manifest version.')
    records = {record_identity(r): r for r in payload['studies']}
    if len(records) != len(payload['studies']):
        raise ValueError('Duplicate identities in existing manifest.')
    generated_root = manifest.parent / 'data' / 'imaging_generated'
    report = dict(preparer_version=VERSION, input=str(input_dir), files=[], prepared=0, reused=0,
                  skipped=0, errors=0, scope='BINARY SEG to surfaces; no new segmentation or time alignment')
    # Snapshot the list before writing outputs. Never scan generated output recursively.
    paths = [p for p in sorted(input_dir.rglob('*')) if p.is_file()
             and not p.resolve().is_relative_to(generated_root.resolve())]
    seen_sops = {}
    for path in paths:
        entry = {'file': str(path.relative_to(input_dir))}
        report['files'].append(entry)
        try:
            try:
                ds = pydicom.dcmread(path, stop_before_pixels=True)
            except InvalidDicomError:
                entry.update(status='skipped', reason='Not a readable Part 10 DICOM file.')
                report['skipped'] += 1
                continue
            if str(getattr(ds, 'SOPClassUID', '')) != SEG_UID:
                entry.update(status='skipped', reason='Not DICOM SEG; CT/PET/RTSTRUCT are not converted by this importer.')
                report['skipped'] += 1
                continue
            pid = str(getattr(ds, 'PatientID', '')).strip()
            entry['patient_id'] = pid
            cohorts = index.get(pid, set())
            if len(cohorts) != 1:
                raise ValueError('PatientID must match exactly one configured clinical cohort; unknown or ambiguous ID.')
            cid = next(iter(cohorts))
            source_hash = digest(path)
            sop = str(getattr(ds, 'SOPInstanceUID', ''))
            if sop in seen_sops:
                if seen_sops[sop] != source_hash:
                    raise ValueError('Different files have the same SOPInstanceUID; refusing conflicting source.')
                entry.update(status='skipped', reason='Duplicate copy of the same source object.')
                report['skipped'] += 1
                continue
            seen_sops[sop] = source_hash
            identity = (cid, pid, str(getattr(ds, 'StudyInstanceUID', '')), sop)
            settings = dict(version=VERSION, labels=aliases or DEFAULT_LABELS, max_voxels=max_voxels)
            fingerprint = hashlib.sha256((source_hash + json.dumps(settings, sort_keys=True)).encode()).hexdigest()
            existing = records.get(identity)
            if existing and existing.get('preparation_fingerprint') == fingerprint:
                files = [existing.get(k) for k in ('source_seg','lung_mesh','tumour_mesh','nodule_mesh') if existing.get(k)]
                if all((manifest.parent/f).is_file() and digest(manifest.parent/f) == existing['sha256'][Path(f).name] for f in files):
                    entry.update(status='reused', study_uid=identity[2])
                    report['reused'] += 1
                    continue
            if existing:
                old_source = existing.get('source_seg', '')
                old_hash = existing.get('sha256', {}).get(Path(old_source).name)
                if old_hash and old_hash != source_hash:
                    raise ValueError('Source bytes differ for an already registered SOPInstanceUID; resolve the conflict explicitly.')
            ds = pydicom.dcmread(path)
            meshes, audit = decode_seg(ds, aliases=aliases, max_voxels=max_voxels)
            if not meshes:
                raise ValueError('No non-empty recognised lung/tumour/nodule masks; no imaging record added. ' + json.dumps(audit['annotation_status']))
            # Content-addressed directories preserve originals and previous successful versions.
            dest = generated_root / fingerprint
            dest.mkdir(parents=True, exist_ok=True)
            copied = dest/'source_seg.dcm'
            if not copied.exists() or digest(copied) != source_hash:
                shutil.copy2(path, copied)
            mesh_paths = {}
            for role, mesh in meshes.items():
                out = dest/f'{role}.stl'
                mesh.export(out)
                mesh_paths[role+'_mesh'] = out.relative_to(manifest.parent).as_posix()
            algorithms = sorted({s['algorithm'] for s in audit['segments'] if s['role'] in meshes})
            types = sorted({s['algorithm_type'] for s in audit['segments'] if s['role'] in meshes})
            r = dict(cohort_id=cid, patient_id=pid, study_uid=str(ds.StudyInstanceUID),
                study_date=str(getattr(ds, 'StudyDate', '')), clinical_day=None,
                date_note='De-identified date; not aligned to clinical replay.',
                seg_series_uid=str(ds.SeriesInstanceUID), seg_sop_uid=sop,
                series_description=str(getattr(ds, 'SeriesDescription', '')),
                frame_of_reference_uid=str(ds.FrameOfReferenceUID),
                referenced_series_uids=[str(s.SeriesInstanceUID) for s in getattr(ds, 'ReferencedSeriesSequence', [])],
                annotation_type='Source segmentation ('+', '.join(types)+')', algorithm=', '.join(algorithms),
                source_coordinate_system='LPS', units='mm', seg_spacing_mm=audit['spacing_mm'],
                source_seg=copied.relative_to(manifest.parent).as_posix(),
                preparation_fingerprint=fingerprint, preparation=audit, annotation_status=audit['annotation_status'],
                **mesh_paths)
            r['sha256'] = {p.name:digest(p) for p in [copied, *[dest/f'{role}.stl' for role in meshes]]}
            atomic_json(dest/'preparation.json', audit)
            records[identity] = r
            # Commit each successful object atomically; one bad file cannot undo earlier work.
            atomic_json(manifest, {'schema_version':1, 'studies':list(records.values())})
            entry.update(status='prepared', cohort_id=cid, study_uid=r['study_uid'],
                         annotation_status=audit['annotation_status'], ignored_labels=audit['ignored_labels'])
            report['prepared'] += 1
        except Exception as exc:
            entry.update(status='error', reason=f'{type(exc).__name__}: {exc}')
            report['errors'] += 1
    atomic_json(manifest.parent/'imaging_preparation_report.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='Folder of downloaded DICOM files, searched recursively')
    identity_source = parser.add_mutually_exclusive_group()
    identity_source.add_argument('--cohort-plan', help='Frozen full-cohort GDC plan from notebook 08; no clinical CSVs needed')
    identity_source.add_argument('--cohorts', default='cohorts.json', help='Legacy standalone clinical CSV configuration')
    parser.add_argument('--manifest', default='imaging_manifest.json', help='Manifest to add/update; existing unrelated records retained')
    parser.add_argument('--segment-map', help='Optional JSON of exact segment labels to lung/tumour/nodule/ignore')
    parser.add_argument('--max-voxels', type=int, default=100_000_000, help='Maximum decoded or reconstructed voxel count per object')
    args = parser.parse_args()
    aliases = dict(DEFAULT_LABELS)
    if args.segment_map:
        custom = json.loads(Path(args.segment_map).read_text())
        if not isinstance(custom, dict) or any(v not in ('lung','tumour','nodule','ignore') for v in custom.values()):
            parser.error('Segment map must map labels to lung, tumour, nodule or ignore.')
        aliases.update({normalise(k):v for k,v in custom.items()})
    try:
        report = run(args.input, args.cohorts, args.manifest, aliases, args.max_voxels,
                     cohort_plan=args.cohort_plan)
    except Exception as exc:
        parser.exit(2, f'Preparation failed: {exc}\n')
    print(f"Prepared: {report['prepared']}; reused: {report['reused']}; skipped: {report['skipped']}; errors: {report['errors']}")
    print('Details: imaging_preparation_report.json beside the manifest. Restart the dashboard kernel after preparation.')
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
