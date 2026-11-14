"""Read a published Delta pilot and connect it to verified local imaging.

No Delta writes, CSV clinical fallback, response inference or time alignment.
The existing imaging viewer is reused; source clinical facts remain explicit.
"""
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import hashlib
import html
import json

import pandas as pd
import pydicom
import ipywidgets as widgets

from vht_imaging import ImagingPanel


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def list_publications(lakehouse_root):
    """List publication IDs for explicit selection; never choose latest implicitly."""
    import duckdb
    from deltalake import DeltaTable
    root = Path(lakehouse_root).resolve()
    table = root / 'gold' / 'patient_bundles'
    if not DeltaTable.is_deltatable(str(table)):
        raise FileNotFoundError(
            f'No published patient bundles at {table}. Run your coworker\'s lakehouse-pilot first, '
            'or point lakehouse_root at its existing output directory.')
    dt = DeltaTable(str(table))
    columns = ['bundle_id', 'participant_id', 'published_at', 'project_id', 'has_declared_model', 'source_label']
    ds = dt.to_pyarrow_dataset()
    query = """
        SELECT 
            bundle_id,
            participant_id,
            published_at,
            json_extract_string(bundle_json, '$.records.participants[0].project_id') AS project_id,
            COALESCE(json_array_length(json_extract(bundle_json, '$.records.model_assets')) > 0, false) AS has_declared_model,
            COALESCE(CASE 
                WHEN json_extract_string(bundle_json, '$.execution.clinic_profile.clinic_id') IS NOT NULL
                THEN 'SIMULATED clinic ' || json_extract_string(bundle_json, '$.execution.clinic_profile.clinic_id') || ' | ' || json_extract_string(bundle_json, '$.execution.clinic_profile.local_patient_id') || ' | revision ' || json_extract_string(bundle_json, '$.execution.clinic_profile.revision')
                ELSE ''
            END, '') AS source_label
        FROM ds
    """
    df = duckdb.query(query).df()
    if df.empty:
        return pd.DataFrame(columns=columns)
    return df[columns]


def publication_source_label(bundle):
    profile = bundle.get('execution', {}).get('clinic_profile')
    if profile is None:
        return ''
    from lakehouse_poc.lakehouse.clinical_harmonization import validate_profile
    validate_profile(profile)
    return f"SIMULATED clinic {profile['clinic_id']} | {profile['local_patient_id']} | revision {profile['revision']}"


def _safe_path(root, relative):
    _require(isinstance(relative, str) and bool(relative), 'Missing declared asset path.')
    path = PurePosixPath(relative)
    _require(not path.is_absolute() and '..' not in path.parts and '\\' not in relative
             and ':' not in relative, f'Unsafe declared asset path: {relative}')
    resolved = (root / relative).resolve()
    _require(resolved.is_relative_to(root), 'An asset path or symlink leaves the supplied asset root.')
    return resolved


def _sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class LakehouseSnapshot:
    root: Path
    bundle_id: str
    bundle: dict
    participant: dict
    imaging: dict
    asset_checks: pd.DataFrame

    @property
    def records(self):
        return self.bundle['records']


