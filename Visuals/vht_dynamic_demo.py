"""Isolated synthetic patient replay: fixed observations and versioned example outputs.

This module never reads/writes the clinical lakehouse or runs a clinical model.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
import hashlib
import json

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

PATIENT_ID = "VHT-DEMO-001"
TEMPLATE_PATIENT = "TCGA-50-6590"
TEMPLATE_SEG = "1.2.276.0.7230010.3.1.4.17436516.2968739.1720649567.266066"
ASSETS = Path(__file__).resolve().parent


@dataclass(frozen=True)
class AnatomyTemplate:
    lung_vertices: np.ndarray
    lung_faces: np.ndarray
    lesion_vertices: np.ndarray
    lesion_faces: np.ndarray
    lesion_center: np.ndarray
    lesion_volume_mm3: float
    extent: float
    source: str


@lru_cache(maxsize=2)
def load_anatomy_template(root):
    """Use a single matched annotation set; verify the two local mesh hashes."""
    import trimesh
    root = Path(root).resolve()
    manifest = json.loads((root / "imaging_manifest.json").read_text(encoding="utf-8"))
    study = next((s for s in manifest["studies"] if s["patient_id"] == TEMPLATE_PATIENT
                  and s["seg_sop_uid"] == TEMPLATE_SEG), None)
    if study is None or manifest.get("schema_version") != 1:
        raise ValueError("Reference annotation not present in the imaging manifest")
    if study.get("source_coordinate_system") != "LPS" or study.get("units") != "mm":
        raise ValueError("Reference annotation geometry must use LPS millimetres")
    meshes=[]
    for field in ("lung_mesh","tumour_mesh"):
        path=(root / study[field]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Reference mesh path outside Visuals")
        if hashlib.sha256(path.read_bytes()).hexdigest() != study["sha256"][path.name]:
            raise ValueError("Reference mesh hash mismatch")
        mesh=trimesh.load_mesh(path,process=True)
        if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
            raise ValueError("Invalid reference mesh")
        meshes.append(mesh)
    lung,tumor=meshes
    if not tumor.is_watertight or abs(float(tumor.volume)) <= 0:
        raise ValueError("Reference lesion must be a closed nonzero-volume surface")
    # Convert both surfaces to RAS millimetres and translate by the same origin.
    lv=np.asarray(lung.vertices)*[-1,-1,1]
    tv=np.asarray(tumor.vertices)*[-1,-1,1]
    origin=(lv.min(axis=0)+lv.max(axis=0))/2
    lv=lv-origin
    tv=tv-origin
    center=(tv.min(axis=0)+tv.max(axis=0))/2
    # Fixed range includes all example observation/forecast volumes.
    # Derive the bound from the full fixture, not from a visible timepoint.
    extent=max(float(np.max(np.abs(lv))),float(np.max(np.abs(center)))+
               float(np.max(np.abs(tv-center)))*3)*1.08
    return AnatomyTemplate(lv,np.asarray(lung.faces),tv,np.asarray(tumor.faces),
                           center,abs(float(tumor.volume)),extent,
                           f"{TEMPLATE_PATIENT} · {study.get('study_date','')} · {TEMPLATE_SEG}")

SCENARIOS = ("Natural progression", "Treatment A", "Treatment B")
COLORS = ("#c85b64", "#2ca7a0", "#e6a14a")
HORIZONS = (0, 30, 60, 90)


@dataclass(frozen=True)
class Observation:
    day: int
    volume: float
    event: str
    treatment: str
    shape: tuple[float, float, float]
    lesion_id: str = "Primary tumor"


OBSERVATIONS = (
    Observation(0, 5.0, "Initial examination", "No treatment recorded", (1.0, .85, 1.15)),
    Observation(30, 6.2, "Follow-up examination", "No treatment recorded", (1.05, .86, 1.12)),
    Observation(60, 7.4, "Examination and Treatment A started", "Treatment A", (1.12, .85, 1.08)),
    Observation(90, 5.8, "First treatment follow-up", "Treatment A", (1.06, .82, 1.06)),
    Observation(120, 4.1, "Second treatment follow-up", "Treatment A", (1.0, .87, 1.02)),
    Observation(150, 3.2, "Third treatment follow-up", "Treatment A", (.94, .88, 1.0)),
)

LESIONS=("Primary tumor","Additional nodule")
NODULE_VOLUMES=(.8,1.05,1.35,1.12,.86,.65)


def lesion_observations(lesion_id):
    if lesion_id==LESIONS[0]:
        return OBSERVATIONS
    if lesion_id==LESIONS[1]:
        return tuple(replace(o,volume=volume,lesion_id=lesion_id)
                     for o,volume in zip(OBSERVATIONS,NODULE_VOLUMES))
    raise ValueError("Unknown synthetic lesion")


# Each row represents a fictional external model output published with that
# observation. Values are relative to that version's observed volume.
# Deliberately fixed examples, independent of any later observation.
OUTPUTS = (
    ((1,1.20,1.45,1.75),(1,.91,.80,.72),(1,.96,.90,.86)),
    ((1,1.22,1.48,1.80),(1,.90,.78,.70),(1,.95,.89,.86)),
    ((1,1.18,1.40,1.62),(1,.86,.73,.64),(1,.95,.87,.82)),
    ((1,1.14,1.30,1.52),(1,.84,.71,.63),(1,.94,.87,.83)),
    ((1,1.12,1.27,1.43),(1,.86,.75,.68),(1,.96,.90,.86)),
    ((1,1.11,1.22,1.36),(1,.90,.81,.74),(1,.97,.92,.89)),
)


def snapshot(version, arrived, lesion_id=LESIONS[0]):
    """Return only observations available at the selected version."""
    if not 0 <= version <= arrived < len(OBSERVATIONS):
        raise ValueError("Selected version has not arrived")
    return lesion_observations(lesion_id)[:version+1]


def forecast(version, arrived, lesion_id=LESIONS[0]):
    baseline = snapshot(version, arrived, lesion_id)[-1]
    return {name: tuple((baseline.day+h, round(baseline.volume*r, 4))
                        for h,r in zip(HORIZONS, ratios))
            for name,ratios in zip(SCENARIOS, OUTPUTS[version])}


def verification(version, arrived, scenario, lesion_id=LESIONS[0]):
    """Compare frozen forecasts with later observations that have arrived."""
    points = dict(forecast(version, arrived, lesion_id)[scenario])
    return tuple((o.day, points[o.day], o.volume, round(o.volume-points[o.day],4))
                 for o in lesion_observations(lesion_id)[version+1:arrived+1] if o.day in points)


@lru_cache(maxsize=1)
def _sphere():
    import trimesh
    mesh = trimesh.creation.icosphere(subdivisions=3)
    return np.asarray(mesh.vertices), np.asarray(mesh.faces), abs(float(mesh.volume))


def lesion_center(observation,template):
    center=template.lesion_center if template is not None else np.array([-44,8,24])
    if observation.lesion_id==LESIONS[1]:
        # A separate fictional focus, offset inferiorly in the same schematic lung.
        return center+np.array([0.,0.,-37.])
    return center


def lesion_mesh(observation, volume=None, template=None):
    """Encode the invented volume using the reference surface or a fallback ellipsoid."""
    volume = observation.volume if volume is None else volume
    if not np.isfinite(volume) or volume <= 0:
        raise ValueError("Positive finite lesion volume required")
    if template is not None:
        local=template.lesion_vertices-template.lesion_center
        faces=template.lesion_faces
        shape=np.asarray(observation.shape)/np.asarray(OBSERVATIONS[0].shape)
        center=lesion_center(observation,template)
    else:
        local,faces,_ = _sphere()
        shape=np.asarray(observation.shape)
        center=lesion_center(observation,template)

    # Synthetic display deformation: several smooth directional lobes expand
    # or contract by different amounts. No inference about tissue or spread.
    local=local*shape
    norms=np.linalg.norm(local,axis=1)
    directions=np.divide(local,norms[:,None],out=np.zeros_like(local),where=norms[:,None]>0)
    axes=np.array([[.8,.4,.45],[-.5,.75,.4],[.1,-.6,.8]])
    axes=axes/np.linalg.norm(axes,axis=1)[:,None]
    lobes=((directions @ axes.T+1)/2)**5
    pattern=lobes @ np.array([1.0,.8,.65])
    phase=observation.day/OBSERVATIONS[-1].day
    relative=np.log(volume/observation.volume)
    amplitude=.36*phase + .55*np.tanh(relative)
    radial=1+amplitude*(pattern-pattern.mean())
    deformed=local*radial[:,None]

    # Normalize the actual closed triangle surface volume, so distributed
    # changes never alter the volume specified by the synthetic fixture.
    triangles=deformed[faces]
    mesh_volume=abs(float(np.einsum("ij,ij->i",triangles[:,0],
                        np.cross(triangles[:,1],triangles[:,2])).sum()/6))
    if not np.isfinite(mesh_volume) or mesh_volume<=0:
        raise ValueError("Invalid deformed lesion volume")
    scale=np.cbrt(volume*1000/mesh_volume)
    return deformed*scale+center,faces


def _trace(v,f,color,name,opacity):
    return go.Mesh3d(x=v[:,0],y=v[:,1],z=v[:,2],i=f[:,0],j=f[:,1],k=f[:,2],
                    color=color,opacity=opacity,name=name,showlegend=False,
                    hovertemplate=name+"<extra></extra>")


def _anatomy(fig, col, observation, volume=None, color="#e6a14a",template=None,show_other=False):
    if template is not None:
        fig.add_trace(_trace(template.lung_vertices,template.lung_faces,"#6195a7","Reference lung anatomy",.20),row=1,col=col)
        extent=template.extent
    else:
        v,f,_ = _sphere()
        for x in (-48,48):
            lungs = v*np.array([42,34,83])+np.array([x,0,0])
            fig.add_trace(_trace(lungs,f,"#6195a7","Schematic lung",.14),row=1,col=col)
        extent=100
    vertices, faces = lesion_mesh(observation,volume,template)
    actual = observation.volume if volume is None else volume
    fig.add_trace(_trace(vertices,faces,color,f"{observation.lesion_id} · {actual:.2f} cm³",.94),row=1,col=col)
    if show_other:
        other_id=LESIONS[1] if observation.lesion_id==LESIONS[0] else LESIONS[0]
        other=next(o for o in lesion_observations(other_id) if o.day==observation.day)
        ov,of=lesion_mesh(other,None,template)
        fig.add_trace(_trace(ov,of,"#91a1ac",f"{other_id} · observed baseline · {other.volume:.2f} cm³",.35),row=1,col=col)
    fig.update_scenes(xaxis=dict(title="R (mm)",range=[-extent,extent]),
                      yaxis=dict(title="A (mm)",range=[-extent,extent]),
                      zaxis=dict(title="S (mm)",range=[-extent,extent]),
                      aspectmode="cube", camera=dict(eye=dict(x=1.35,y=1.5,z=.8)),
                      row=1,col=col)


def anatomy_figure(items,template=None,show_other=False):
    """Each item: title, observed geometry, optional example volume, color."""
    fig=make_subplots(rows=1,cols=len(items),specs=[[{"type":"scene"}]*len(items)],
                      subplot_titles=[item[0] for item in items])
    for i,(_,observation,volume,color) in enumerate(items,1):
        _anatomy(fig,i,observation,volume,color,template,show_other)
    fig.update_layout(height=375,margin=dict(l=0,r=0,t=35,b=0),uirevision="demo-anatomy")
    return fig


def _local_lesion(observation,volume,template):
    vertices,faces=lesion_mesh(observation,volume,template)
    center=lesion_center(observation,template)
    return vertices-center,faces


@lru_cache(maxsize=3)
def _lesion_extent(template_root=None):
    """Fixed lesion-local scale for all observations and forecast scenarios."""
    template=load_anatomy_template(template_root) if template_root else None
    extent=max(float(np.max(np.abs(_local_lesion(obs,volume,template)[0])))
               for lesion_id in LESIONS for i,obs in enumerate(lesion_observations(lesion_id))
               for volume in [obs.volume,*(v for points in forecast(i,i,lesion_id).values() for _,v in points)])
    return max(5.,float(np.ceil(extent*1.12/5)*5))


def _reference_outline(vertices,faces):
    edges=np.unique(np.sort(np.concatenate([faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]]),axis=1),axis=0)
    segments=np.full((len(edges),3,3),np.nan)
    segments[:,:2,:]=vertices[edges]
    xyz=segments.reshape(-1,3)
    return go.Scatter3d(x=xyz[:,0],y=xyz[:,1],z=xyz[:,2],mode="lines",
                        line=dict(color="#8eacc4",width=2),name="Reference surface",
                        hoverinfo="skip",showlegend=False)


def lesion_figure(items,template=None,reference=None,extent=None):
    """Lesion-local close-ups with one physical scale and optional reference outline."""
    cols=min(3,len(items))
    rows=(len(items)+cols-1)//cols
    specs=[[{"type":"scene"} if r*cols+c<len(items) else None for c in range(cols)] for r in range(rows)]
    titles=[f"{title}<br>{obs.volume if volume is None else volume:.2f} cm³"
            for title,obs,volume,_ in items]
    fig=make_subplots(rows=rows,cols=cols,specs=specs,subplot_titles=titles,
                      horizontal_spacing=.04,vertical_spacing=.10 if rows>1 else .05)
    if extent is None:
        extent=_lesion_extent(str(ASSETS) if template is not None else None)
    if reference is not None:
        rv,rf=_local_lesion(reference,None,template)
    for i,(_,obs,volume,color) in enumerate(items):
        row,col=divmod(i,cols)
        vertices,faces=_local_lesion(obs,volume,template)
        fig.add_trace(_trace(vertices,faces,color,"Example lesion",.9),row=row+1,col=col+1)
        if reference is not None:
            fig.add_trace(_reference_outline(rv,rf),row=row+1,col=col+1)
        axes=[dict(title=axis,range=[-extent,extent],showbackground=False)
              for axis in ("R (mm)","A (mm)","S (mm)")]
        fig.update_scenes(xaxis=axes[0],yaxis=axes[1],zaxis=axes[2],
                          aspectmode="cube",camera=dict(eye=dict(x=1.35,y=1.5,z=.8)),
                          row=row+1,col=col+1)
    fig.update_layout(height=350*rows,margin=dict(l=0,r=0,t=65,b=0),uirevision="demo-lesion-closeup")
    return fig



def example_bounds(points,baseline,spread):
    """Illustrative widths in fraction of baseline; no statistical coverage."""
    widths=np.asarray({"Narrow spread":(0,.04,.07,.10),"Wide spread":(0,.10,.18,.27)}[spread])*baseline
    values=np.asarray([v for _,v in points])
    return np.maximum(0,values-widths),values+widths


def trajectory_figure(version,arrived,show_later=False,selected_day=None,include_forecasts=True,chosen=None,spread=None,lesion_id=LESIONS[0]):
    observed=snapshot(version,arrived,lesion_id)
    fig=go.Figure()
    fig.add_trace(go.Scatter(x=[o.day for o in observed],y=[o.volume for o in observed],
                             name="Synthetic observations",mode="lines+markers",
                             line=dict(color="#8eacc4",width=3)))
    for (name,points),color in zip(forecast(version,arrived,lesion_id).items() if include_forecasts else (),COLORS):
        if chosen is not None and name not in chosen:
            continue
        if spread:
            lower,upper=example_bounds(points,observed[-1].volume,spread)
            fill=f"rgba({int(color[1:3],16)},{int(color[3:5],16)},{int(color[5:7],16)},.20)"
            fig.add_trace(go.Scatter(x=[p[0] for p in points],y=lower,mode="lines",line=dict(color=color,width=1),showlegend=False,legendgroup=name))
            fig.add_trace(go.Scatter(x=[p[0] for p in points],y=upper,mode="lines",line=dict(color=color,width=1),fill="tonexty",fillcolor=fill,showlegend=False,legendgroup=name))
        fig.add_trace(go.Scatter(x=[p[0] for p in points],y=[p[1] for p in points],name=name,
                                 mode="lines+markers",line=dict(color=color,dash="dash")))
    if show_later and arrived>version:
        later=lesion_observations(lesion_id)[version+1:arrived+1]
        fig.add_trace(go.Scatter(x=[o.day for o in later],y=[o.volume for o in later],
                                 name="Later received observations",mode="markers",
                                 marker=dict(color="#e6a14a",symbol="diamond",size=10)))
    fig.add_vline(x=observed[-1].day,line_color="#8eacc4",line_dash="dot")
    if selected_day is not None and selected_day!=observed[-1].day:
        fig.add_vline(x=selected_day,line_color="#cf4555",line_dash="dot")
    fig.update_layout(height=350,margin=dict(l=10,r=10,t=35,b=30),
                      xaxis_title="Day from initial examination",yaxis_title="Example lesion volume (cm³)",
                      legend=dict(orientation="h"),uirevision=f"demo-trajectory-{version}-{lesion_id}")
    return fig


def _advance():
    import streamlit as st
    arrived=min(st.session_state["demo-arrived"]+1,len(OBSERVATIONS)-1)
    st.session_state["demo-arrived"]=arrived
    st.session_state["demo-version"]=arrived


def _reset():
    import streamlit as st
    st.session_state["demo-arrived"]=0
    st.session_state["demo-version"]=0


def render_demo_spatial(current,version,template):
    import streamlit as st
    import trimesh
    from vht_prediction_geometry import (spatial_field_figure,spatial_prediction,spatial_prediction_sd,
                                         mesh_section_segments,mesh_section_mask)
    st.caption("Invented local burden and uncertainty fields on the selected version's synthetic lesion; no spatial model is executed.")
    vertices,faces=_local_lesion(current,None,template)
    scale=float(np.max(np.abs(vertices)))
    vertices=vertices/scale
    mesh=trimesh.Trimesh(vertices=vertices,faces=faces,process=False)
    geometry={"vertices":vertices,"faces":faces,"section_mesh":mesh}
    chart,controls=st.columns([3,1])
    with controls,st.container(border=True):
        pattern=st.selectbox("Illustrative pattern",["Localized","Distributed"],key="demo-spatial-pattern")
        uncertainty=st.checkbox("Show uncertainty",key="demo-spatial-uncertainty")
        cursor=tuple(st.slider(f"{axis} position",-1.,1.,0.,.05,key=f"demo-spatial-{axis}") for axis in "XYZ")
        show=st.checkbox("Show section contours and crosshairs",value=True,key="demo-spatial-contours")
        x,y,z=cursor
        if mesh_section_mask(mesh_section_segments(geometry,2,z),x,y,0,1):
            st.metric("Example burden at cursor",f"{float(spatial_prediction(x,y,z,pattern)):.1f}%")
            st.metric("Example standard deviation",f"{float(spatial_prediction_sd(x,y,z,pattern)):.1f} pp")
        else:
            st.caption("Cursor is outside the displayed lesion.")
        st.caption("Shared scale: 0–20 pp SD." if uncertainty else "Shared scale: 0–100% burden.")
    with chart,st.container(border=True):
        st.markdown("**Linked 3D surface and cross-sectional heatmaps**")
        fig=spatial_field_figure(pattern,cursor,show,geometry,mesh_sections=True,uncertainty=uncertainty)
        fig.data[0].name="Synthetic replay geometry · invented field"
        st.plotly_chart(fig,width="stretch",key="demo-spatial-chart")
        st.caption(f"Normalized coordinates · 1 display unit = {scale:.2f} mm · observation day {current.day}.")

@lru_cache(maxsize=2)
def load_reference_study(root):
    """Resolve the existing real reference annotation for the standard viewers."""
    root=Path(root).resolve()
    manifest=json.loads((root/"imaging_manifest.json").read_text(encoding="utf-8"))
    study=next((dict(s) for s in manifest["studies"] if s["patient_id"]==TEMPLATE_PATIENT
                and s["seg_sop_uid"]==TEMPLATE_SEG),None)
    if study is None or manifest.get("schema_version")!=1:
        raise ValueError("Reference annotation not present in the imaging manifest")
    if study.get("source_coordinate_system")!="LPS" or study.get("units")!="mm":
        raise ValueError("Unexpected coordinate system")
    for field in ("lung_mesh","tumour_mesh","source_seg"):
        path=(root/study[field]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Reference asset path outside Visuals")
        if hashlib.sha256(path.read_bytes()).hexdigest()!=study["sha256"][path.name]:
            raise ValueError(f"Reference asset hash mismatch: {path.name}")
        study[field]=str(path)
    return study


def _open_reference_imaging():
    import streamlit as st
    st.session_state["demo-page"]="Imaging"
    st.session_state["demo-imaging-view"]="Inspect imaging"
    st.session_state["demo-region"]="Lungs"


def _select_demo_region():
    import streamlit as st
    from vht_body import REGIONS
    selection=st.session_state.get("demo-body-map",{})
    points=selection.get("selection",{}).get("points",[])
    region=points[-1].get("customdata") if points else None
    if isinstance(region,str) and region in REGIONS:
        st.session_state["demo-page"]="Imaging"
        st.session_state["demo-region"]=region
        st.session_state["demo-imaging-view"]="Inspect imaging"


def render_reference_imaging():
    """Use exactly the normal patient's 3D, source scan, fusion and linked viewers."""
    import streamlit as st
    from vht_workspace import render_imaging_inspection
    st.info("Reference examination from TCGA-50-6590. Real CT/PET scans and original annotations are unchanged at every synthetic twin version. Open Fictional lesion comparison for the evolving example.")
    try:
        study=load_reference_study(str(ASSETS))
    except (OSError,ValueError,KeyError) as exc:
        st.warning(f"Reference imaging unavailable: {exc}")
        return
    studies=[study]
    scope="demo-reference-6590"
    scan_root=ASSETS/"data/dicom_source_scans"
    st.selectbox("Imaging study",[f"{study.get('study_date','Unknown date')} · {study.get('series_description','Annotation')}"],key="demo-reference-study")
    render_imaging_inspection(study,studies,scan_root,scope)


