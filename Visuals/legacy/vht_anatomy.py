"""Generic lobe schematic driven by recorded diagnosis fields, not a CT scan."""
import json
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Patch
from legacy.prepare_anatomy import classify_location

LABELS = {'right_upper': 'Right upper lobe', 'right_middle': 'Right middle lobe',
          'right_lower': 'Right lower lobe', 'left_upper': 'Left upper lobe',
          'left_lower': 'Left lower lobe'}


def load_anatomy(config_path, cohorts):
    path = Path(config_path).resolve()
    result = {}
    for spec in json.loads(path.read_text(encoding='utf-8'))['cohorts']:
        if not spec.get('anatomy'):
            continue
        cid = spec['cohort_id']
        table = pd.read_csv(path.parent/spec['anatomy'], dtype=str, keep_default_na=False)
        required = {'cohort_id','patient_id','diagnosis_id','laterality',
                    'tissue_or_organ_of_origin','lobe_key','location_status',
                    'source_location_values','source_row_count','source_file'}
        if required - set(table):
            raise ValueError(f'Anatomy columns missing: {sorted(required - set(table))}')
        if not table.cohort_id.eq(cid).all() or not table.patient_id.is_unique:
            raise ValueError('Anatomy cohort mismatch or repeated patient identifiers.')
        patients = cohorts[cid].patients.set_index('patient_id')
        if not set(table.patient_id).issubset(patients.index):
            raise ValueError('Anatomy contains unknown patients.')
        for _, row in table.iterrows():
            expected = patients.loc[row.patient_id].get('diagnosis_id', '')
            expected = '' if pd.isna(expected) else str(expected)
            if row.diagnosis_id != expected:
                raise ValueError('Anatomy must refer to the selected baseline diagnosis.')
            if row.location_status == 'mapped_lobe':
                status, key = classify_location(row.laterality, row.tissue_or_organ_of_origin)
                if status != 'mapped_lobe' or row.lobe_key != key:
                    raise ValueError('Anatomical label does not match its source fields.')
            elif row.lobe_key:
                raise ValueError('Unresolved location must not have a highlight key.')
            result[cid, row.patient_id] = row.to_dict()
    return result


def location_summary(record):
    if record is None:
        return 'Location data not connected', 'No anatomical record is loaded for this patient.'
    if record['location_status'] == 'mapped_lobe':
        return 'Diagnosis site: ' + LABELS[record['lobe_key']], 'Dashed outline = site recorded in the diagnosis; it does not indicate current tumour presence.'
    messages = {
        'no_matching_diagnosis': 'No matching selected diagnosis with location fields.',
        'conflicting_source_values': 'Source location values disagree; no region is highlighted.',
        'inconsistent_location': 'The recorded side and lobe are inconsistent; no region is highlighted.',
        'incomplete_location': 'The recorded side or site is missing; no lobe is inferred.',
        'region_not_mapped': 'The recorded region cannot be assigned to a single lobe.',
    }
    return 'Diagnosis site: lobe not identified', messages.get(record['location_status'], 'Location is unresolved.')


def anatomy_figure(record):
    """Stylised front-view diagram; shapes and fissures are not patient geometry."""
    key = record.get('lobe_key', '') if record and record.get('location_status') == 'mapped_lobe' else ''
    # Patient right is viewer left. Deliberately schematic surfaces, without tumour objects.
    regions = {
        'right_upper': [(4.5,8.8),(4.1,9.05),(3.6,8.85),(3.05,8.3),(2.6,7.5),
                        (2.25,6.5),(2.0,5.6),(4.7,5.6),(4.55,6.5),(4.5,7.5)],
        'right_middle': [(2.0,5.6),(4.7,5.6),(4.9,4.55),(4.95,3.55),(4.6,3.0),(3.0,4.1)],
        'right_lower': [(2.0,5.6),(3.0,4.1),(4.6,3.0),(4.95,3.55),
                        (4.7,2.25),(3.9,2.0),(2.8,2.1),(1.65,2.55),(1.6,3.5),(1.75,4.7)],
        'left_upper': [(5.6,8.8),(6.0,9.05),(6.5,8.85),(7.05,8.3),(7.5,7.5),
                       (7.85,6.5),(8.1,5.6),(7.35,4.7),(6.65,3.8),(5.65,2.85),
                       (5.3,3.5),(5.65,4.3),(6.0,4.9),(5.85,5.5),(5.55,6.0),(5.6,7.5)],
        'left_lower': [(8.1,5.6),(8.35,4.7),(8.5,3.5),(8.4,2.55),
                       (7.3,2.1),(6.2,2.0),(5.5,2.25),(5.65,2.85),(6.65,3.8),(7.35,4.7)],
    }
    positions = {'right_upper':(3.55,7.05),'right_middle':(3.8,4.75),
                 'right_lower':(2.75,3.0),'left_upper':(6.7,6.85),'left_lower':(7.45,3.1)}
    fig, ax = plt.subplots(figsize=(9,5.5), layout='constrained')
    for name, points in regions.items():
        selected = name == key
        patch = Polygon(points, closed=True, facecolor='#edf0f2',
                        edgecolor='#343e47' if selected else '#a0a9b0',
                        linewidth=2.4 if selected else 1.2,
                        linestyle='--' if selected else '-', zorder=3 if selected else 2)
        patch.set_gid(name)
        ax.add_patch(patch)
        label = name.split('_')[1].capitalize()+'\nlobe'
        ax.text(*positions[name], label, ha='center', va='center', fontsize=10, color='#193044', zorder=4)
    ax.plot([5.05,5.05],[9.4,7.5],color='#afbfcc',linewidth=10,solid_capstyle='round',zorder=0)
    ax.plot([4.5,5.05,5.6],[6.9,7.5,6.9],color='#afbfcc',linewidth=8,zorder=0)
    ax.text(3.3,9.7,'PATIENT RIGHT',ha='center',weight='bold',color='#193044')
    ax.text(6.8,9.7,'PATIENT LEFT',ha='center',weight='bold',color='#193044')
    title,_ = location_summary(record)
    ax.set_title(title,fontsize=15,pad=10,color='#193044')
    ax.text(5.05,1.35,'Front view · simplified lobe layout · not to scale',ha='center',fontsize=10,color='#526476')
    ax.text(5.05,.85,'Diagnosis location only — no active tumour is depicted.',ha='center',fontsize=10,color='#526476')
    ax.legend(handles=[Patch(facecolor='#edf0f2',edgecolor='#343e47',linestyle='--',
                             linewidth=2.4,label='Site recorded in diagnosis (not current tumour presence)')],
              loc='lower center',bbox_to_anchor=(.5,-.07),frameon=False,fontsize=9)
    ax.set(xlim=(.9,9.2),ylim=(.4,10.1),aspect='equal')
    ax.axis('off')
    return fig