def _connect_verified_bundle(root, bundle_id, bundle, asset_root):
    """Internal adapter. Public callers must use load_lakehouse_snapshot."""
    records = bundle['records']
    _require(len(records['participants']) == 1, 'This view expects one participant per publication.')
    person = records['participants'][0]
    pid, cid = person['participant_id'], person['project_id']
    _require(pid == bundle['participant_id'], 'Publication/participant identities disagree.')
    _require(all(r['participant_id'] == pid for rows in records.values() for r in rows),
             'A publication contains another patient\'s records.')
    _require(bundle.get('clinical_alignment') == 'unknown_unaligned',
             'A changed clinical-alignment contract needs an explicit adapter review.')
    _require(bundle.get('predictions') is None,
             'Prediction output is present but has no agreed dashboard contract yet.')
    asset_root = Path(asset_root).resolve()
    checks, imaging = [], {}
    for ann in records['annotations']:
        _require(ann['collection'] == cid and ann['clinical_day'] is None,
                 'Annotation cohort/alignment differs from the supported contract.')
        source = json.loads(ann['source_metadata_json'])
        for source_key, expected in {
            'patient_id':pid, 'cohort_id':cid, 'study_uid':ann['study_instance_uid'],
            'seg_series_uid':ann['seg_series_uid'], 'seg_sop_uid':ann['sop_instance_uid'],
            'source_coordinate_system':ann['coordinate_system'], 'units':ann['units'],
            'frame_of_reference_uid':ann['frame_of_reference_uid'],
        }.items():
            _require(source[source_key] == expected, f'Conflicting annotation field: {source_key}')
        _require(ann['coordinate_system'] == 'LPS' and ann['units'] == 'mm',
                 'The viewer requires LPS surfaces in millimetres.')
        _require(source['source_seg'] == ann['native_uri'] and
                 source['sha256'][PurePosixPath(ann['native_uri']).name] == ann['declared_sha256'],
                 'SEG path/hash declarations disagree.')
        assets = [r for r in records['model_assets'] if r['annotation_version_id'] == ann['row_id']]
        roles = [a['role'] for a in assets]
        _require(len(set(roles)) == len(roles) and all(x in ('lung','tumour','nodule') for x in roles),
                 'Duplicate or unsupported mesh roles in one annotation.')
        _require(set(roles) == {role for role in ('lung','tumour','nodule') if source.get(role+'_mesh')},
                 'Published model assets and source annotation mesh roles disagree.')
        files = [('source_seg', ann['native_uri'], ann['declared_sha256'])]
        for asset in assets:
            field = asset['role']+'_mesh'
            _require(asset['format'] == 'STL' and asset['coordinate_system'] == 'LPS'
                     and asset['units'] == 'mm'
                     and asset['frame_of_reference_uid'] == ann['frame_of_reference_uid'],
                     'Unsupported mesh format or contradictory coordinate frame.')
            _require(source[field] == asset['external_runtime_path'] and
                     source['sha256'][PurePosixPath(source[field]).name] == asset['declared_sha256'],
                     'Mesh path/hash declarations disagree.')
            files.append((field, asset['external_runtime_path'], asset['declared_sha256']))
        resolved, complete = {}, bool(assets)
        for field, relative, expected in files:
            path = _safe_path(asset_root, relative)
            if not path.is_file():
                status = 'missing_local_file'
            elif _sha(path) != expected:
                status = 'checksum_mismatch'
            else:
                status = 'verified_local'
                resolved[field] = str(path)
            complete = complete and status == 'verified_local'
            checks.append(dict(patient_id=pid, seg_sop_uid=ann['sop_instance_uid'],
                               asset=field, relative_path=relative, local_check=status))
        if complete:
            ds = pydicom.dcmread(resolved['source_seg'], stop_before_pixels=True)
            _require(str(ds.PatientID) == pid and str(ds.StudyInstanceUID) == ann['study_instance_uid']
                     and str(ds.SeriesInstanceUID) == ann['seg_series_uid']
                     and str(ds.SOPInstanceUID) == ann['sop_instance_uid']
                     and str(ds.FrameOfReferenceUID) == ann['frame_of_reference_uid'],
                     'Local SEG identity contradicts the published patient/annotation.')
            imaging.setdefault((cid,pid), []).append(dict(source, **resolved))
    for rows in imaging.values():
        rows.sort(key=lambda r:(r.get('study_date',''),r['study_uid'],r['seg_sop_uid']))
    columns = ['patient_id','seg_sop_uid','asset','relative_path','local_check']
    return LakehouseSnapshot(Path(root).resolve(), bundle_id, bundle, person, imaging,
                             pd.DataFrame(checks, columns=columns))


