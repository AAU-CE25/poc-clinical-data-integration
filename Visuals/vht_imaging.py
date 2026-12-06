"""Patient-linked imaging context; deliberately independent of clinical replay day."""
from pathlib import Path
import hashlib
import html
import json
from functools import lru_cache
import numpy as np
import trimesh
import plotly.graph_objects as go
import ipywidgets as widgets


def load_imaging(manifest_path):
    path = Path(manifest_path).resolve()
    payload = json.loads(path.read_text(encoding='utf-8'))
    if payload.get('schema_version') != 1:
        raise ValueError('Unsupported imaging manifest version.')
    result = {}
    seen = set()
    for source in payload['studies']:
        r = dict(source)
        key = (r['cohort_id'], r['patient_id'])
        identity = (*key, r['study_uid'], r.get('seg_sop_uid', ''))
        if identity in seen:
            raise ValueError('Duplicate imaging study identity.')
        seen.add(identity)
        if r['source_coordinate_system'] != 'LPS' or r['units'] != 'mm':
            raise ValueError('This importer expects LPS coordinates in millimetres.')
        if not any(r.get(k) for k in ('lung_mesh', 'tumour_mesh', 'nodule_mesh')):
            raise ValueError('Imaging record has no available surface.')
        for field in ('lung_mesh', 'tumour_mesh', 'nodule_mesh', 'source_seg'):
            if field != 'source_seg' and not r.get(field):
                continue
            p = (path.parent / r[field]).resolve()
            if not p.is_relative_to(path.parent):
                raise ValueError('Imaging paths must stay inside the project folder.')
            if hashlib.sha256(p.read_bytes()).hexdigest() != r['sha256'][p.name]:
                raise ValueError(f'Imaging file differs from manifest: {p.name}')
            r[field] = str(p)
        result.setdefault(key, []).append(r)
    for studies in result.values():
        studies.sort(key=lambda r: (r.get('study_date', ''), r['study_uid'], r.get('seg_sop_uid', '')))
    return result


@lru_cache(maxsize=16)
def read_surface(path):
    mesh = trimesh.load_mesh(path, process=False)
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or faces.ndim != 2
            or faces.shape[1] != 3 or not len(faces) or not np.isfinite(vertices).all()):
        raise ValueError('Mesh must contain finite vertices and triangle faces.')
    if faces.min() < 0 or faces.max() >= len(vertices):
        raise ValueError('Mesh contains invalid triangle indices.')
    # Same rigid conversion for ALL surfaces; preserve relative position and scale.
    # LPS -> RAS: positive X right, positive Y anterior, positive Z superior.
    return vertices * [-1, -1, 1], faces


