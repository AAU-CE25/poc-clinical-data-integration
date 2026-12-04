"""Jupyter interface for the model-independent patient replay."""
import html
import pandas as pd
import matplotlib.pyplot as plt
import ipywidgets as widgets
from IPython.display import display, clear_output
from legacy.vht_replay import patient_snapshot, visible_observations, observation_days
from legacy.vht_anatomy import anatomy_figure, location_summary
from vht_imaging import ImagingPanel


def timeline_figure(records, day, time_reference):
    points = records[['day', 'disease_response', 'response_conflict']].drop_duplicates().copy()
    points['label'] = points['disease_response'].map({
        'TF-Tumor Free': 'Tumour-free', 'WT-With Tumor': 'With tumour'
    }).fillna('State not recorded / unsupported')
    points.loc[points['response_conflict'], 'label'] = 'Conflicting states'
    points = points.drop_duplicates(['day', 'label'])
    categories = ['State not recorded / unsupported', 'Tumour-free', 'With tumour', 'Conflicting states']
    fig, ax = plt.subplots(figsize=(10, 3.4), layout='constrained')
    for y, (label, colour) in enumerate(zip(categories, ['#8b95a5', '#14847c', '#7b5cc7', '#cf7c16'])):
        part = points.loc[points['label'].eq(label)]
        ax.scatter(part['day'], [y] * len(part), s=80, color=colour, edgecolors='white', zorder=3)
    ax.axvline(day, color='#304a63', linestyle='--')
    ax.set(yticks=range(4), yticklabels=categories, ylim=(-.6, 3.6),
           xlim=(-max(2, day*.02), max(30, day*1.05)),
           xlabel=f'Days since {time_reference}', title='Observations available by the selected day')
    ax.grid(axis='x', alpha=.15)
    for edge in ['top', 'right']:
        ax.spines[edge].set_visible(False)
    if points.empty:
        ax.text(.5, .5, 'No dated observations available yet', transform=ax.transAxes,
                ha='center', color='#657080')
    return fig


def card(label, value, detail):
    return ('<div style="flex:1;min-width:190px;padding:14px;border:1px solid #dbe3ec;'
            'border-radius:10px;background:white;color:#193044;">'
            f'<div style="font-size:12px;">{html.escape(label)}</div>'
            f'<div style="font-size:20px;font-weight:600;margin:6px 0;">{html.escape(str(value))}</div>'
            f'<div style="font-size:12px;">{html.escape(detail)}</div></div>')


def disease_status_html(snapshot, note):
    """Visualise the recorded state without assigning it to an anatomical site."""
    raw = snapshot['last_recorded_state']
    measured = snapshot['last_state_observation_day']
    age = snapshot['days_since_state_observation']
    day = snapshot['replay_day']
    styles = {
        'TF-Tumor Free': ('Tumour-free', '✓', '#08746b', '#edf8f5'),
        'WT-With Tumor': ('With tumour', '!', '#7145a0', '#f5effa'),
        'Conflicting observations': ('Conflicting observations', '≠', '#865509', '#fff7e8'),
    }
    state, symbol, colour, background = styles.get(raw, ('Unknown', '?', '#526476', '#f0f3f6'))
    older = measured is not None and age > 0
    if measured is None:
        heading = 'No recorded disease state available'
        timing = f'Replay day {day} · No dated state observation available by this day'
    elif raw == 'Conflicting observations':
        heading = 'Conflicting recorded states — presence unresolved'
        timing = f'Observation day {measured:.0f} · {age:.0f} days before the selected day'
    elif older:
        heading = f'Last recorded: {state.lower()}'
        timing = f'Observation day {measured:.0f} · {age:.0f} days before the selected day'
    else:
        heading = ('Tumour-free at this observation' if raw == 'TF-Tumor Free'
                   else 'Tumour present at this observation')
        timing = f'Observation day {measured:.0f} · Recorded on the selected day'
    # Unknown current status must remain prominent between observation dates.
    freshness = ('No observation confirms the disease state on the selected day.' if older else '')
    location = ('Location not specified in this follow-up.' if raw == 'WT-With Tumor' else
                'The diagnosis diagram is separate anatomical context.')
    border = 'dashed' if older else 'solid'
    return (
        f'<div role="status" aria-live="polite" style="display:flex;flex-wrap:wrap;gap:18px;'
        f'align-items:center;padding:20px;margin-bottom:12px;border:2px {border} {colour};'
        f'border-radius:12px;background:{background};color:#193044;">'
        f'<div aria-hidden="true" style="display:flex;align-items:center;justify-content:center;'
        f'width:72px;height:72px;flex-shrink:0;border-radius:50%;border:3px {border} {colour};'
        f'font-size:40px;font-weight:bold;color:{colour};">{symbol}</div>'
        '<div style="flex:1;min-width:220px;">'
        f'<div style="font-size:12px;">RECORDED DISEASE STATE · REPLAY DAY {day}</div>'
        f'<div style="font-size:23px;font-weight:650;margin:5px 0;">{html.escape(heading)}</div>'
        f'<div>{html.escape(timing)}</div>'
        f'<div style="font-weight:600;margin-top:8px;">{html.escape(freshness)}</div>'
        f'<div style="margin-top:8px;">Latest recorded state: {html.escape(state)}</div>'
        f'<div style="margin-top:6px;">{html.escape(note)}</div>'
        f'<div style="margin-top:6px;">{html.escape(location)}</div>'
        '</div></div>')