def load_lakehouse_snapshot(lakehouse_root, bundle_id, asset_root):
    """Use the producer's checksum and pinned-version checks before adapting records."""
    from lakehouse_poc.lakehouse.prototype import read_bundle
    _require(isinstance(bundle_id, str) and bool(bundle_id.strip()), 'Select an explicit bundle_id.')
    root = Path(lakehouse_root).resolve()
    # read_bundle verifies Gold identity and each exact pinned Silver revision.
    bundle = read_bundle(root, bundle_id)
    return _connect_verified_bundle(root, bundle_id, bundle, asset_root)


def _value(value):
    return 'Not recorded' if value is None or value == '' else str(value)


def _table(rows):
    return pd.DataFrame(rows).fillna('Not recorded').to_html(index=False, escape=True, border=0)


def clinical_facts_html(snapshot):
    """Display source contexts and missingness without inventing replay observations."""
    parts = ['<p>These are the clinical facts in the selected publication. They are '
             '<b>unreconciled source records</b>, not a current-state summary or an as-of-day replay. '
             'Source offsets are shown with their original field names.</p>']
    def cell_rows(values):
        rows = []
        for field, cell in values.items():
            row = {'Source field':field, 'Recorded value':_value(cell.get('value')),
                   'Missing reason':cell.get('missing_reason') or '',
                   'Source attributes':json.dumps(cell.get('attributes',{}),ensure_ascii=False)}
            if 'clinic_profile' in snapshot.bundle['execution']:
                upstream = cell['upstream_gdc']
                row.update({'Raw clinic cell':json.dumps(cell['clinic_raw'],ensure_ascii=False),
                            'Original GDC value':_value(upstream['value']),
                            'Original GDC missing reason':upstream['missing_reason'] or '',
                            'Original GDC attributes':json.dumps(upstream['attributes'],ensure_ascii=False)})
            rows.append(row)
        return rows

    if 'clinic_profile' in snapshot.bundle['execution']:
        parts.append('<h4>Synthetic demographics and original GDC values</h4>'
                     + _table(cell_rows(json.loads(snapshot.participant['source_values_json']))))
    for fact in snapshot.records['clinical_facts']:
        values = json.loads(fact['source_values_json'])
        rows = cell_rows(values)
        parts.append('<h4>'+html.escape(fact['kind']+' · '+fact['record_context'])+'</h4>'
                     '<p>Source record: '+html.escape(fact['source_record_id'])+'<br>'
                     'Time reference: '+html.escape(_value(fact.get('time_origin')))+'</p>'
                     '<div style="overflow-x:auto">'+_table(rows)+'</div>')
    return ''.join(parts)


def _recorded_values(records, field, source_field=None):
    """Collect distinct source values; never pick a latest or most severe value."""
    values, missing_reasons = set(), set()
    missing = 0
    for record in records:
        source = json.loads(record.get('source_values_json') or '{}')
        cell = source.get(source_field or field, {})
        value = record.get(field, cell.get('value'))
        if value is None or str(value).strip() == '':
            missing += 1
            reason = cell.get('missing_reason')
            if reason:
                missing_reasons.add(str(reason))
        else:
            values.add(str(value))
    ordered = sorted(values, key=str.casefold)
    if not ordered:
        text = 'Not recorded'
        note = ('Source reason: ' + '; '.join(sorted(missing_reasons))) if missing_reasons else ''
    else:
        text = ' / '.join(ordered)
        notes = []
        if len(ordered) > 1:
            notes.append('Multiple recorded values; no latest value inferred.')
        if missing:
            notes.append('Also missing in some records.')
        note = ' '.join(notes)
    return {'value':text, 'note':note}