def render_demo():
    import streamlit as st
    from vht_body import body_figure, REGIONS
    from vht_dynamic_clinical import render_profile, render_clinical_records, render_survival, render_site_risk, clinical_history

    st.session_state.setdefault("demo-arrived",0)
    st.session_state.setdefault("demo-version",st.session_state["demo-arrived"])
    arrived=st.session_state["demo-arrived"]
    with st.sidebar:
        st.markdown("**Synthetic patient · VHT-DEMO-001**")
        st.caption("Simulated lung cancer case · fictional clinical data")
        st.progress((arrived+1)/len(OBSERVATIONS),text=f"{arrived+1} / {len(OBSERVATIONS)} observations received")
        st.button("Receive next observation",on_click=_advance,disabled=arrived==len(OBSERVATIONS)-1,
                  type="primary",width="stretch")
        st.button("Reset demonstration",on_click=_reset,width="stretch")
        version=st.selectbox("Inspect twin version",range(arrived+1),
                             format_func=lambda i:f"v{i+1} · Day {OBSERVATIONS[i].day}",
                             key="demo-version")
        st.caption(f"Latest received: day {OBSERVATIONS[arrived].day} · v{arrived+1}")
    observations=snapshot(version,arrived)
    current=observations[-1]
    from vht_workspace import render_navigation,availability_panel,anatomical_overview
    tabs=render_navigation("demo-page")
    st.subheader("Dynamic virtual human twin")
    st.warning("Synthetic replay: all observations, treatment events and model outputs are invented. No clinical prediction model is executed.")
    try:
        template=load_anatomy_template(str(ASSETS))
        st.caption(f"Anatomical template: {TEMPLATE_PATIENT} · real lung and tumor annotation surfaces from one reference examination. The evolving volumes below belong to the fictional case. Its lung geometry stays fixed.")
    except (OSError,ValueError,KeyError) as exc:
        template=None
        st.info(f"Reference anatomy unavailable; displaying schematic fallback. {exc}")
    version_label="Current" if version==arrived else "Historical"
    if version!=arrived:
        st.info(f"Viewing historical version v{version+1}. Latest received version is v{arrived+1}.")
    st.caption(f"{version_label} twin · v{version+1} · day {current.day} · fictional primary tumor {current.volume:.2f} cm³ · {current.treatment}")
    if tabs=="Overview":
        st.subheader("Patient overview")
        availability_panel([("Clinical records",f"{len(observations)} source records"),
                            ("Thoracic imaging","1 reference annotation set" if template else "Reference unavailable"),
                            ("Clinical timeline",f"{len(observations)} dated entries"),
                            ("Survival model","Illustrative output")])
        anatomy_col,clinical_col=st.columns([1,1.65],gap="medium")
        with anatomy_col:
            anatomical_overview(int(template is not None),"One fixed real reference examination" if template else "Reference anatomy unavailable",
                                "demo-body-map",_select_demo_region,_open_reference_imaging)
        with clinical_col:
            render_profile(version)
    elif tabs=="Imaging":
        st.subheader("Imaging workspace")
        region=st.selectbox("Region",list(REGIONS),index=list(REGIONS).index("Lungs"),key="demo-region")
        if region!="Lungs":
            st.info(f"{region} is outside the current lung-cancer prototype scope.")
            return
        st.caption("1 reference annotation set · synthetic longitudinal lesion observations available.")
        imaging_view=st.radio("Imaging view",["Inspect imaging","Fictional lesion comparison"],horizontal=True,key="demo-imaging-view")
        if imaging_view=="Inspect imaging":
            render_reference_imaging()
            return
        st.caption("Synthetic observation comparison · geometry changes do not represent new CT/PET acquisitions.")
        with st.container(border=True):
            lesion_id=st.selectbox("Lesion",LESIONS,key="demo-imaging-lesion")
            observations=snapshot(version,arrived,lesion_id)
            current=observations[-1]
            display=st.radio("Anatomy display",["Lungs and lesion","Isolated lesion"],horizontal=True,key="demo-image-display-v2")
            reference=st.selectbox("Compare against observation",range(version+1),
                                   format_func=lambda i:f"Day {observations[i].day}",key=f"demo-reference-{version}")
            prior=observations[reference]
            delta=(current.volume/prior.volume-1)*100
            st.markdown(f"**Fictional volume change: {delta:+.1f}%** · {prior.volume:.2f} → {current.volume:.2f} cm³")
            items=[(f"Reference · day {prior.day}",prior,None,"#8eacc4"),
                   (f"{version_label} · day {current.day}",current,None,"#e6a14a")]
            if display=="Isolated lesion":
                mode=st.radio("Comparison layout",["Side by side","Overlay","Observation history"],
                              horizontal=True,key="demo-lesion-layout")
                extent=_lesion_extent(str(ASSETS) if template is not None else None)
                if mode=="Overlay":
                    fig=lesion_figure([items[-1]],template,reference=prior,extent=extent)
                    st.caption(f"Blue outline: reference day {prior.day} · Orange surface: {version_label.lower()} day {current.day}.")
                elif mode=="Observation history":
                    fig=lesion_figure([(f"Day {o.day}",o,None,"#e6a14a" if o==current else "#8eacc4")
                                       for o in observations],template,extent=extent)
                else:
                    fig=lesion_figure(items,template,extent=extent)
                st.plotly_chart(fig,width="stretch",key=f"demo-lesion-{mode}")
                st.caption("Lesion-centered views use a common fixed millimetre scale across observations and forecast scenarios.")
            else:
                st.plotly_chart(anatomy_figure(items,template,show_other=True),width="stretch",key="demo-compare-anatomy")
                st.caption("Geometry uses a common fixed physical scale and location. The other lesion is shown in gray for context.")
            st.caption("The closed lesion surface matches the invented volume; uneven expansion and shrinkage are illustrative.")
        with st.container(border=True):
            st.markdown("**Observed lesion progression**")
            st.plotly_chart(trajectory_figure(version,arrived,include_forecasts=False,lesion_id=lesion_id),width="stretch",key="demo-imaging-curve")
            st.dataframe([{"Day":o.day,"Example volume (cm³)":o.volume,
                           "Change from reference (%)":round((o.volume/prior.volume-1)*100,1)}
                          for o in observations],hide_index=True,width="stretch")
    elif tabs=="Timeline":
        clinical=clinical_history(version)
        st.dataframe([{"Day":o.day,"Event":o.event,"Recorded treatment":o.treatment,
                       "Primary tumor (cm³)":o.volume,"Additional nodule (cm³)":NODULE_VOLUMES[i],"Source":r.center,"Clinical assessment":r.event}
                      for i,(o,r) in enumerate(zip(observations,clinical))],
                     hide_index=True,width="stretch")
        st.plotly_chart(trajectory_figure(version,arrived,include_forecasts=False),width="stretch",key="demo-timeline")
    elif tabs=="Clinical records":
        render_clinical_records(version)
    elif tabs=="Predictions":
        from vht_workspace import render_prediction_selector
        st.subheader("Prediction visualization")
        output=render_prediction_selector("demo-output-type-v3",synthetic=True)
        if output=="Illustrative survival":
            render_survival(version)
            return
        if output=="Illustrative spatial field":
            lesion_id=st.selectbox("Lesion",LESIONS,key="demo-spatial-lesion")
            render_demo_spatial(snapshot(version,arrived,lesion_id)[-1],version,template)
            return
        if output=="Illustrative metastatic progression":
            render_site_risk(version)
            return
        st.caption("Example outputs are frozen at the selected twin version. Future volumes and uneven shape changes are hypothetical.")
        lesion_id=st.selectbox("Baseline lesion annotation",LESIONS,key="demo-progression-lesion")
        current=snapshot(version,arrived,lesion_id)[-1]
        st.caption(f"Selected lesion: {lesion_id} · observed volume {current.volume:.2f} cm³. All lesions and scenario changes are synthetic.")
        left,right=st.columns([1,3],gap="medium")
        with left, st.container(border=True):
            chosen=st.multiselect("Scenarios",SCENARIOS,default=list(SCENARIOS),key="demo-chosen-scenarios")
            horizon=st.select_slider("Days after selected observation",HORIZONS,value=30,key=f"demo-horizon-{version}")
            uncertainty=st.checkbox("Show example uncertainty bands",key="demo-treatment-uncertainty")
            spread=st.radio("Example interval width",["Narrow spread","Wide spread"],key="demo-treatment-spread") if uncertainty else None
            show_later=st.checkbox("Compare with later received observations",value=False,disabled=arrived==version,key=f"demo-later-{version}")
        if not chosen:
            st.info("Select at least one scenario.")
            return
        day=current.day+horizon
        outputs=forecast(version,arrived,lesion_id)
        with right, st.container(border=True):
            st.plotly_chart(trajectory_figure(version,arrived,show_later,day,chosen=chosen,spread=spread,lesion_id=lesion_id),width="stretch",key="demo-forecast")
            rows=[]
            for name in chosen:
                points=outputs[name]
                row={"Scenario":name,"Example volume (cm³)":dict(points)[day],
                     "Change from baseline (%)":round((dict(points)[day]/current.volume-1)*100,1)}
                if spread:
                    lower,upper=example_bounds(points,current.volume,spread)
                    i=HORIZONS.index(horizon)
                    row["Example range (cm³)"]=f"{lower[i]:.2f}–{upper[i]:.2f}"
                rows.append(row)
            st.dataframe(rows,hide_index=True,width="stretch")
            if spread:
                st.caption("Illustrative spread only; no confidence or prediction coverage assigned.")
        display=st.radio("Scenario geometry",["Lungs and lesion","Isolated lesion"],horizontal=True,key="demo-prediction-display-v2")
        items=[(f"{name} · day {day}",current,dict(outputs[name])[day],color)
               for name,color in zip(SCENARIOS,COLORS) if name in chosen]
        if display=="Isolated lesion":
            baseline=st.checkbox("Show observation baseline outline",value=True,key="demo-prediction-outline")
            fig=lesion_figure(items,template,reference=current if baseline else None,
                              extent=_lesion_extent(str(ASSETS) if template is not None else None))
        else:
            fig=anatomy_figure(items,template,show_other=True)
            st.caption("Gray lesion: other lesion at the observed baseline, not a forecast.")
        st.plotly_chart(fig,width="stretch",key=f"demo-scenario-{display}")
        if show_later:
            st.markdown("**Frozen forecast compared with later observations**")
            scenario=st.selectbox("Scenario to evaluate",SCENARIOS,index=1,key="demo-eval-scenario")
            rows=verification(version,arrived,scenario,lesion_id)
            if rows:
                st.dataframe([{"Day":d,"Frozen example forecast (cm³)":p,"Later observation (cm³)":o,
                               "Observed minus forecast (cm³)":e} for d,p,o,e in rows],hide_index=True,width="stretch")
            else:
                st.info("No later observation matches a forecast horizon.")
    else:
        st.markdown("**Version history**")
        st.dataframe([{"Version":f"v{i+1}","Observation day":o.day,"Event":o.event,
                       "Example model output version":f"DEMO-FORECAST-v{i+1}",
                       "Clinical source":clinical_history(i)[-1].center,
                       "Status":"Selected" if i==version else "Received"}
                      for i,o in enumerate(OBSERVATIONS[:arrived+1])],hide_index=True,width="stretch")
        st.json({"patient_id":PATIENT_ID,"selected_version":version+1,"latest_received_version":arrived+1,
                 "source":"Built-in synthetic replay fixture","anatomical_template":template.source if template else "Schematic fallback",
                 "observation_day":current.day,
                 "forecast_id":f"DEMO-FORECAST-v{version+1}","model_executed":False,
                 "lesions":list(LESIONS),"additional_nodule":"Fictional shape derived from reference surface, relocated; no actual annotation",
                 "storage":"Session-only replay; no clinical lakehouse publication"})
