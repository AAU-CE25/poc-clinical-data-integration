"""Local cohort loading and patient replay; no training/model dependencies."""
from dataclasses import dataclass
from pathlib import Path
import json
import math
import pandas as pd

KNOWN_STATES = ('TF-Tumor Free', 'WT-With Tumor')


@dataclass
class Cohort:
    cohort_id: str
    label: str
    time_reference: str
    patients: pd.DataFrame
    observations: pd.DataFrame
    selectable_patients: list


def _required(frame, names, name):
    missing = set(names) - set(frame.columns)
    if missing:
        raise ValueError(f'{name} is missing columns: {sorted(missing)}')


def load_cohorts(config_path, include_all_patients=False):
    """Paths are relative to the configuration file; only loaded cohorts appear."""
    path = Path(config_path).resolve()
    configs = json.loads(path.read_text(encoding='utf-8'))['cohorts']
    cohorts = {}
    for spec in configs:
        cid = spec['cohort_id']
        if cid in cohorts:
            raise ValueError(f'Duplicate cohort: {cid}')
        patients = pd.read_csv(path.parent / spec['patients'], dtype={'patient_id': 'string'})
        records = pd.read_csv(path.parent / spec['observations'],
                              dtype={'patient_id': 'string', 'follow_up_id': 'string'})
        _required(patients, ['patient_id'], 'Patient table')
        _required(records, ['patient_id', 'follow_up_id', 'day', 'disease_response'], 'Observation table')
        for frame in [patients, records]:
            if frame['patient_id'].isna().any():
                raise ValueError('Missing patient identifier.')
            if 'cohort_id' in frame and not frame['cohort_id'].eq(cid).all():
                raise ValueError(f'Input cohort identifiers disagree with {cid}.')
            frame['cohort_id'] = cid
        if not patients['patient_id'].is_unique:
            raise ValueError(f'Duplicate patient identifiers within {cid}.')
        if records['follow_up_id'].isna().any() or not records['follow_up_id'].is_unique:
            raise ValueError(f'Missing or duplicate source record identifiers within {cid}.')
        if not set(records['patient_id']).issubset(set(patients['patient_id'])):
            raise ValueError(f'Observations refer to unknown patients in {cid}.')
        for col in ['age', 'sex']:
            if col not in patients:
                patients[col] = pd.NA
        patients['age'] = pd.to_numeric(patients['age'], errors='raise')
        records['day'] = pd.to_numeric(records['day'], errors='raise')
        dates = records['day'].dropna()
        if not dates.map(math.isfinite).all():
            raise ValueError('Observation days must be finite or missing.')
        if not dates.map(lambda x: float(x).is_integer()).all():
            raise ValueError('This dashboard uses whole days; fractional days need different controls.')
        if 'response_conflict' in records:
            flags = records['response_conflict'].astype('string').str.lower().str.strip()
            if not flags.dropna().isin(['true', 'false']).all():
                raise ValueError('Conflict flags must be true, false or missing.')
            records['response_conflict'] = flags.eq('true').fillna(False).astype(bool)
        else:
            records['response_conflict'] = False
        # Also detect conflicting recognised states when importing a new source.
        known = records['disease_response'].where(records['disease_response'].isin(KNOWN_STATES))
        conflicts = known.groupby([records['patient_id'], records['day']]).transform('nunique').gt(1)
        records['response_conflict'] |= conflicts
        selected = set(patients['patient_id'])
        if spec.get('split'):
            split = pd.read_csv(path.parent / spec['split'], dtype={'patient_id': 'string'})
            _required(split, ['patient_id', 'split'], 'Split table')
            if split['patient_id'].isna().any() or not split['patient_id'].is_unique:
                raise ValueError('Missing or duplicate patient IDs in split table.')
            if not set(split['patient_id']).issubset(selected):
                raise ValueError('Split table includes unknown patients.')
            if not include_all_patients:
                selected &= set(split.loc[split['split'].eq(spec['split_value']), 'patient_id'])
        if not selected:
            raise ValueError(f'No selectable patients for {cid}.')
        cohorts[cid] = Cohort(cid, spec['label'], spec['time_reference'], patients,
                             records, sorted(selected))
    if not cohorts:
        raise ValueError('No cohorts configured.')
    return cohorts


def _check_selection(cohort, patient_id, day):
    if not math.isfinite(day) or day < 0:
        raise ValueError('Replay day must be finite and zero or greater.')
    if not cohort.patients['patient_id'].eq(patient_id).any():
        raise KeyError(f'Patient {patient_id} is not in {cohort.cohort_id}.')


def visible_observations(cohort, patient_id, day):
    _check_selection(cohort, patient_id, day)
    records = cohort.observations
    return records.loc[records['patient_id'].eq(patient_id) & records['day'].ge(0)
                       & records['day'].le(day)].sort_values(['day', 'follow_up_id']).copy()


def patient_snapshot(cohort, patient_id, day):
    """Describe recorded patient state; deliberately performs no model calculation."""
    records = visible_observations(cohort, patient_id, day)
    known = records.loc[records['disease_response'].isin(KNOWN_STATES)]
    snapshot = dict(cohort_id=cohort.cohort_id, patient_id=patient_id, replay_day=day,
                    last_state_observation_day=None, days_since_state_observation=None,
                    last_recorded_state='Unknown', model_status='Model not connected')
    if known.empty:
        return snapshot
    last_day = float(known['day'].max())
    latest = known.loc[known['day'].eq(last_day)]
    snapshot.update(last_state_observation_day=last_day, days_since_state_observation=day-last_day)
    if latest['response_conflict'].any() or latest['disease_response'].nunique() != 1:
        snapshot['last_recorded_state'] = 'Conflicting observations'
    else:
        snapshot['last_recorded_state'] = latest['disease_response'].iloc[0]
    return snapshot


def observation_days(cohort, patient_id):
    _check_selection(cohort, patient_id, 0)
    records = cohort.observations
    days = records.loc[records['patient_id'].eq(patient_id) & records['day'].ge(0), 'day']
    return sorted(set(days.astype(int)))