def clinical_summary(snapshot):
    """A display-only overview of the chosen publication, not a patient-state model."""
    person = snapshot.participant
    facts = snapshot.records['clinical_facts']
    diagnoses = [r for r in facts if r.get('kind') == 'diagnosis']
    outcomes = [r for r in facts if r.get('kind') == 'outcome']
    followups = [r for r in outcomes if r.get('record_context') == 'follow_ups/follow_up']

    def card(label, records, field, source_field=None):
        return dict(label=label, **_recorded_values(records, field, source_field))

    cards = [
        card('Cohort', [person], 'project_id'),
        card('Age at initial pathological diagnosis (years)', [person], 'age_at_initial_pathologic_diagnosis'),
        card('Recorded gender', [person], 'gender'),
        card('Pathological stage', diagnoses, 'pathologic_stage', 'stage_event/pathologic_stage'),
        card('Clinical stage', diagnoses, 'clinical_stage', 'stage_event/clinical_stage'),
        card('Staging edition', diagnoses, 'system_version', 'stage_event/system_version'),
        card('Recorded histology', diagnoses, 'histological_type'),
        {'label':'Follow-up source records', 'value':str(len(followups)),
         'note':'Record count, not a count of dated visits.' if followups else
                'No follow-up records in this publication; this does not establish absence of clinical follow-up.'},
    ]
    followup = [
        card('Vital status in source records', outcomes, 'vital_status'),
        card('Recorded last-follow-up offsets (days)', outcomes, 'days_to_last_followup'),
        card('Recorded last-known-alive offsets (days)', outcomes, 'days_to_last_known_alive'),
    ]
    return {'cards':cards, 'followup':followup, 'clinical_record_count':len(facts)}


def clinical_summary_html(snapshot):
    summary = clinical_summary(snapshot)
    def escape(value):
        return html.escape(str(value), quote=True)

    cards = []
    for item in summary['cards']:
        cards.append('<div style="padding:12px;border:1px solid #dbe3ec;border-radius:8px;min-width:0;overflow-wrap:anywhere">'
            '<div style="font-size:12px;opacity:0.8;margin-bottom:5px">' + escape(item['label']) + '</div>'
            '<div style="font-size:16px;font-weight:600">' + escape(item['value']) + '</div>'
            + ('<div style="font-size:12px;margin-top:5px">' + escape(item['note']) + '</div>' if item['note'] else '')
            + '</div>')
    rows = []
    for item in summary['followup']:
        rows.append('<div style="margin:8px 0;overflow-wrap:anywhere"><b>' + escape(item['label']) + ':</b> '
                    + escape(item['value'])
                    + (' <span style="font-size:12px">(' + escape(item['note']) + ')</span>' if item['note'] else '')
                    + '</div>')
    return ('<p><b>Patient ' + escape(snapshot.participant['participant_id']) + '</b></p>'
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px">'
        + ''.join(cards) + '</div>'
        '<h4>Recorded follow-up information</h4>' + ''.join(rows)
        + '<p style="font-size:12px">Offsets are the source days relative to initial pathological diagnosis. '
          'A last-follow-up or last-known-alive offset is not assigned as the date of every field in its record. '
          'Different recorded vital statuses can reflect change over time; this overview does not order them. '
          'Stages and outcomes do not establish current tumour presence or locate a tumour on a scan.</p>')