class PatientDashboard:
    def __init__(self, cohorts, anatomy=None, imaging=None):
        if not cohorts:
            raise ValueError('Load at least one cohort first.')
        self.cohorts = cohorts
        self.anatomy = anatomy or {}
        self.imaging_panel = ImagingPanel(imaging)
        self._anatomy_selection = None
        self.busy = False
        self.cohort_select = widgets.Dropdown(options=[(c.label, cid) for cid, c in cohorts.items()],
            description='Cohort:', layout=widgets.Layout(width='450px', max_width='100%'))
        self.imaging_only = widgets.Checkbox(value=False, description='Only patients with imaging',
            indent=False, layout=widgets.Layout(width='auto'))
        self.imaging_coverage = widgets.HTML()
        self.scan_count = widgets.HTML()
        self.patient_select = widgets.Dropdown(description='Patient:', layout=widgets.Layout(width='330px', max_width='100%'))
        self.day = widgets.IntSlider(value=0, min=0, max=1, step=1, description='Day:',
            continuous_update=False, layout=widgets.Layout(width='95%', max_width='650px'))
        button_layout = widgets.Layout(width='210px')
        self.previous = widgets.Button(description='Previous observation', icon='step-backward', layout=button_layout)
        self.next = widgets.Button(description='Next observation', icon='step-forward', layout=button_layout)
        self.profile = widgets.HTML()
        self.summary = widgets.HTML()
        self.plot = widgets.Output()
        self.records = widgets.Output()
        self.status = widgets.HTML()
        self.model = widgets.HTML()
        self.anatomy_plot = widgets.Output()
        self.anatomy_note = widgets.HTML()
        self.anatomy_state = widgets.HTML()
        self.anatomy_source = widgets.Output()
        self.anatomy_details = widgets.Accordion(children=[self.anatomy_source])
        self.anatomy_details.set_title(0, "Diagnosis source for the anatomical view")
        self.anatomy_details.selected_index = None
        self.anatomy_context = widgets.Accordion(children=[widgets.VBox(
            [self.anatomy_note, self.anatomy_plot, self.anatomy_details])])
        self.anatomy_context.set_title(0, 'Show diagnosis location — not current tumour presence')
        self.anatomy_context.selected_index = None
        self.replay_note = widgets.HTML()
        self.details = widgets.Accordion(children=[self.records])
        self.details.set_title(0, 'Source records available by this day')
        self.details.selected_index = None
        def section(title, subtitle, children):
            heading = widgets.HTML(
                '<div style="color:#193044;padding:3px 0 8px;">'
                f'<h3 style="margin:0 0 4px;font-size:18px;">{html.escape(title)}</h3>'
                f'<p style="margin:0;color:#526476;">{html.escape(subtitle)}</p></div>')
            return widgets.VBox([heading] + children, layout=widgets.Layout(
                border='1px solid #dbe3ec', padding='16px', margin='0 0 14px 0',
                width='100%'))

        selectors = widgets.Box([self.cohort_select, self.patient_select],
            layout=widgets.Layout(display='flex', flex_flow='row wrap'))
        buttons = widgets.Box([self.previous, self.next],
            layout=widgets.Layout(display='flex', flex_flow='row wrap'))
        self.widget = widgets.VBox([
            widgets.HTML('<div style="padding:14px 0;color:#193044;">'
                '<div style="font-size:12px;letter-spacing:1px;">LUNG CANCER · RESEARCH PROTOTYPE</div>'
                '<h2 style="font-size:27px;margin:7px 0;">Patient overview</h2>'
                '<p style="margin:0;">Explore how a patient’s recorded information changes over time.</p></div>'),
            section('1 · Patient', 'Choose a cohort and patient. Profile fields are baseline context.',
                    [selectors, self.imaging_only, self.imaging_coverage, self.profile]),
            section('2 · Recorded state at the selected day',
                    'Move through follow-up observations. Missing responses do not erase a recorded state.',
                    [self.day, buttons, self.summary, self.replay_note]),
            section('Disease status and anatomical context',
                    'The status indicator follows the replay. The optional diagram shows the site recorded in the diagnosis.',
                    [self.anatomy_state, self.anatomy_context]),
            section('Patient imaging · separate scan context',
                    'Explore available lung, tumour and nodule annotations for the selected patient.',
                    [self.scan_count, self.imaging_panel.widget]),
            section('3 · Observation timeline',
                    'Each marker represents a recorded observation; gaps do not describe the patient’s condition.',
                    [self.plot]),
            section('4 · Model output', 'Reserved for the prediction pipeline.', [self.model]),
            section('5 · Source records and data coverage',
                    'Inspect the evidence behind this replay.', [self.details, self.status]),
            widgets.HTML('<p style="font-size:12px;color:#526476;">'
                'Retrospective research view. Observation dates stand in for availability dates; '
                'reporting delays are unknown. Navigation uses the full retrospective date range. '
                'This view does not provide a clinical recommendation.</p>')
        ], layout=widgets.Layout(width='100%', max_width='1100px'))
        self.cohort_select.observe(self._change_cohort, names='value')
        self.patient_select.observe(self._change_patient, names='value')
        self.imaging_only.observe(self._change_imaging_filter, names='value')
        self.day.observe(self._change_day, names='value')
        self.previous.on_click(lambda button: self.jump(False))
        self.next.on_click(lambda button: self.jump(True))
        self._change_cohort()

    @property
    def cohort(self):
        return self.cohorts[self.cohort_select.value]

    def _reset_day(self):
        self.day.value = 0
        days = observation_days(self.cohort, self.patient_select.value) if self.patient_select.value is not None else []
        self.day.max = max([1] + days)
        self.day.disabled = not days or max(days) == 0

    def _imaging_records(self, patient_id):
        return self.imaging_panel.records.get((self.cohort.cohort_id, patient_id), [])

    def _update_patient_options(self, reset=False):
        previous = self.patient_select.value
        options = [pid for pid in self.cohort.selectable_patients
                   if not self.imaging_only.value or self._imaging_records(pid)]
        self.busy = True
        try:
            self.patient_select.options = options
            selected = previous if previous in options and not reset else (options[0] if options else None)
            self.patient_select.value = selected
            self.patient_select.disabled = not options
            if reset or selected != previous:
                self._reset_day()
        finally:
            self.busy = False
        self.render()

    def _change_cohort(self, change=None):
        self._update_patient_options(reset=True)

    def _change_imaging_filter(self, change=None):
        self._update_patient_options()

    def _render_imaging_counts(self):
        patients = set(self.cohort.patients['patient_id'])
        covered = {pid for pid in patients if self._imaging_records(pid)}
        studies = {(pid, r['study_uid']) for pid in covered for r in self._imaging_records(pid)}
        self.imaging_coverage.value = (
            f'<p style="margin:8px 0;color:#334c62;"><b>{len(covered)} of {len(patients)} '
            f'clinical patients have prepared imaging</b> in {html.escape(self.cohort.cohort_id)} '
            f'· {len(studies)} scans.<br>Showing {len(self.patient_select.options)} of '
            f'{len(self.cohort.selectable_patients)} selectable patients. '
            'Coverage describes the imaging loaded into this dashboard.</p>')
        pid = self.patient_select.value
        records = self._imaging_records(pid) if pid is not None else []
        count = len({r['study_uid'] for r in records})
        self.scan_count.value = (f'<p><b>Available scans: {count}</b>'
            + (f' · {len(records)} annotation sets' if len(records) != count else '')
            + '</p>') if pid is not None else ''

    def _render_empty_selection(self):
        self.last_snapshot = None
        self._anatomy_selection = None
        self.last_anatomy_key = ''
        self.imaging_panel.select_patient(self.cohort.cohort_id, None)
        self.imaging_panel.note.value = '<p>No patient selected.</p>'
        self.profile.value = ('<p><b>No selectable patients have prepared imaging in this cohort.</b> '
                              'Uncheck “Only patients with imaging” to view clinical records.</p>')
        for item in (self.summary, self.replay_note, self.anatomy_state, self.anatomy_note,
                     self.model, self.status):
            item.value = ''
        for output in (self.plot, self.records, self.anatomy_plot, self.anatomy_source):
            with output:
                clear_output(wait=False)
        self.anatomy_context.selected_index = None
        self.anatomy_details.selected_index = None
        self.details.selected_index = None
        self.details.set_title(0, 'Source records — no patient selected')
        self.previous.disabled = self.next.disabled = self.day.disabled = True

    def _change_patient(self, change=None):
        if self.busy:
            return
        self.busy = True
        try:
            self._reset_day()
        finally:
            self.busy = False
        self.render()

    def _change_day(self, change):
        if not self.busy:
            self.render()

    def jump(self, forward):
        if self.patient_select.value is None:
            return
        days = observation_days(self.cohort, self.patient_select.value)
        candidates = [d for d in days if (d > self.day.value if forward else d < self.day.value)]
        if candidates:
            self.day.value = min(candidates) if forward else max(candidates)

    def render(self):
        cohort, pid, day = self.cohort, self.patient_select.value, self.day.value
        self._render_imaging_counts()
        if pid is None:
            self._render_empty_selection()
            return
        snapshot = patient_snapshot(cohort, pid, day)
        visible = visible_observations(cohort, pid, day)
        self.last_snapshot = snapshot  # Also useful for callback checks.
        selection = (cohort.cohort_id, pid)
        if selection != self._anatomy_selection:
            self.render_anatomy(selection)
            self.imaging_panel.select_patient(*selection)
            self._anatomy_selection = selection
        names = {'TF-Tumor Free': 'Tumour-free', 'WT-With Tumor': 'With tumour'}
        state = names.get(snapshot['last_recorded_state'], snapshot['last_recorded_state'])
        measured = snapshot['last_state_observation_day']
        age_days = snapshot['days_since_state_observation']
        self.summary.value = '<div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:14px;">' + ''.join([
            card('Last recorded disease state', state, 'Latest recognised state available by this day'),
            card('State recorded on', 'Unavailable' if measured is None else f'Day {measured:.0f}',
                 f'Days since {cohort.time_reference}'),
            card('Age of state observation', 'Unavailable' if age_days is None else f'{age_days:.0f} days',
                 'Elapsed time since that recorded state')
        ]) + '</div>'
        if measured is None:
            note = 'No recognised, dated disease-state observation is available by the selected day.'
        elif snapshot['last_recorded_state'] == 'Conflicting observations':
            note = 'The latest state observations conflict. No single disease state has been selected.'
        elif age_days > 0:
            note = (f'The state shown was recorded {age_days:.0f} days earlier. '
                    'The actual disease state on the selected day is unknown.')
        else:
            note = 'A disease-state observation is recorded on this day.'
        if not visible.empty and measured is not None and visible['day'].max() > measured:
            note += ' A later follow-up contains no recognised state and has not replaced it.'
        self.replay_note.value = ('<p style="padding:10px 12px;background:#f0f4f8;'
            'color:#334c62;border-left:3px solid #607c95;">' + html.escape(note) + '</p>')
        self.anatomy_state.value = disease_status_html(snapshot, note)
        profile = cohort.patients.loc[cohort.patients['patient_id'].eq(pid)].iloc[0]
        age = 'Not recorded' if pd.isna(profile['age']) else f'{profile["age"]:g} years'
        sex = 'Not recorded' if pd.isna(profile['sex']) else str(profile['sex'])
        self.profile.value = '<div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:10px;">' + ''.join([
            card('Patient identifier', pid, cohort.cohort_id),
            card('Recorded age at index', age, 'Baseline profile'),
            card('Recorded sex', sex, 'Baseline profile')
        ]) + '</div>'
        self.model.value = ('<div style="padding:12px;background:#f0f4f8;color:#334c62;">'
            '<b>Model not connected</b><p style="margin:6px 0 0;">'
            'No survival estimate or risk score is available in this version.</p></div>')
        self.details.set_title(0, f'Source records available by day {day} ({len(visible)})')
        with self.plot:
            clear_output(wait=True)
            fig = timeline_figure(visible, day, cohort.time_reference)
            display(fig)
            plt.close(fig)
        with self.records:
            clear_output(wait=True)
            if visible.empty:
                print('No dated follow-up records available by this day.')
            else:
                table = visible[['day', 'disease_response', 'response_conflict', 'follow_up_id']].copy()
                table['disease_response'] = table['disease_response'].fillna('Not recorded')
                table.columns = ['Observation day', 'Recorded state', 'Conflict', 'Source record ID']
                display(table.reset_index(drop=True))
        days = observation_days(cohort, pid)
        self.previous.disabled = not any(d < day for d in days)
        self.next.disabled = not any(d > day for d in days)
        own = cohort.observations.loc[cohort.observations['patient_id'].eq(pid)]
        undated = int(own['day'].isna().sum())
        negative = int(own['day'].lt(0).sum())
        self.status.value = (f'<p>{len(visible)} source records available by the selected day.</p>'
            f'<p>Excluded from dated replay: {undated} undated and {negative} negative-day records. '
            'These exclusion counts refer to the full retrospective file.</p>')

    def render_anatomy(self, selection):
        record = self.anatomy.get(selection)
        title, explanation = location_summary(record)
        self.last_anatomy_key = record.get('lobe_key', '') if record else ''
        self.anatomy_context.selected_index = None
        self.anatomy_note.value = (
            '<p style="color:#334c62;">' + html.escape(explanation) + '</p>'
            '<p style="color:#526476;">This is the recorded primary site of origin, not evidence of '
            'a tumour currently present there. The source availability date is unknown. '
            'This panel is retrospective diagnosis context and is not filtered by the replay day. '
            'It does not show recurrence sites or tumour growth.</p>')
        with self.anatomy_plot:
            clear_output(wait=True)
            fig = anatomy_figure(record)
            display(fig)
            plt.close(fig)
        with self.anatomy_source:
            clear_output(wait=True)
            if record is None:
                print('No anatomical source record loaded for this patient.')
            else:
                fields = ['cohort_id','patient_id','diagnosis_id','laterality',
                          'tissue_or_organ_of_origin','location_status','source_row_count',
                          'source_location_values','source_file']
                display(pd.DataFrame([(f,record.get(f,'') or 'Not recorded') for f in fields],
                                     columns=['Field','Recorded value']))

    def close(self):
        self.imaging_panel.close()
        self.cohort_select.unobserve(self._change_cohort, names='value')
        self.patient_select.unobserve(self._change_patient, names='value')
        self.imaging_only.unobserve(self._change_imaging_filter, names='value')
        self.day.unobserve(self._change_day, names='value')
        for item in [self.cohort_select, self.patient_select, self.day, self.previous, self.next,
                     self.imaging_only, self.imaging_coverage, self.scan_count,
                     self.profile, self.summary, self.plot, self.records, self.details, self.status,
                     self.model, self.replay_note, self.anatomy_plot, self.anatomy_note,
                     self.anatomy_source, self.anatomy_details, self.anatomy_state,
                     self.anatomy_context, self.widget]:
            item.close()
