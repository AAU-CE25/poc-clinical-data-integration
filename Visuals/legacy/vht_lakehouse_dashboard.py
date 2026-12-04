"""Historical notebook widget for a verified lakehouse snapshot."""
import html
import json
import ipywidgets as widgets
from vht_imaging import ImagingPanel
from vht_lakehouse import (
    publication_source_label, clinical_facts_html, clinical_summary_html, _table,
)


class LakehouseDashboard:
    """Database-backed patient overview using the existing 3D ImagingPanel."""
    def __init__(self, snapshot):
        self.snapshot = snapshot
        p = snapshot.participant
        self.imaging_panel = ImagingPanel(snapshot.imaging)
        self.imaging_panel.select_patient(p['project_id'], p['participant_id'])
        from legacy.vht_predictions import PredictionPanel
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