class LakehouseDashboard:
    """Database-backed patient overview using the existing 3D ImagingPanel."""
    def __init__(self, snapshot):
        self.snapshot = snapshot
        p = snapshot.participant
        self.imaging_panel = ImagingPanel(snapshot.imaging)
        self.imaging_panel.select_patient(p['project_id'], p['participant_id'])
        from vht_predictions import PredictionPanel
        self.prediction_panel = PredictionPanel(snapshot)
        self._widgets = []

        def markup(text):
            w = widgets.HTML(text);self._widgets.append(w);return w

        def section(title, children):
            w = widgets.VBox([markup('<h3>'+html.escape(title)+'</h3>'),*children],
                layout=widgets.Layout(width='100%',padding='16px',margin='0 0 12px 0',border='1px solid #dbe3ec'))
            self._widgets.append(w);return w

        source_values = json.loads(p.get('source_values_json') or '{}')
        clinical_status = source_values.get('clinical_import_status')
        clinical_availability = ''
        simulation = publication_source_label(snapshot.bundle)
        if simulation:
            profile = snapshot.bundle['execution']['clinic_profile']
            clinical_availability = ('<p><b>' + html.escape(simulation) + '</b>: a synthetic export of '
                'existing GDC demographics/diagnosis, not a treating clinic or a new clinical assessment. '
                'Original values and deliberate export omissions are shown separately.</p>')
        if clinical_status:
            clinical_message = {'no_clinical_xml': 'No matching public clinical XML file was found',
                                'ambiguous_clinical_xml': 'Several clinical XML files were found; none was selected'}.get(
                                    clinical_status, str(clinical_status))
            clinical_availability = ('<p><b>Clinical details not imported:</b> '
                + html.escape(clinical_message)
                + '. This entry identifies a GDC case; it does not contain an imported clinical history.</p>')
        declared = len(snapshot.records['annotations'])
        verified = sum(len(rows) for rows in snapshot.imaging.values())
        image_note = (f'<p>{declared} published annotation set(s); {verified} have all required local files verified.</p>'
            '<p>Imaging dates remain unaligned to clinical follow-up. The database contains asset references; '
            'this viewer separately checks local file hashes and SEG identity before showing a surface.</p>')
        if verified < declared:
            image_note += ('<p><b>Some imaging is unavailable locally.</b> Run notebook 04 in the visualisation '
                           'project or check asset_root. Missing or mismatched files are not rendered.</p>')
        source_rows = [{k:r.get(k) for k in ['referenced_series_uid','resolution_status','source_modality']}
                       for r in snapshot.records['source_references']]
        pins = [{'Table':name,'Delta version':pin['table_version'],'Selected revisions':len(pin['row_ids'])}
                for name,pin in snapshot.bundle['silver'].items()]
        provenance = markup('<p>Bundle ID: <code>'+html.escape(snapshot.bundle_id)+'</code></p>'
            '<p>The producer\'s publication and pinned Silver revisions were verified. '
            'Local imaging checks do not change the database\'s declared/not_checked statuses.</p>'
            +_table(pins)+'<h4>Local imaging checks</h4>'
            +snapshot.asset_checks.to_html(index=False,escape=True,border=0)
            +'<h4>Source-series references</h4>'+_table(source_rows))
        if simulation:
            provenance.value += ('<h4>Synthetic source and pinned mapping/validation</h4><pre>'
                + html.escape(json.dumps(profile,indent=2)) + '</pre>')
        self.provenance = widgets.Accordion(children=[provenance])
        self.provenance.set_title(0,'Publication provenance and asset checks')
        self.provenance.selected_index = None
        self._widgets.append(self.provenance)
        self.clinical_details = widgets.Accordion(children=[markup(clinical_facts_html(snapshot))])
        self.clinical_details.set_title(0, f"Clinical source records ({len(snapshot.records['clinical_facts'])})")
        self.clinical_details.selected_index = None
        self._widgets.append(self.clinical_details)
        self.widget = widgets.VBox([
            markup('<h2>Patient overview · published lakehouse snapshot</h2>'
                   '<p>Read-only database connection. Select a cohort and patient to explore published records.</p>'),
            section('Clinical summary',[markup(clinical_availability + clinical_summary_html(snapshot)),
                                        self.clinical_details]),
            section('Patient imaging · separate scan context',[markup(image_note),self.imaging_panel.widget]),
            section('Overall survival · research model',[self.prediction_panel.widget]),
            section('Replay status',[markup(
                '<p><b>Disease-state replay is not available from this projection.</b> It does not publish '
                'the TF-Tumor Free / WT-With Tumor observations used by notebook 03. '
                'Vital status and therapy outcomes have not been converted into tumour-presence labels.</p>')]),
            self.provenance,
        ],layout=widgets.Layout(width='100%',max_width='1100px'))

    def close(self):
        self.imaging_panel.close()
        self.prediction_panel.close()
        for widget in reversed(self._widgets):
            widget.close()
        self.widget.close()
