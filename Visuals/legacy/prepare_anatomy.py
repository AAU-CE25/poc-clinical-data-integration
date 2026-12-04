"""Reproducibly match location fields to each already selected baseline diagnosis.

Run from any directory: python -m legacy.prepare_anatomy
This does not select new diagnoses or change model/replay inputs.
"""
from pathlib import Path
import hashlib
import json
import tarfile
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SIDE = 'diagnoses.laterality'
SITE = 'diagnoses.tissue_or_organ_of_origin'
FIELDS = ['project.project_id', 'cases.submitter_id', 'diagnoses.diagnosis_id', SIDE, SITE]
MISSING = {'', "'--", '--', 'not reported', 'unknown', 'not available', 'nan'}
LOBE_KEYS = {
    ('Right', 'Upper lobe, lung'): 'right_upper',
    ('Right', 'Middle lobe, lung'): 'right_middle',
    ('Right', 'Lower lobe, lung'): 'right_lower',
    ('Left', 'Upper lobe, lung'): 'left_upper',
    ('Left', 'Lower lobe, lung'): 'left_lower',
}


def clean(value):
    if pd.isna(value):
        return ''
    value = str(value).strip()
    return '' if value.lower() in MISSING else value


def classify_location(side, site):
    side, site = clean(side), clean(site)
    if (side, site) in LOBE_KEYS:
        return 'mapped_lobe', LOBE_KEYS[side, site]
    if side == 'Left' and site == 'Middle lobe, lung':
        return 'inconsistent_location', ''
    if not side or not site:
        return 'incomplete_location', ''
    return 'region_not_mapped', ''


def build_locations(baseline, clinical, cohort_id):
    if baseline['patient_id'].isna().any() or not baseline['patient_id'].is_unique:
        raise ValueError('Baseline needs one nonmissing row per patient.')
    missing = set(FIELDS) - set(clinical.columns)
    if missing:
        raise ValueError(f'Missing clinical fields: {sorted(missing)}')
    source = clinical.loc[clinical['project.project_id'].eq(cohort_id), FIELDS].copy()
    # Group by both identifiers; repeated treatment rows do not count as evidence votes.
    groups = {key: frame for key, frame in source.groupby(
        ['cases.submitter_id', 'diagnoses.diagnosis_id'], dropna=False)}
    results = []
    for _, patient in baseline.iterrows():
        pid, did = patient['patient_id'], clean(patient['diagnosis_id'])
        found = groups.get((pid, did)) if did else None
        pairs = set() if found is None else set(zip(found[SIDE].map(clean), found[SITE].map(clean)))
        row = dict(cohort_id=cohort_id, patient_id=pid, diagnosis_id=did,
                   laterality='', tissue_or_organ_of_origin='', lobe_key='',
                   location_status='no_matching_diagnosis',
                   source_row_count=0 if found is None else len(found),
                   distinct_location_pairs=len(pairs),
                   source_location_values='[]', source_file='clinical.tsv',
                   temporal_context='Undated diagnosis context; outside replay filtering')
        if pairs:
            row['source_location_values'] = json.dumps(
                [{'laterality': a, 'tissue_or_organ_of_origin': b} for a, b in sorted(pairs)])
            if len(pairs) > 1:
                row['location_status'] = 'conflicting_source_values'
            else:
                side, site = next(iter(pairs))
                status, key = classify_location(side, site)
                row.update(laterality=side, tissue_or_organ_of_origin=site,
                           location_status=status, lobe_key=key)
        results.append(row)
    return pd.DataFrame(results)


def main():
    archive = ROOT / 'data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz'
    baseline = pd.read_csv(ROOT/'data/luad/patient_baseline.csv', dtype=str)
    with tarfile.open(archive) as tar:
        with tar.extractfile('clinical.tsv') as stream:
            clinical = pd.read_csv(stream, sep='\t', dtype=str, keep_default_na=False)
    locations = build_locations(baseline, clinical, 'TCGA-LUAD')
    locations.to_csv(ROOT/'data/luad/patient_anatomy.csv', index=False)
    split = pd.read_csv(ROOT/'data/luad/patient_split.csv', dtype=str)
    validation = locations.loc[locations.patient_id.isin(split.loc[split.split.eq('validation'), 'patient_id'])]
    audit = dict(cohort='TCGA-LUAD', baseline_rows=len(baseline),
                 status_counts=locations.location_status.value_counts().to_dict(),
                 selectable_rows=len(validation),
                 selectable_status_counts=validation.location_status.value_counts().to_dict(),
                 archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                 source_fields=FIELDS,
                 join_keys=['cohort_id', 'patient_id', 'diagnosis_id'],
                 conflict_rule='Any distinct normalised pair for a selected diagnosis suppresses highlighting.')
    (ROOT/'ANATOMY_AUDIT.json').write_text(json.dumps(audit, indent=2), encoding='utf-8')
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main()