def imaging_figure(study):
    fig = go.Figure()
    fields = []
    for field, label, colour, opacity in [
        ('lung_mesh', 'Lung annotation', '#7ca8ba', .18),
        ('tumour_mesh', 'Tumour annotation (source segmentation)', '#d64e2a', 1.0),
        ('nodule_mesh', 'Nodule annotation (source segmentation)', '#ab47bc', 1.0),
    ]:
        if not study.get(field):
            continue
        fields.append(field)
        v, f = read_surface(study[field])
        fig.add_trace(go.Mesh3d(x=v[:,0], y=v[:,1], z=v[:,2],
            i=f[:,0], j=f[:,1], k=f[:,2], name=label,
            color=colour, opacity=opacity, showlegend=True,
            hovertemplate=label+'<extra></extra>',
            lighting=dict(ambient=.65, diffuse=.75, specular=.15, roughness=.8)))
    if not fields:
        raise ValueError('No non-empty imaging surface available.')
    camera = dict(eye=dict(x=1.35, y=2.3, z=.7), up=dict(x=0, y=0, z=1))
    # Keep room around the axis box, including after rotating the scene.
    vertices = np.vstack([read_surface(study[key])[0]
                          for key in fields])
    bounds = np.column_stack((vertices.min(axis=0), vertices.max(axis=0)))
    padding = np.maximum(np.ptp(vertices, axis=0) * .08, 1.0)
    ranges = [(lo-pad, hi+pad) for (lo, hi), pad in zip(bounds, padding)]
    spans = np.array([hi - lo for lo, hi in ranges])
    aspect = dict(zip(("x", "y", "z"), spans / spans.max()))
    buttons = [dict(label='Show all' if len(fields) > 1 else 'Show annotation',
                    method='restyle', args=[{'visible': [True]*len(fields)}])]
    if len(fields) > 1:
        names = {'lung_mesh':'Lungs only', 'tumour_mesh':'Tumour only', 'nodule_mesh':'Nodules only'}
        buttons.extend(dict(label=names[field], method='restyle',
                            args=[{'visible':[key == field for key in fields]}])
                       for field in fields)
    buttons.append(dict(label='Reset view', method='relayout', args=[{'scene.camera':camera}]))
    fig.update_layout(height=740, autosize=True, margin=dict(l=45,r=45,t=65,b=55),
        paper_bgcolor='white', font=dict(color='#193044'),
        # Heading belongs to the surrounding HTML, not the control overlay.
        title=dict(text=''),
        legend=dict(orientation='h', x=0, xanchor='left', y=.17, yanchor='top', font=dict(size=11)),
        scene=dict(domain=dict(x=[.04,.96], y=[.27,.98]), aspectmode='manual', aspectratio=aspect, camera=camera, bgcolor='#f6f9fc',
            xaxis=dict(title='R (mm)', range=ranges[0], nticks=4, tickfont=dict(size=10), showbackground=False),
            yaxis=dict(title='A (mm)', range=ranges[1], nticks=4, tickfont=dict(size=10), showbackground=False),
            zaxis=dict(title='S (mm)', range=ranges[2], nticks=4, tickfont=dict(size=10), showbackground=False)),
        uirevision=study['study_uid'],
        updatemenus=[dict(type='buttons', direction='right',x=0,y=1.04, xanchor='left', yanchor='bottom',
            buttons=buttons)],
        sliders=([dict(active=2,x=.05,len=.9,y=.04, xanchor='left', yanchor='top',
            currentvalue=dict(prefix='Lung opacity: '),pad=dict(t=12),
            steps=[dict(label=str(o),method='restyle',args=[{'opacity':o},[fields.index('lung_mesh')]])
                   for o in [0,.08,.18,.3,.5,1]])] if 'lung_mesh' in fields else []))
    return fig


def study_description(r):
    e = lambda x: html.escape(str(x))
    d = r.get('study_date', ''); date = f'{d[:4]}-{d[4:6]}-{d[6:8]}' if len(d) == 8 else 'Not recorded'
    availability = []
    roles = ['lung']
    declared = {s.get('role') for s in r.get('preparation', {}).get('segments', [])}
    is_nodule = 'nodule' in declared or bool(r.get('nodule_mesh')) or 'lung and nodule' in r.get('series_description', '').lower()
    roles.extend(['nodule'] if is_nodule else ['tumour'])
    if is_nodule and r.get('tumour_mesh'):
        roles.append('tumour')
    for role in roles:
        if not r.get(role+'_mesh'):
            state = r.get('annotation_status', {}).get(role, 'not_available')
            detail = 'contains no labelled voxels' if state == 'empty_annotation' else 'is unavailable'
            availability.append(f'{role.capitalize()} annotation {detail}; this does not establish clinical absence.')
    availability_html = '<p><b>'+e(' '.join(availability))+'</b></p>' if availability else ''
    labels = ', '.join(s['label'] for s in r.get('preparation', {}).get('segments', []))
    nodule_note = ('<p><b>Nodule annotation:</b> the source label does not establish that this is a confirmed malignant tumour.</p>' if is_nodule else '')
    source_note = ('<p><b>Source annotation:</b> '+e(r['series_description'])+'</p>' if r.get('series_description') else '')
    return (availability_html + nodule_note + source_note + f'<p><b>{e(r["patient_id"])}</b> · Study date: {e(date)} (de-identified)</p>'
        '<p style="padding:10px;background:#fff5df;color:#664710;">'
        '<b>Separate imaging context — not filtered by the clinical day slider.</b> '
        'The scan has not been aligned to a clinical replay day. The annotation does not '
        'describe tumour presence at the selected follow-up.</p>'
        f'<p>{e(r["annotation_type"])} · {e(r["algorithm"])}. '
        'Surfaces derived from the supplied segmentation; not a newly trained model. '
        'Research visualisation, not a clinically validated lesion boundary.</p>'
        '<details><summary>Imaging source and geometry</summary>'
        f'<p style="overflow-wrap:anywhere;">Study UID: {e(r["study_uid"])}<br>'
        f'SEG series UID: {e(r["seg_series_uid"])}<br>'
        f'Source spacing: {e(r["seg_spacing_mm"])} mm<br>'
        f'Source segment labels: {e(labels or "See original segmentation")}<br>'
        'Axis directions: R = right, A = anterior (front), S = superior (head).<br>'
        'STL source coordinates: LPS, mm; display coordinates: RAS, mm.<br>'
        'All surfaces use the same coordinate conversion, with no separate centring or scaling.</p>'
        '</details>')


