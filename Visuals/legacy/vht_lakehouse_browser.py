"""Read-only patient/publication selection for the existing lakehouse adapter."""
from pathlib import Path
import html

import ipywidgets as widgets
import pandas as pd

from vht_lakehouse import list_publications, load_lakehouse_snapshot
from legacy.vht_lakehouse_dashboard import LakehouseDashboard


class LakehouseBrowser:
    """Keep patient selection, publication and the displayed snapshot consistent.

    Multiple publications require explicit selection. Refresh preserves a selected
    publication only while it still exists; it never silently selects the newest.
    """
    def __init__(self, lakehouse_root, asset_root, initial_bundle_id=""):
        self.lakehouse_root = Path(lakehouse_root).resolve()
        self.asset_root = Path(asset_root).resolve()
        self.dashboard = None
        self.last_error = None
        self._busy = False
        self._closed = False
        self.publications = pd.DataFrame(columns=['bundle_id', 'participant_id', 'published_at'])
        self.patient = widgets.Dropdown(description='Patient:', options=[], value=None,
                                        layout=widgets.Layout(width='100%'))
        self.publication = widgets.Dropdown(description='Snapshot:', options=[], value=None,
                                            layout=widgets.Layout(width='100%'))
        self.cohort = widgets.Dropdown(description='Cohort:',
            options=[('All cohorts','all'),('LUAD','TCGA-LUAD'),('LUSC','TCGA-LUSC')], value='all')
        self.only_models = widgets.Checkbox(description='Only patients with verified local 3D models',
            value=False, indent=False, layout=widgets.Layout(width='100%'))
        self._availability = {}
        self._filter_errors = 0
        self.visible_publications = self.publications.copy()
        self.refresh_button = widgets.Button(description='Refresh patients', icon='refresh')
        self.status = widgets.HTML()
        self.body = widgets.VBox()
        self.help = widgets.HTML('<p>Select a patient and a published snapshot. Refresh reads '
            'the database again; it does not download data or create publications. '
            'The 3D filter checks published files on this computer, not prediction models.</p>')
        self.widget = widgets.VBox([self.help, self.cohort, self.only_models, self.patient, self.publication,
            self.refresh_button, self.status, self.body],
            layout=widgets.Layout(width='100%', max_width='1100px'))
        self.patient.observe(self._patient_changed, names='value')
        self.publication.observe(self._publication_changed, names='value')
        self.cohort.observe(self._filter_changed, names='value')
        self.only_models.observe(self._filter_changed, names='value')
        self.refresh_button.on_click(self._refresh_clicked)
        self.refresh(initial_bundle_id)

    def _clear_view(self):
        self.body.children = ()
        if self.dashboard is not None:
            self.dashboard.close()
            self.dashboard = None

    def refresh(self, preferred_bundle_id=None):
        if self._closed:
            return
        preferred = self.publication.value if preferred_bundle_id is None else preferred_bundle_id
        previous_patient = self.patient.value
        self._clear_view()
        self.last_error = None
        self._availability = {}
        self._filter_errors = 0
        self.status.value = '<p>Reading published patients…</p>'
        self._busy = True
        try:
            self.patient.options = []
            self.publication.options = []
            self.patient.disabled = self.publication.disabled = True
            self.publications = pd.DataFrame(columns=['bundle_id', 'participant_id', 'published_at'])
            rows = list_publications(self.lakehouse_root).copy()
            required = ['bundle_id', 'participant_id', 'published_at']
            if not set(required).issubset(rows.columns):
                raise ValueError('Publication listing is missing required columns.')
            if rows[['bundle_id', 'participant_id']].isna().any().any():
                raise ValueError('Publication listing has missing identities.')
            for col in ['bundle_id', 'participant_id']:
                if not rows[col].map(lambda x: isinstance(x, str) and bool(x.strip())).all():
                    raise ValueError('Publication listing has invalid identities.')
            if rows['bundle_id'].duplicated().any():
                raise ValueError('Publication listing contains duplicate bundle IDs.')
            self.publications = rows.sort_values(['participant_id', 'bundle_id']).reset_index(drop=True)
            self.visible_publications = self._filter_rows(self.publications)
            rows = self.visible_publications
            patients = sorted(rows.participant_id.unique())
            self.patient.options = [('Select a patient…', None)] + [(p, p) for p in patients]
            self.patient.disabled = not patients
            match = rows.loc[rows.bundle_id.eq(preferred)] if preferred else rows.iloc[:0]
            if len(match) == 1:
                self.patient.value = match.iloc[0].participant_id
            elif previous_patient in patients:
                self.patient.value = previous_patient
            elif len(patients) == 1:
                self.patient.value = patients[0]
            else:
                self.patient.value = None
        except Exception as exc:
            self.last_error = str(exc)
            self.status.value = '<p><b>Cannot read publications:</b> ' + html.escape(str(exc)) + '</p>'
        finally:
            self._busy = False
        if self.last_error is None:
            self._set_publications(preferred)

    def _set_publications(self, preferred=None, preserve_view=False):
        if not preserve_view:
            self._clear_view()
        self.last_error = None
        rows = self.visible_publications.loc[self.visible_publications.participant_id.eq(self.patient.value)]
        self._busy = True
        try:
            options = [('Select a snapshot…', None)] + [
                (f'{getattr(row, "source_label", "") + " | " if getattr(row, "source_label", "") else ""}'
                 f'{row.published_at} | {row.bundle_id}', row.bundle_id)
                for row in rows.itertuples(index=False)]
            self.publication.options = options
            self.publication.disabled = len(rows) == 0
            ids = rows.bundle_id.tolist()
            self.publication.value = preferred if preferred in ids else (ids[0] if len(ids) == 1 else None)
        finally:
            self._busy = False
        self._load_selected(preserve_view=preserve_view)

    def _load_selected(self, preserve_view=False):
        # Filter changes may keep the exact existing patient/snapshot widget.
        # Actual refreshes, changed selections and failures still clear the view.
        current = self.dashboard.snapshot if self.dashboard is not None else None
        keep = (preserve_view and current is not None
                and current.participant["participant_id"] == self.patient.value
                and current.bundle_id == self.publication.value)
        if not keep:
            self._clear_view()
        self.last_error = None
        count = self.publications.participant_id.nunique()
        visible = self.visible_publications.participant_id.nunique()
        prefix = f'<p>Showing {visible} of {count} published patient(s); {len(self.visible_publications)} matching snapshot(s).</p>'
        if self._filter_errors:
            prefix += f'<p>{self._filter_errors} snapshot(s) could not be verified for the 3D filter and were excluded.</p>' 
        pid, bid = self.patient.value, self.publication.value
        if not pid or not bid:
            instruction = ('No patients have been published yet.' if count == 0 else
                           'No patients match these filters.' if visible == 0 else
                           'Select a patient.' if not pid else 'Select a snapshot for this patient.')
            self.status.value = prefix + '<p>' + instruction + '</p>'
            return
        if keep:
            self.status.value = prefix + '<p>Viewing <b>' + html.escape(pid) + '</b> · snapshot <code>' + html.escape(bid) + '</code></p>'
            return
        self.status.value = prefix + '<p>Loading ' + html.escape(pid) + ' and checking local imaging…</p>'
        new_dashboard = None
        try:
            snapshot = load_lakehouse_snapshot(self.lakehouse_root, bid, self.asset_root)
            if snapshot.participant['participant_id'] != pid or snapshot.bundle_id != bid:
                raise ValueError('Loaded patient/publication does not match the selection.')
            new_dashboard = LakehouseDashboard(snapshot)
            self.body.children = (new_dashboard.widget,)
            self.dashboard = new_dashboard
            self._availability[bid] = bool(snapshot.imaging)
            self.status.value = prefix + '<p>Viewing <b>' + html.escape(pid) + '</b> · snapshot <code>' + html.escape(bid) + '</code></p>'
        except Exception as exc:
            if new_dashboard is not None:
                new_dashboard.close()
            self.dashboard = None
            self.body.children = ()
            self.last_error = str(exc)
            self.status.value = prefix + '<p><b>Unable to load selected snapshot:</b> ' + html.escape(str(exc)) + '</p>'

    def _filter_rows(self, rows):
        selected = rows
        if self.cohort.value != 'all':
            selected = selected.loc[selected.get('project_id', pd.Series('', index=selected.index)).eq(self.cohort.value)]
        if not self.only_models.value:
            return selected.copy()
        self.status.value = '<p>Checking local 3D files for the selected cohort…</p>'
        ids = []
        for row in selected.itertuples(index=False):
            if not getattr(row, 'has_declared_model', False):
                continue
            if row.bundle_id not in self._availability:
                try:
                    snap = load_lakehouse_snapshot(self.lakehouse_root, row.bundle_id, self.asset_root)
                    if snap.participant['participant_id'] != row.participant_id or snap.bundle_id != row.bundle_id:
                        raise ValueError('Patient mismatch in model availability check.')
                    self._availability[row.bundle_id] = bool(snap.imaging)
                except Exception:
                    self._availability[row.bundle_id] = False
                    self._filter_errors += 1
            if self._availability[row.bundle_id]:
                ids.append(row.bundle_id)
        return selected.loc[selected.bundle_id.isin(ids)].copy()

    def _filter_changed(self, change):
        if self._busy or self._closed:
            return
        previous_patient, preferred = self.patient.value, self.publication.value
        self._busy = True
        self.last_error = None
        try:
            # A filter changes the selection list, not the underlying publications.
            # Use Refresh patients when new publications or local files have changed.
            rows = self._filter_rows(self.publications)
            self.visible_publications = rows
            patients = sorted(rows.participant_id.unique())
            self.patient.options = [('Select a patient…', None)] + [(p, p) for p in patients]
            self.patient.disabled = not patients
            self.patient.value = (previous_patient if previous_patient in patients else
                                  patients[0] if len(patients) == 1 else None)
        except Exception as exc:
            self._clear_view()
            self.patient.options = []
            self.publication.options = []
            self.patient.disabled = self.publication.disabled = True
            self.last_error = str(exc)
            self.status.value = '<p><b>Cannot apply filters:</b> ' + html.escape(str(exc)) + '</p>'
        finally:
            self._busy = False
        if self.last_error is None:
            self._set_publications(preferred, preserve_view=True)

    def _patient_changed(self, change):
        if not self._busy and not self._closed:
            self._set_publications()

    def _publication_changed(self, change):
        if not self._busy and not self._closed:
            self._load_selected()

    def _refresh_clicked(self, button):
        self.refresh()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.cohort.unobserve(self._filter_changed, names='value')
        self.only_models.unobserve(self._filter_changed, names='value')
        self.patient.unobserve(self._patient_changed, names='value')
        self.publication.unobserve(self._publication_changed, names='value')
        self.refresh_button.on_click(self._refresh_clicked, remove=True)
        self._clear_view()
        for widget in [self.cohort, self.only_models, self.patient, self.publication, self.refresh_button, self.status,
                       self.body, self.help, self.widget]:
            widget.close()