class ImagingPanel:
    def __init__(self, records=None):
        self.records = records or {}
        self.selection = None
        self.studies = []
        self.figure_widget = None
        self.active_study = None
        self.selector = widgets.Dropdown(description='Scan:',layout=widgets.Layout(width='95%'))
        self.note = widgets.HTML()
        self.heading = widgets.HTML()
        self.style = widgets.HTML('''<style>
            .vht-imaging-figure { width:100% !important; min-width:0 !important;
                                  align-self:stretch !important; }
        </style>''')
        self.body = widgets.VBox(layout=widgets.Layout(width='100%', align_items='stretch', min_width='0'))
        self.widget = widgets.VBox([self.selector,self.note,self.body], layout=widgets.Layout(width='100%'))
        self.selector.observe(self._select_study,names='value')
        self._busy = False

    def select_patient(self, cohort_id, patient_id):
        key = (cohort_id, patient_id)
        if key == self.selection:
            return
        self.selection = key
        self.studies = self.records.get(key, [])
        self._busy = True
        try:
            self.selector.options = [(f'{r.get("study_date") or "Undated"} · {r.get("series_description") or r.get("annotation_type", "Annotation")} · version {i+1}',i)
                                     for i,r in enumerate(self.studies)]
            self.selector.value = 0 if self.studies else None
            self.selector.disabled = len(self.studies) < 2
            self.selector.layout.display = '' if self.studies else 'none'
        finally:
            self._busy = False
        self._render()

    def _select_study(self, change):
        if not self._busy:
            self._render()

    def _render(self):
        self.body.children = ()
        if self.figure_widget is not None:
            self.figure_widget.close()
            self.figure_widget = None
        self.active_study = None
        if not self.studies:
            self.note.value = ('<p><b>No imaging available in this prototype for this patient.</b> '
                'This is a data-availability statement, not evidence that a tumour is absent.</p>')
            return
        r = self.studies[self.selector.value]
        self.note.value = study_description(r)
        try:
            self.figure_widget = go.FigureWidget(imaging_figure(r))
            self.figure_widget.add_class('vht-imaging-figure')
            self.figure_widget._config = dict(self.figure_widget._config, responsive=True)
        except Exception as exc:
            self.note.value += '<p><b>Unable to render imaging:</b> '+html.escape(str(exc))+'</p>'
            return
        self.active_study = r
        self.heading.value = ('<h4 style="margin:18px 0 8px;">'
                              + html.escape(r['patient_id']) + ' · imaging study</h4>')
        # CSS must be mounted before Plotly measures the container's width.
        self.body.children = (self.style, self.heading, self.figure_widget)

    def close(self):
        self.selector.unobserve(self._select_study,names='value')
        if self.figure_widget is not None:
            self.figure_widget.close()
        for widget in (self.selector,self.note,self.heading,self.style,self.body,self.widget):
            widget.close()
