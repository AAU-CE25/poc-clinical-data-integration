"""Standalone research dashboard. Launch with python -m streamlit run vht_app.py."""
from pathlib import Path
import os

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
import streamlit.components.v1 as components

from vht_data_source import IsolatedLakehouseDataSource
from vht_imaging import study_description, read_surface
from vht_anatomy_viewer import ROLES, available_roles, viewer_html, inspect_role, clear_viewer_cache
from vht_body import body_figure, REGIONS
from vht_timeline import timeline_figure, COLORS
from vht_scan_viewer import render_scan_viewer, index_source_scans, load_scan_study
from vht_fusion_viewer import find_fusion_pairs, render_fusion_viewer
from vht_linked_viewer import (render_linked_viewer, render_imaging_inventory, mpr_panel_header,
                               source_headers, lesion_catalog, sample_component)

ASSETS = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("VHT_LAKEHOUSE_ROOT", ASSETS.parent / "database/data/lakehouse_pilot"))

st.set_page_config(page_title="Virtual Human Twin | Research Prototype", layout="wide")
st.markdown("""
<style>
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
    padding-top: 0.25rem !important;
    padding-bottom: 0.75rem !important;
}
[data-testid="stSidebar"] [data-testid="stSidebarContent"] {
    padding-top: 0 !important;
}
</style>
""", unsafe_allow_html=True)

@st.cache_data(show_spinner=False)
def publication_index(root, assets):
    return IsolatedLakehouseDataSource(root, assets).publications()

@st.cache_data(show_spinner=False, max_entries=16)
def patient_view(root, assets, patient_id, publication_id):
    return IsolatedLakehouseDataSource(root, assets).patient(patient_id, publication_id)


def render_source_value(item):
    """Display original summary values and their missingness/conflict notes."""
    with st.container(border=True):
        st.caption(item["label"])
        st.write(item["value"])
        if item.get("note"):
            st.caption(item["note"])


def render_availability(patient):
    if patient.simulated:
        model = "Withheld (simulated publication)"
    elif patient.cohort_id != "TCGA-LUAD":
        model = "Outside model cohort"
    else:
        model = "Cohort supported; check published output"
    count = patient.summary["clinical_record_count"]
    dated = len(patient.timeline["events"])
    undated = len(patient.timeline["undated_records"])
    values = [
        ("Clinical records", f"{count:,} source records"),
        ("Thoracic imaging", f"{len(patient.studies)} / {patient.annotation_count} verified sets"),
        ("Clinical timeline", f"{dated:,} dated entries · {undated:,} records without offsets"),
        ("Survival model", model),
    ]
    cells = "".join(
        f'<div style="min-width:0"><div style="font-size:.72rem;opacity:.72">{label}</div>'
        f'<div style="font-size:.85rem;font-weight:600;line-height:1.35">{value}</div></div>'
        for label, value in values
    )
    st.markdown(
        '<div style="border:1px solid rgba(128,128,128,.25);border-radius:8px;padding:.65rem .8rem">'
        '<div style="font-size:.76rem;font-weight:650;margin-bottom:.35rem">Data availability</div>'
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:.5rem 1rem">'
        + cells + '</div></div>', unsafe_allow_html=True)


def render_clinical_records(patient, bid):
    st.subheader("Clinical source records")
    st.caption("Unreconciled source records from the selected publication. Source offsets retain their original meaning.")
    records = getattr(patient, "clinical_records", [])
    if not records:
        if patient.summary["clinical_record_count"]:
            st.markdown(patient.clinical_records_html, unsafe_allow_html=True)
        else:
            st.info("No clinical source records published for this selection.")
        return
    kinds = sorted({r["kind"] for r in records})
    counts = {kind: sum(r["kind"] == kind for r in records) for kind in kinds}
    c1, c2 = st.columns([1, 2])
    with c1:
        chosen_kind = st.selectbox("Record category", ["All", *kinds],
                                   format_func=lambda k: f"{k.replace('_', ' ').capitalize()} ({counts[k]})" if k != "All" else f"All ({len(records)})",
                                   key=f"clinical-kind-{bid}")
    with c2:
        search = st.text_input("Search source fields or recorded values", key=f"clinical-search-{bid}").strip().casefold()
    missing_only = st.checkbox("Only missing source values", key=f"clinical-missing-{bid}")

    def visible_cells(record):
        return [cell for cell in record["cells"]
                if (not missing_only or cell["missing"])
                and (not search or any(search in str(value).casefold()
                                       for name, value in cell.items() if name != "missing"))]

    matches = [(i, r, visible_cells(r)) for i, r in enumerate(records)
               if chosen_kind == "All" or r["kind"] == chosen_kind]
    if search or missing_only:
        matches = [(i, r, cells) for i, r, cells in matches if cells]
    st.caption(f"{len(matches)} matching source records · {sum(len(cells) for _,_,cells in matches)} matching source fields")
    if not matches:
        st.info("No source records match the selected filters.")
        return
    lookup = {i: (r, cells) for i,r,cells in matches}
    record_id = st.selectbox("Inspect source record", list(lookup),
                             format_func=lambda i: f"{lookup[i][0]['kind'].capitalize()} · {lookup[i][0]['context']} · record {i+1}",
                             key=f"clinical-record-{bid}")
    record, cells = lookup[record_id]
    with st.container(border=True):
        st.markdown(f"**{record['kind'].capitalize()} · {record['context']}**")
        st.caption(f"Source record: {record['source_record_id']} · Time reference: {record['time_origin'] or 'Not recorded'}")
        if cells:
            st.dataframe([{k:v for k,v in cell.items() if k != "missing"} for cell in cells],
                         hide_index=True, width="stretch")
        else:
            st.caption("No source fields recorded.")
    with st.expander("Full source records and provenance"):
        st.markdown(patient.clinical_records_html, unsafe_allow_html=True)


def render_prediction_output(p, patient, bid, version):
    """Visualize published samples and provenance; do not run or modify the model."""
    model = p["model"]
    status = p["status"]
    mode = p["mode"]
    with st.container(border=True):
        a,b,c = st.columns(3)
        a.caption("Published model")
        a.markdown(f"**{model['name']}**")
        b.caption("Output version")
        b.write(version)
        c.caption("Prediction context")
        if status == "unavailable":
            c.write("Unavailable")
        elif mode == "out_of_fold":
            c.write(f"Held-out prediction · fold {p['outer_fold']}")
        else:
            c.write("Inference for patient excluded from training")
    if status == "unavailable":
        st.info(f"Published output unavailable: {p['reason']}")
    else:
        curve = p["survival_curve"]
        days, probabilities = curve["days"], curve["probabilities"]
        samples = dict(zip(days, probabilities))
        st.caption("Estimated overall survival from recorded diagnosis. The displayed curve contains published samples.")
        for col, horizon in zip(st.columns(len(p["horizons"])), p["horizons"]):
            with col:
                with st.container(border=True):
                    st.caption(f"{horizon['day']}-day horizon")
                    st.metric("Estimated survival", f"{horizon['probability']:.1%}")
        chart_col, controls_col = st.columns([3, 1], gap="medium")
        with controls_col:
            with st.container(border=True):
                st.markdown("**Explore prediction horizon**")
                default = p["horizons"][0]["day"] if p["horizons"] else days[0]
                day = st.select_slider("Days from recorded diagnosis", options=days,
                                       value=default, key=f"survival-day-{bid}-{version}")
                st.metric("Estimated survival", f"{samples[day]:.1%}")
                st.caption("Value at a published sample. Between-sample values are not calculated.")
                st.caption(f"Published range: {days[0]}–{days[-1]} days")
        with chart_col:
            with st.container(border=True):
                st.markdown("**Published survival curve**")
                fig = go.Figure(go.Scatter(
                    x=days, y=probabilities, mode="lines",
                    line=dict(color="#2ca7a0", width=3, shape="hv"),
                    name="Published survival samples",
                    hovertemplate="Day %{x}<br>Estimated survival: %{y:.1%}<extra></extra>",
                ))
                fig.add_trace(go.Scatter(
                    x=[h["day"] for h in p["horizons"]],
                    y=[h["probability"] for h in p["horizons"]],
                    mode="markers", marker=dict(color="#2ca7a0", size=9, line=dict(color="#fff", width=1)),
                    name="Published horizons",
                    hovertemplate="Day %{x}<br>Estimated survival: %{y:.1%}<extra></extra>",
                ))
                fig.add_vline(x=day, line_color="#cf4555", line_dash="dot")
                fig.add_trace(go.Scatter(x=[day], y=[samples[day]], mode="markers",
                    marker=dict(color="#cf4555", size=12, line=dict(color="#fff", width=1)),
                    name="Selected sample",
                    hovertemplate="Selected day %{x}<br>Estimated survival: %{y:.1%}<extra></extra>"))
                fig.update_layout(height=390, margin=dict(l=12, r=15, t=15, b=35),
                    xaxis=dict(title="Days from recorded diagnosis", range=[days[0], days[-1]]),
                    yaxis=dict(title="Estimated overall survival", range=[0, 1.03], tickformat=".0%"),
                    legend=dict(orientation="h", x=0, y=1.08), hovermode="closest",
                    uirevision=f"survival-{bid}-{version}")
                st.plotly_chart(fig, width="stretch", key=f"curve-{bid}-{version}")
        st.caption("The step line connects the published samples; exact event-time changes between samples are not supplied.")
    with st.expander("Input data and prediction provenance"):
        st.caption("Values from the model's separate clinical snapshot, not the selected clinical publication.")
        features = p.get("features", {})
        st.dataframe([{"Published input": key, "Recorded value": "Missing" if value is None else str(value)}
                      for key,value in features.items()], hide_index=True, width="stretch")
        st.caption(f"Training cohort: {model.get('training_cohort', 'Not supplied')}")
        st.caption(f"Input source: {p.get('input_snapshot', {}).get('kind', 'Not supplied')}")
        st.caption(f"Viewed publication: {patient.publication_id}")
        with st.expander("Complete published metadata"):
            st.json({k:v for k,v in p.items() if k != "survival_curve"})
    st.caption("Retrospective research output linked by patient identity. The selected clinical publication, follow-up records and 3D surfaces do not recalculate this prediction. No individual confidence interval is supplied; this is not a clinically validated prediction.")




def synthetic_burden_surface(index):
    """Illustrative shape whose enclosed volume is proportional to the index.

    This is a geometric visual encoding, not a tumor growth or response model.
    Coordinates are arbitrary and have no patient/anatomical registration.
    """
    theta, phi = np.meshgrid(np.linspace(0, 2*np.pi, 65), np.linspace(0, np.pi, 37))
    radius = 1 + .10*np.sin(3*theta)*np.sin(phi)**2 + .07*np.cos(5*phi)
    scale = (index/100.)**(1/3)
    return (scale * radius * np.sin(phi)*np.cos(theta),
            scale * .82 * radius * np.sin(phi)*np.sin(theta),
            scale * 1.14 * radius * np.cos(phi))


def treatment_spatial_figure(scenarios, chosen, sample, day, show_baseline):
    """Display equal-scale synthetic surfaces in side-by-side Plotly scenes."""
    n = len(chosen)
    fig = make_subplots(rows=1, cols=n, specs=[[{"type":"scene"}]*n],
                        subplot_titles=[f"{name} · day {day}" for name in chosen],
                        horizontal_spacing=.06 if n > 1 else 0)
    baseline = synthetic_burden_surface(100)
    for col,name in enumerate(chosen,1):
        scenario = scenarios[name]
        value = scenario["values"][sample]
        x,y,z = synthetic_burden_surface(value)
        fig.add_trace(go.Surface(x=x,y=y,z=z, surfacecolor=np.zeros_like(x),
            colorscale=[[0,scenario["color"]],[1,scenario["color"]]], showscale=False,
            opacity=.92, name="Illustrative current shape",
            lighting=dict(ambient=.7,diffuse=.8,specular=.18,roughness=.7),
            hovertemplate=f"{name}<br>Day {day}<br>Illustrative index: {value}<extra></extra>"),
            row=1,col=col)
        if show_baseline:
            bx,by,bz = baseline
            # Draw longitude/latitude lines, leaving the interior visible.
            lines = []
            for i in range(4,bx.shape[0]-1,5):
                lines.append((bx[i,:],by[i,:],bz[i,:]))
            for j in range(0,bx.shape[1]-1,8):
                lines.append((bx[:,j],by[:,j],bz[:,j]))
            # Combine the wireframe into one trace per scene.
            coords = [[],[],[]]
            for line in lines:
                for target,axis in zip(coords,line):
                    target.extend(axis.tolist()+[None])
            fig.add_trace(go.Scatter3d(x=coords[0],y=coords[1],z=coords[2], mode="lines",
                line=dict(color="#aab4bf",width=2), opacity=.55,
                name="Synthetic baseline", legendgroup="baseline", showlegend=col==1,
                hoverinfo="skip"),row=1,col=col)
        axis = dict(range=[-1.6,1.6], visible=False)
        fig.update_scenes(xaxis=axis,yaxis=axis,zaxis=axis,
                          aspectmode="cube", camera=dict(eye=dict(x=1.45,y=1.45,z=.85)),
                          row=1,col=col)
    fig.update_layout(height=380,margin=dict(l=4,r=4,t=38,b=8),
        legend=dict(orientation="h",x=0,y=0), uirevision="synthetic-treatment-scenes")
    return fig


def render_treatment_response_demo(bid):
    """Illustrative visualization of hypothetical external model outputs."""
    st.warning("Synthetic visualization demonstration · not a patient-specific prediction. "
               "The values are invented for interface testing and are not linked to the selected patient, "
               "any real drug, dose, or treatment recommendation.")
    # Fixed illustrative output samples; no biological or pharmacological model is evaluated here.
    days = [0, 14, 28, 42, 56, 70, 84]
    scenarios = {
        "Scenario A": {"values": [100, 92, 83, 75, 70, 66, 64], "color": "#2ca7a0"},
        "Scenario B": {"values": [100, 96, 91, 87, 85, 86, 89], "color": "#e6a14a"},
    }
    st.caption("Example endpoint: remaining tumor burden (% of hypothetical baseline). 100% is the starting burden. Each series represents a "
               "hypothetical output supplied by an external treatment-response model.")
    chart, controls = st.columns([3, 1], gap="medium")
    with controls:
        with st.container(border=True):
            st.markdown("**Scenario comparison**")
            chosen = st.multiselect("Illustrative scenarios", list(scenarios), default=list(scenarios),
                                    key=f"treatment-scenarios-{bid}")
            day = st.select_slider("Time from scenario start (days)", options=days, value=42,
                                   key=f"treatment-day-{bid}")
            sample = days.index(day)
            show_uncertainty = st.checkbox("Show uncertainty bands",False,key=f"treatment-uncertainty-{bid}")
            spread = "Narrow spread"
            if show_uncertainty:
                spread = st.radio("Example interval width",["Narrow spread","Wide spread"],
                                  horizontal=True,key=f"treatment-spread-{bid}")
            for name in chosen:
                value = scenarios[name]["values"][sample]
                st.markdown(f":small[**{name} · day {day}**]")
                st.metric("Predicted burden", f"{value}% of baseline", delta=f"{value-100:+d}% from baseline",
                          delta_color="off")
                if show_uncertainty:
                    lower, upper = treatment_interval(scenarios[name],spread)
                    lo, hi = int(lower[sample]), int(upper[sample])
                    st.write(f"Example range: **{lo}–{hi}% of baseline**")
                    st.caption(f"±{hi-value} percentage points · total width {hi-lo} pp")
            st.caption("Changes are relative to the synthetic baseline, not clinical response categories.")
    with chart:
        with st.container(border=True):
            st.markdown("**Illustrative treatment-response trajectories**")
            fig = go.Figure()
            for name in chosen:
                scenario = scenarios[name]
                if show_uncertainty:
                    lower, upper = treatment_interval(scenario,spread)
                    color = scenario["color"]
                    fill = f"rgba({int(color[1:3],16)},{int(color[3:5],16)},{int(color[5:7],16)},.20)"
                    fig.add_trace(go.Scatter(x=days,y=lower,mode="lines",line=dict(color=color,width=1),
                        showlegend=False,legendgroup=name,hovertemplate="Lower example bound: %{y}%<extra></extra>"))
                    fig.add_trace(go.Scatter(x=days,y=upper,mode="lines",line=dict(color=color,width=1),
                        fill="tonexty",fillcolor=fill,showlegend=False,legendgroup=name,
                        hovertemplate="Upper example bound: %{y}%<extra></extra>"))
                fig.add_trace(go.Scatter(x=days, y=scenario["values"], mode="lines+markers",
                    name=name, legendgroup=name, line=dict(color=scenario["color"], width=3, dash="dash"),
                    hovertemplate="Day %{x}<br>Burden: %{y}% of baseline<extra></extra>"))
                fig.add_trace(go.Scatter(x=[day], y=[scenario["values"][sample]], mode="markers",
                    marker=dict(color=scenario["color"], size=12, line=dict(color="#fff", width=1)),
                    showlegend=False, hovertemplate="Selected day %{x}<br>Burden: %{y}% of baseline<extra></extra>"))
            fig.add_vline(x=day, line_color="#cf4555", line_dash="dot")
            fig.add_hline(y=100, line_dash="dot", line_color="#888")
            fig.update_layout(height=390, margin=dict(l=12,r=15,t=12,b=35),
                xaxis=dict(title="Days from hypothetical scenario start", range=[0,84]),
                yaxis=dict(title="Tumor burden (% of baseline)", range=[0,125 if show_uncertainty else 115], ticksuffix="%"),
                legend=dict(orientation="h",x=0,y=1.08), hovermode="closest")
            st.plotly_chart(fig, width="stretch", key=f"treatment-curve-{bid}")
            st.caption("Shaded bands show invented lower and upper bounds; no statistical coverage is assigned."
                       if show_uncertainty else "Dashed lines connect invented output samples. Enable uncertainty bands to inspect example bounds.")
    with st.container(border=True):
        st.markdown("**Spatial comparison · synthetic geometry**")
        st.caption("The shapes use arbitrary coordinates and a common scale. Their displayed volume "
                   "is proportional to the illustrative index; they do not represent the selected patient's tumor.")
        show_baseline = st.checkbox("Show baseline outline", value=True, key=f"treatment-baseline-{bid}")
        if chosen:
            st.plotly_chart(treatment_spatial_figure(scenarios, chosen, sample, day, show_baseline),
                            width="stretch", key=f"treatment-spatial-{bid}")
            st.caption("Rotate either view to inspect its shape. Both use the same time selection, "
                       "scale and initial camera. Gray wireframe represents the invented baseline.")
        else:
            st.caption("Select at least one illustrative scenario to display the spatial comparison.")
    with st.expander("Illustrative output and visualization metadata"):
        st.dataframe([{"Day": d, **{name: scenario["values"][i] for name,scenario in scenarios.items()}}
                      for i,d in enumerate(days)], hide_index=True, width="stretch")
        if show_uncertainty:
            st.dataframe([{"Day":d,**{f"{name} · {bound} (% baseline)":int(arr[i])
                for name in chosen for bound,arr in zip(("lower","upper"),treatment_interval(scenarios[name],spread))}}
                for i,d in enumerate(days)],hide_index=True,width="stretch")
            st.caption("Example bounds: invented; statistical coverage unspecified.")
        st.caption("Source: fixed synthetic examples for visualization research. Patient binding: none. "
                   "Model execution: none. Clinical validation: none.")


def treatment_interval(scenario, spread):
    """Fixed synthetic bounds in percentage points of baseline burden."""
    widths = {"Narrow spread": [0,3,5,6,7,8,9],
              "Wide spread": [0,7,11,15,19,23,27]}[spread]
    values = np.asarray(scenario["values"])
    widths = np.asarray(widths)
    return values - widths, values + widths


def illustrative_spatial_values(x, y, z, pattern):
    """Dimensionless mathematical patterns for visualization research only."""
    if pattern == "Localized":
        return np.exp(-2.2*((x-.35)**2 + (y+.15)**2 + (z-.25)**2))
    if pattern == "Distributed":
        a = np.exp(-1.6*((x+.45)**2 + (y-.1)**2 + (z+.2)**2))
        b = np.exp(-1.6*((x-.45)**2 + (y+.1)**2 + (z-.45)**2))
        return .5*a + .5*b
    raise ValueError("Unknown illustrative pattern")


def spatial_prediction(x,y,z,pattern):
    """Invented local burden estimate (% of local baseline), at hypothetical day 42."""
    return 40 + 40 * illustrative_spatial_values(x,y,z,pattern)


def spatial_prediction_sd(x,y,z,pattern):
    """Invented local prediction SD in percentage points of baseline."""
    if pattern == "Localized":
        weight = .15+.85*np.exp(-3*((x+.35)**2+(y-.2)**2+(z-.25)**2))
    else:
        weight = np.clip(np.sqrt(x*x+y*y+z*z)/1.15,0,1)**2
    return 2 + 18*weight


@st.cache_resource(show_spinner=False, max_entries=4)
def patient_spatial_geometry(study, source_root, role="Tumor"):
    """Reuse the verified segmentation and its own referenced source grid."""
    mesh_field = "tumour_mesh" if role == "Tumor" else "nodule_mesh"
    vertices, faces = read_surface(study[mesh_field])
    index = index_source_scans(str(source_root))
    errors = []
    for uid in study.get("referenced_series_uids", []):
        paths = index.get(uid)
        if not paths:
            continue
        try:
            source = load_scan_study(study["source_seg"], tuple(paths),
                                     str(study["patient_id"]),str(study["study_uid"]),uid)
            components = lesion_catalog(source, source_headers(tuple(source["paths"])), role)
            if not components:
                continue
            if any(str(c["header"].FrameOfReferenceUID) != str(study["frame_of_reference_uid"])
                   for c in components):
                raise ValueError("Source frame and verified mesh frame differ.")
            lo,hi = vertices.min(axis=0),vertices.max(axis=0)
            center = (lo+hi)/2
            scale = float(np.max(hi-lo)/2)
            if not np.isfinite(scale) or scale <= 0:
                raise ValueError("Invalid tumor surface extent.")
            import trimesh
            normalized = (vertices-center)/scale
            # Merge duplicate STL vertices for topology checks only; keep the rendered mesh unchanged.
            section_mesh = trimesh.Trimesh(vertices=normalized, faces=faces, process=True)
            return {"vertices": normalized, "faces": faces, "section_mesh": section_mesh,
                    "mesh_sections_available": bool(section_mesh.is_watertight),
                    "center": center, "scale": scale, "components": components,
                    "series_uid": uid}
        except Exception as exc:
            errors.append(str(exc))
    raise ValueError("No matching source-referenced lesion mask is available."
                     + (" " + errors[-1] if errors else ""))


def native_component_bounds(component):
    """Voxel bounds in RAS, with half-cell padding for mesh correspondence."""
    axes = component["axes"]
    offset = component["offset"]
    low, high = [], []
    for axis,start,n in zip(axes,offset,component["mask"].shape):
        step = float(np.median(np.diff(axis)))
        low.append(float(axis[start]-step/2))
        high.append(float(axis[start+n-1]+step/2))
    bounds = np.asarray([low[::-1],high[::-1]]) * [-1,-1,1]
    return np.stack((bounds.min(axis=0),bounds.max(axis=0)))


def spatial_lesion_components(geometry):
    """Split reconstructed surfaces, retaining native masks only if correspondence is unambiguous."""
    import trimesh
    parts = list(geometry["section_mesh"].split(only_watertight=False))
    if len(parts) <= 1:
        return [geometry]
    parts.sort(key=lambda m: (-len(m.faces), *m.centroid))
    native_bounds = [native_component_bounds(c) for c in geometry["components"]]
    matches = []
    for part in parts:
        bounds = part.bounds*geometry["scale"] + geometry["center"]
        candidates = []
        for i,b in enumerate(native_bounds):
            overlap = np.minimum(bounds[1],b[1])-np.maximum(bounds[0],b[0])
            if np.all(overlap > 0):
                candidates.append(i)
        matches.append(candidates[0] if len(candidates)==1 else None)
    result = []
    for part,match in zip(parts,matches):
        vertices = np.asarray(part.vertices)*geometry["scale"] + geometry["center"]
        lo,hi = vertices.min(axis=0),vertices.max(axis=0)
        center = (lo+hi)/2
        scale = float(np.max(hi-lo)/2)
        if scale <= 0:
            continue
        normalized = (vertices-center)/scale
        mesh = trimesh.Trimesh(vertices=normalized,faces=part.faces,process=False)
        component = geometry["components"][match] if match is not None and matches.count(match)==1 else None
        # A connected mesh can contain multiple surfaces or split a native mask.
        # Avoid attributing a whole native mask to an ambiguous surface component.
        if component is None and not mesh.is_watertight:
            continue
        result.append(dict(geometry, vertices=normalized,faces=np.asarray(part.faces),
                           section_mesh=mesh,mesh_sections_available=bool(mesh.is_watertight),
                           center=center,scale=scale,
                           components=[component] if component is not None else []))
    return result


def spatial_mask(x, y, z, geometry=None):
    if geometry is None:
        return x*x + (y/.8)**2 + (z/1.25)**2 <= 1
    # Plot coordinates are centered, uniformly scaled RAS; native masks use LPS.
    ras = np.stack(np.broadcast_arrays(x,y,z),axis=-1)*geometry["scale"] + geometry["center"]
    lps = ras * [-1,-1,1]
    result = np.zeros(lps.shape[:-1],dtype=bool)
    for component in geometry["components"]:
        result |= sample_component(component,lps)
    return result


def mesh_section_segments(geometry, fixed_axis, fixed):
    """Intersect the prepared surface with a display-coordinate plane."""
    import trimesh
    normal = np.eye(3)[fixed_axis]
    return trimesh.intersections.mesh_plane(geometry["section_mesh"],
                                           plane_normal=normal, plane_origin=normal*fixed)


def mesh_section_mask(segments, u, v, ui, vi):
    """Even-odd fill of closed mesh cross-sections, including holes and disjoint regions."""
    u,v = np.broadcast_arrays(u,v)
    inside = np.zeros(u.shape,dtype=bool)
    for segment in segments:
        a,b = segment[:, [ui,vi]]
        # Half-open crossing rule avoids counting shared vertices twice.
        if a[1] == b[1]:
            continue
        crosses = (a[1] > v) != (b[1] > v)
        x_intersection = a[0] + (v-a[1])*(b[0]-a[0])/(b[1]-a[1])
        inside ^= crosses & (u < x_intersection)
    return inside


def spatial_field_figure(pattern, cursor, show_planes=True, geometry=None, mesh_sections=False, uncertainty=False):
    """One synthetic phantom, three sections, common normalized color mapping."""
    field = spatial_prediction_sd if uncertainty else spatial_prediction
    label = "Prediction SD (pp)" if uncertainty else "Predicted burden (% baseline)"
    radii = np.array([1., .8, 1.25])
    grid = np.linspace(-1.35, 1.35, 201 if mesh_sections else 101)
    x0,y0,z0 = cursor
    theta,phi = np.meshgrid(np.linspace(0,2*np.pi,81),np.linspace(0,np.pi,51))
    x = radii[0]*np.sin(phi)*np.cos(theta)
    y = radii[1]*np.sin(phi)*np.sin(theta)
    z = radii[2]*np.cos(phi)
    fig = make_subplots(rows=2, cols=2, specs=[[{"type":"scene"},{"type":"xy"}],[{"type":"xy"},{"type":"xy"}]],
                        subplot_titles=["3D lesion annotation" if geometry is not None else "3D synthetic phantom", "XY section", "XZ section", "YZ section"],
                        horizontal_spacing=.10, vertical_spacing=.14)
    if geometry is None:
        fig.add_trace(go.Surface(x=x,y=y,z=z, surfacecolor=field(x,y,z,pattern),
            customdata=field(x,y,z,pattern),
            coloraxis="coloraxis", showscale=False, opacity=1,
            lighting=dict(ambient=.95,diffuse=.35,specular=.05),
            name="Synthetic surface", hovertemplate=label + ": %{customdata:.1f}<extra></extra>"),
            row=1,col=1)
    else:
        vx,vy,vz = geometry["vertices"].T
        i,j,k = geometry["faces"].T
        values = field(vx,vy,vz,pattern)
        fig.add_trace(go.Mesh3d(x=vx,y=vy,z=vz,i=i,j=j,k=k,
            intensity=values,intensitymode="vertex",coloraxis="coloraxis",showscale=False,
            customdata=values,
            lighting=dict(ambient=.95,diffuse=.35,specular=.05),
            name="Verified lesion geometry · synthetic field",
            hovertemplate=label + ": %{customdata:.1f}<extra></extra>"),row=1,col=1)

    sections = [
        ("XY", 1,2, x0,y0,z0, 0,1,2, "#f4b942"),
        ("XZ", 2,1, x0,z0,y0, 0,2,1, "#36e17b"),
        ("YZ", 2,2, y0,z0,x0, 1,2,0, "#57c4ff"),
    ]
    for name,row,col,u0,v0,fixed,ui,vi,fi,color in sections:
        u,v = np.meshgrid(grid,grid)
        coords = [None,None,None]
        coords[ui],coords[vi],coords[fi] = u,v,np.full_like(u,fixed)
        cx,cy,cz = coords
        segments = None
        if geometry is not None and (mesh_sections or show_planes):
            segments = mesh_section_segments(geometry,fi,fixed)
        if mesh_sections and geometry is not None:
            inside = mesh_section_mask(segments,u,v,ui,vi)
        else:
            inside = spatial_mask(cx,cy,cz,geometry)
        values = np.where(inside, field(cx,cy,cz,pattern), np.nan)
        fig.add_trace(go.Heatmap(x=grid,y=grid,z=values,coloraxis="coloraxis",
            hoverongaps=False, hovertemplate="Coordinates (%{x:.2f}, %{y:.2f})<br>"+label+": %{z:.1f}<extra></extra>"),
            row=row,col=col)
        axis_index = (1 if name=="XY" else 2 if name=="XZ" else 3)
        xref = "x" if axis_index==1 else f"x{axis_index}"
        yref = "y" if axis_index==1 else f"y{axis_index}"
        if show_planes:
            fig.add_shape(type="line", x0=u0,x1=u0,y0=-1.35,y1=1.35,xref=xref,yref=yref,
                          line=dict(color="#e5e7eb",width=1,dash="dot"))
            fig.add_shape(type="line", x0=-1.35,x1=1.35,y0=v0,y1=v0,xref=xref,yref=yref,
                          line=dict(color="#e5e7eb",width=1,dash="dot"))
            if geometry is None:
                # Intersection contour on the synthetic ellipsoid, not a medical segmentation.
                fraction = np.sqrt(max(0.,1-(fixed/radii[fi])**2))
                angle = np.linspace(0,2*np.pi,121)
                ring = [None,None,None]
                ring[ui] = radii[ui]*fraction*np.cos(angle)
                ring[vi] = radii[vi]*fraction*np.sin(angle)
                ring[fi] = np.full_like(angle,fixed)
                fig.add_trace(go.Scatter3d(x=ring[0],y=ring[1],z=ring[2],mode="lines",
                    line=dict(color=color,width=5),name=f"{name} section",hoverinfo="skip",showlegend=False),
                    row=1,col=1)
            else:
                if len(segments):
                    coords = [[],[],[]]
                    for segment in segments:
                        for dim in range(3):
                            coords[dim].extend([float(segment[0,dim]),float(segment[1,dim]),None])
                    fig.add_trace(go.Scatter3d(x=coords[0],y=coords[1],z=coords[2],mode="lines",
                        line=dict(color=color,width=5),name=f"{name} section",hoverinfo="skip",showlegend=False),
                        row=1,col=1)
        fig.update_xaxes(title="XYZ"[ui],range=[-1.35,1.35],constrain="domain",row=row,col=col)
        # Match both plot axes in each section so the physical-looking aspect is not distorted.
        fig.update_yaxes(title="XYZ"[vi],range=[-1.35,1.35],
                         scaleanchor="x" if axis_index==1 else f"x{axis_index}",scaleratio=1,row=row,col=col)
    fig.update_scenes(xaxis=dict(range=[-1.35,1.35],title="X"),
        yaxis=dict(range=[-1.35,1.35],title="Y"),zaxis=dict(range=[-1.35,1.35],title="Z"),
        aspectmode="cube",camera=dict(eye=dict(x=1.5,y=1.5,z=.9)))
    fig.update_layout(height=720,margin=dict(l=12,r=76,t=40,b=35),
        coloraxis=dict(colorscale="Plasma" if uncertainty else "Viridis",cmin=0,cmax=20 if uncertainty else 100,
                       colorbar=dict(title="SD (pp)" if uncertainty else "Burden (%)",tickvals=[0,5,10,15,20] if uncertainty else [0,25,50,75,100])),
        uirevision="spatial-field-demo")
    return fig


def render_spatial_field_demo(patient, bid):
    st.warning("Illustrative spatial prediction · all burden estimates and standard deviations are invented. "
               "Patient geometry does not make these values patient-specific predictions.")
    st.caption("Example endpoint: local remaining tumor burden at hypothetical day 42, as a percentage of "
               "the local starting burden. Standard deviation describes spread in the same quantity (percentage points).")
    annotations = [(study,role) for study in patient.studies
                   for role,field in (("Tumor","tumour_mesh"),("Nodules","nodule_mesh"))
                   if study.get(field)]
    modes = ["Selected patient's lesion annotation", "Synthetic phantom"] if annotations else ["Synthetic phantom"]
    mode = st.radio("Geometry source",modes,horizontal=True,key=f"spatial-geometry-v2-{bid}")
    geometry = None
    lesion_choice = "Synthetic phantom"
    if mode == "Selected patient's lesion annotation":
        selected = st.selectbox("Verified lesion annotation",range(len(annotations)),format_func=lambda i:
            f"{annotations[i][0].get('study_date','Unknown date')} · {annotations[i][1]} · {annotations[i][0].get('series_description','Annotation')}",
            key=f"spatial-annotation-v2-{bid}")
        study,role = annotations[selected]
        try:
            geometry = patient_spatial_geometry(study, str(ASSETS / "data/dicom_source_scans"),role)
            pieces = spatial_lesion_components(geometry)
        except Exception as exc:
            st.info(f"Patient spatial visualization unavailable: {exc} Select Synthetic phantom to continue.")
            return
        if len(pieces)>1:
            labels = [f"Surface component {i+1}" for i in range(len(pieces))] + ["All components"]
            lesion_choice = st.selectbox("Lesion display",labels,key=f"spatial-lesion-{bid}-{selected}")
            if lesion_choice != "All components":
                geometry = pieces[labels.index(lesion_choice)]
                st.caption("The selected lesion is recentered for local field inspection. Each component uses its own display scale.")
            else:
                st.caption("All components share one synthetic field and coordinate frame. Move the section sliders to intersect different lesions.")
        else:
            lesion_choice = "Whole annotation"
        st.caption("Geometry: verified patient lesion annotation. Field values: synthetic, assigned solely for visualization research.")
    else:
        st.caption("Geometry and field values are both synthetic.")
    chart, controls = st.columns([3,1],gap="medium")
    with controls:
        with st.container(border=True):
            st.markdown("**Spatial field controls**")
            pattern = st.selectbox("Illustrative pattern",
                ["Localized","Distributed"],
                key=f"spatial-pattern-{bid}")
            uncertainty = st.checkbox("Show uncertainty instead of prediction",False,key=f"spatial-uncertainty-{bid}")
            if uncertainty:
                st.caption("Higher SD means greater illustrative spread, not a probability of error.")
            else:
                st.caption("Higher burden means more of the hypothetical local starting burden remains.")
            mesh_sections = False
            if geometry is not None:
                section_modes = (["Reconstructed surface"] if geometry["mesh_sections_available"] else [])
                if geometry["components"]:
                    section_modes.append("Original voxel mask")
                section_mode = st.radio("Section geometry",section_modes,key=f"spatial-section-mode-{bid}-{selected}-{lesion_choice}")
                mesh_sections = section_mode == "Reconstructed surface"
                if not geometry["mesh_sections_available"]:
                    st.caption("The reconstructed surface is not closed; original voxel sections are used.")
                elif mesh_sections:
                    st.caption("Sections follow the reconstructed 3D surface, not additional measured detail.")
                    if not geometry["components"]:
                        st.caption("A unique native mask could not be matched to this surface component.")
                else:
                    st.caption("Sections preserve the native source segmentation's coarse voxel boundaries.")
            limits = (1.1,1.1,1.1) if geometry is not None else (.9,.7,1.1)
            geometry_key = f"patient-{selected}-{lesion_choice}" if geometry is not None else "phantom"
            x,y,z = [st.slider(f"{axis.upper()} position",-limit,limit,0.,.05,
                                key=f"spatial-{axis}-{bid}-{geometry_key}")
                     for axis,limit in zip("xyz",limits)]
            show_planes = st.checkbox("Show section contours and crosshairs",True,key=f"spatial-planes-{bid}")
            inside = (mesh_section_mask(mesh_section_segments(geometry,2,z),x,y,0,1)
                      if mesh_sections else spatial_mask(x,y,z,geometry))
            if inside:
                mean = float(spatial_prediction(x,y,z,pattern))
                sd = float(spatial_prediction_sd(x,y,z,pattern))
                st.metric("Predicted burden at cursor",f"{mean:.1f}%")
                st.metric("Prediction standard deviation",f"{sd:.1f} pp")
                st.caption(f"Example: {mean:.1f}% ± {sd:.1f} percentage points (one SD; no coverage implied).")
            else:
                st.caption("Cursor is outside the displayed annotation or phantom.")
            st.caption("Shared scale: 0–20 percentage points SD." if uncertainty else "Shared scale: 0–100% of local baseline.")
            if geometry is not None:
                st.caption(f"Coordinates: centered RAS, uniformly scaled by {geometry['scale']:.2f} mm per display unit.")
            else:
                st.caption("Coordinates are arbitrary.")
    with chart:
        with st.container(border=True):
            st.markdown("**Linked 3D surface and cross-sectional heatmaps**")
            st.plotly_chart(spatial_field_figure(pattern,(x,y,z),show_planes,geometry,mesh_sections,uncertainty),
                            width="stretch",key=f"spatial-field-{bid}")
            st.caption("The surface and all three sections sample the same invented field. "
                       "The color scale is shared; blank pixels are outside the annotation or phantom. "
                       "Colored 3D contours mark the selected sections.")
    with st.expander("Illustrative output and visualization metadata"):
        st.json({"source":"Mathematical demonstration", "pattern":pattern,
                 "geometry":"Verified lesion annotation" if geometry is not None else "Synthetic phantom",
                 "lesion_display":lesion_choice,
                 "geometry_patient":patient.patient_id if geometry is not None else None,
                 "source_series_uid":geometry["series_uid"] if geometry is not None else None,
                 "coordinates":"Centered uniformly scaled RAS" if geometry is not None else "Arbitrary XYZ",
                 "section_geometry": "Reconstructed surface" if mesh_sections else
                     ("Original voxel mask" if geometry is not None else "Synthetic phantom"),
                 "value_range":[0,20] if uncertainty else [0,100], "field_kind":"Synthetic prediction SD (percentage points)" if uncertainty else "Synthetic predicted local burden (% baseline)", "hypothetical_day":42, "statistical_coverage":None, "field_patient_binding":None, "clinical_model":None})


@st.fragment
def render_annotation_inspection(study, roles, scope):
    """Refresh mesh metadata without rerunning the linked imaging workspace."""
    with st.expander("Annotation inspection and mesh details"):
        if roles:
            role = st.selectbox("Inspect annotation", roles, format_func=ROLES.get,
                                key=f"inspect-role-{scope}")
            try:
                info = inspect_role(study, role)
                with st.container(border=True):
                    c1, c2 = st.columns(2)
                    c1.metric("Mesh vertices", f"{info['vertices']:,}")
                    c2.metric("Mesh triangles", f"{info['triangles']:,}")
                    if info["segments"]:
                        st.dataframe(info["segments"], use_container_width=True, hide_index=True)
                    else:
                        st.info("No per-segment preparation metadata was published.")
                    st.caption("The surface combines source segments assigned to this role. Counts describe "
                               "the prepared mesh and original segment masks, not individual lesions or clinical volumes.")
            except Exception as exc:
                st.error(f"Annotation metadata unavailable: {exc}")

source = IsolatedLakehouseDataSource(ROOT, ASSETS)


def refresh_publications():
    publication_index.clear()
    patient_view.clear()
    read_surface.cache_clear()
    clear_viewer_cache()


with st.sidebar:
    st.markdown("""
<div style="padding:0 0 .75rem;border-bottom:1px solid rgba(128,128,128,.25)">
  <h1 style="font-size:1.28rem;font-weight:650;line-height:1.25;margin:0 0 .4rem;padding:0">
    Virtual Human Twin
  </h1>
  <div style="font-size:.8rem;line-height:1.4;opacity:.72">Clinical data, imaging &amp; predictions</div>
  <div style="font-size:.73rem;line-height:1.4;opacity:.7;margin-top:.3rem">
    Research prototype · Research use only
  </div>
</div>
<h2 style="font-size:1rem;font-weight:650;line-height:1.25;margin:.75rem 0 .15rem;padding:0">
  Patient browser
</h2>
""", unsafe_allow_html=True)
    try:
        index = publication_index(str(ROOT), str(ASSETS))
    except Exception as exc:
        st.error(f"Cannot read publications: {exc}")
        st.button("Refresh publications", on_click=refresh_publications)
        st.stop()
    cohort = st.selectbox("Cohort", ["All", "TCGA-LUAD", "TCGA-LUSC"])
    rows = index if cohort == "All" else index[index.project_id.eq(cohort)]
    declared = st.checkbox("Only publications declaring 3D assets")
    if declared:
        rows = rows[rows.has_declared_model]
    search = st.text_input("Search patient ID").strip().upper()
    if search:
        rows = rows[rows.participant_id.str.contains(search, regex=False)]
    st.caption(f"{rows.participant_id.nunique():,} patients · {len(rows):,} publications")
    if rows.empty:
        st.caption("No patients match the current filters.")
    pid = st.selectbox("Patient", sorted(rows.participant_id.unique()), index=None,
                       placeholder="Choose patient")
    bid = None
    if pid is not None:
        available = rows[rows.participant_id.eq(pid)]
        labels = {
            row.bundle_id: f"{row.published_at} · {row.source_label or 'GDC'} · {row.bundle_id[:12]}"
            for row in available.itertuples(index=False)
        }
        bid = st.selectbox("Publication", list(labels), format_func=labels.get,
                           index=0 if len(labels) == 1 else None,
                           key=f"publication-{pid}-{cohort}", placeholder="Choose publication")
    patient_context = st.container()
    st.button("Refresh publications", on_click=refresh_publications)

if pid is None or bid is None:
    st.session_state.pop("active_patient_selection", None)
    st.subheader("Patient workspace")
    st.caption("Select a patient and publication from the sidebar to explore their available clinical records, imaging and predictions.")
    st.stop()

# Reset navigation only when the selected patient/publication changes.
selection = (str(ROOT), pid, bid)
if st.session_state.get("active_patient_selection") != selection:
    st.session_state["active_patient_selection"] = selection
    st.session_state["patient_view_page"] = "Overview"
    st.session_state["anatomical_region"] = "Lungs"

try:
    with st.spinner("Reading selected patient publication"):
        patient = patient_view(str(ROOT), str(ASSETS), pid, bid)
except Exception as exc:
    st.error(f"Cannot load this publication: {exc}")
    st.stop()

with patient_context:
    st.markdown(f"Selected cohort: **{patient.cohort_id}**")
    st.markdown(f"Verified local imaging: **{len(patient.studies)} / {patient.annotation_count} annotation sets**")
if patient.simulated:
    st.info("Simulated clinic export, not a new clinical assessment.")
pages = ["Overview", "Imaging", "Timeline", "Clinical records", "Predictions", "Provenance"]
if st.session_state.get("patient_view_page") not in pages:
    st.session_state["patient_view_page"] = "Overview"
# Keep the navigation below the native toolbar and visible while scrolling.
# Streamlit versions may wrap keyed containers in an additional layout element.
nav_background = st.get_option("theme.backgroundColor") or (
    "#ffffff" if st.get_option("theme.base") == "light" else "#181717"
)
st.markdown(f"""
<style>
/* Keep the toolbar and navigation in separate hit areas. */
[data-testid="stApp"]:has(.st-key-vht-navigation) [data-testid="stHeader"],
[data-testid="stAppViewContainer"]:has(.st-key-vht-navigation) [data-testid="stHeader"] {{
    height: 2.5rem !important;
    min-height: 2.5rem !important;
}}
[data-testid="stHeader"] [data-testid="stToolbar"] {{
    height: 2.5rem !important;
    min-height: 2.5rem !important;
    align-items: center;
}}
.st-key-vht-navigation,
[data-testid="stLayoutWrapper"]:has(> .st-key-vht-navigation) {{
    position: sticky;
    top: 2.5rem;
    z-index: 20;
    background: var(--st-background-color, {nav_background});
    border-bottom: 1px solid rgba(128,128,128,.25);
    padding: .2rem 0;
}}
[data-testid="stLayoutWrapper"]:has(> .st-key-vht-navigation) > .st-key-vht-navigation {{
    position: static;
    border-bottom: none;
    padding: 0;
}}
.st-key-vht-navigation [role="radiogroup"] {{
    flex-wrap: wrap;
    row-gap: .2rem;
}}
[data-testid="stMainBlockContainer"]:has(.st-key-vht-navigation) {{
    padding-top: 2.5rem !important;
}}
@media (min-width: 1250px) {{
    /* The native header must have a narrow hit area, not a full-width
       transparent overlay. The navigation occupies the remaining row. */
    [data-testid="stApp"]:has(.st-key-vht-navigation) [data-testid="stHeader"],
    [data-testid="stAppViewContainer"]:has(.st-key-vht-navigation) [data-testid="stHeader"] {{
        position: fixed !important;
        top: 0;
        right: 0 !important;
        left: auto !important;
        width: 7.5rem !important;
        height: 2.5rem !important;
        min-height: 2.5rem !important;
        background: var(--st-background-color, {nav_background});
    }}
    [data-testid="stHeader"] [data-testid="stToolbar"] {{
        width: 100% !important;
        justify-content: flex-end;
    }}
    /* The expand control can be a sibling of the header in newer Streamlit
       versions, so match its own test ID, independently of the toolbar. */
    [data-testid="stSidebarCollapsedControl"],
    [data-testid="collapsedControl"],
    [data-testid="stExpandSidebarButton"] {{
        position: fixed !important;
        top: .25rem !important;
        left: .5rem !important;
        right: auto !important;
        margin: 0 !important;
        transform: none !important;
        z-index: 1002 !important;
    }}
    [data-testid="stMainBlockContainer"]:has(.st-key-vht-navigation) {{
        padding-top: 0 !important;
    }}
    .st-key-vht-navigation,
    [data-testid="stLayoutWrapper"]:has(> .st-key-vht-navigation) {{
        top: 0;
        width: calc(100% - 5rem);
        min-height: 2.5rem;
        padding: .3rem 0;
    }}
    [data-testid="stLayoutWrapper"]:has(> .st-key-vht-navigation) > .st-key-vht-navigation {{
        width: 100%;
        min-height: 0;
        padding: 0;
    }}
}}
</style>
""", unsafe_allow_html=True)
with st.container(key="vht-navigation"):
    page = st.radio("Patient view", pages, horizontal=True,
                    key="patient_view_page", label_visibility="collapsed")

if page == "Overview":
    st.subheader("Patient overview")
    render_availability(patient)
    anatomy_col, clinical_col = st.columns([1, 1.65], gap="medium")
    body_key = f"body-map-{bid}"

    def select_region():
        event = st.session_state.get(body_key, {})
        points = event.get("selection", {}).get("points", [])
        if points:
            region = points[-1].get("customdata")
            if region in REGIONS:
                st.session_state["anatomical_region"] = region
                st.session_state[f"anatomy-region-{bid}"] = region
                st.session_state["patient_view_page"] = "Imaging"

    def open_anatomy():
        st.session_state["anatomical_region"] = "Lungs"
        st.session_state[f"anatomy-region-{bid}"] = "Lungs"
        st.session_state["patient_view_page"] = "Imaging"

    with anatomy_col:
        with st.container(border=True):
            st.markdown("**Anatomical overview**")
            st.caption("Generic anatomical navigation map · not patient geometry.")
            st.plotly_chart(body_figure(len(patient.studies), theme=st.get_option("theme.base") or "dark"), use_container_width=True,
                            key=body_key, on_select=select_region, selection_mode="points",
                            config={"displayModeBar": False})
            if patient.studies:
                st.caption(f"{len(patient.studies)} verified local thoracic annotation set(s)")
            elif patient.annotation_count:
                st.caption("Thoracic annotations declared; local files not verified.")
            else:
                st.caption("No thoracic annotations published for this selection.")
            st.button("Inspect thoracic imaging", on_click=open_anatomy, width="stretch")
            st.caption("Organ markers indicate data availability. Gray does not indicate health.")

    with clinical_col:
        with st.container(border=True):
            st.markdown("**Clinical summary**")
            cards = patient.summary["cards"]
            sections = [
                ("Patient and diagnosis", {"Cohort", "Age at initial pathological diagnosis (years)", "Recorded gender", "Recorded histology"}),
                ("Recorded staging", {"Pathological stage", "Clinical stage", "Staging edition"}),
            ]
            rendered = set()
            for heading, names in sections:
                items = [item for item in cards if item["label"] in names]
                if items:
                    st.caption(heading)
                    for start in range(0, len(items), 2):
                        for col, item in zip(st.columns(2), items[start:start+2]):
                            with col:
                                render_source_value(item)
                    rendered.update(item["label"] for item in items)
            st.markdown("**Recorded follow-up**")
            followup = [item for item in cards if item["label"] not in rendered] + patient.summary["followup"]
            for start in range(0, len(followup), 2):
                for col, item in zip(st.columns(2), followup[start:start+2]):
                    with col:
                        render_source_value(item)
            st.caption("Source records are not a reconciled current disease state. Follow-up offsets are not dates of every field in those records.")

elif page == "Imaging":
    st.subheader("Imaging workspace")
    region = st.session_state.get("anatomical_region", "Lungs")
    if region not in REGIONS:
        region = "Lungs"
    region_key = f"anatomy-region-{bid}"
    if region_key not in st.session_state:
        st.session_state[region_key] = region
    region = st.selectbox("Region", list(REGIONS), key=region_key)
    st.session_state["anatomical_region"] = region
    if region != "Lungs":
        st.info(f"{region} is outside the current lung-cancer prototype scope. "
                "No patient-specific model is provided for this region.")
        st.caption("This does not indicate whether the organ is healthy or diseased.")
    elif not patient.studies:
        st.subheader("Patient-specific thoracic imaging")
        st.caption(f"0 verified local annotation sets of {patient.annotation_count} published sets.")
        if patient.annotation_count:
            st.warning("Thoracic imaging is declared, but its local files could not be verified.")
        else:
            st.info("No thoracic annotations are published for this selection.")
        st.caption("This is a data-availability statement, not evidence of tumor absence.")
    else:
        st.caption(f"{len(patient.studies)} verified local thoracic annotation sets of {patient.annotation_count} published sets.")
        idx = st.selectbox("Imaging study", range(len(patient.studies)), format_func=lambda i:
            f"{patient.studies[i].get('study_date', 'Unknown date')} · {patient.studies[i].get('series_description', 'Annotation')}",
            key=f"study-{bid}")
        study = patient.studies[idx]
        st.caption("Separate imaging context · acquisition date not aligned to clinical follow-up.")
        roles = available_roles(study)
        scope = f"{bid}-{idx}"
        scan_root = ASSETS / "data/dicom_source_scans"
        render_imaging_inventory(study, patient.studies, scan_root)
        layout = st.radio("Imaging workspace", ["Independent viewers", "Linked 2D / 3D"],
                          horizontal=True, key=f"workspace-{scope}")
        if layout == "Linked 2D / 3D":
            render_linked_viewer(study, patient.studies, scan_root, scope)
        else:
            with st.container(border=True):
                mpr_panel_header("3D anatomy", "Interactive")
                try:
                    components.html(viewer_html(study, theme=st.get_option("theme.base")), height=660, scrolling=True)
                except Exception as exc:
                    st.error(f"Could not render verified surface: {exc}")
            fusion_pairs = find_fusion_pairs(study, patient.studies, scan_root)
            mode = st.radio("Imaging display mode", ["Source scan", "PET/CT fusion"],
                            horizontal=True, key=f"imaging-mode-{scope}") if fusion_pairs else "Source scan"
            with st.container(border=True):
                if mode == "PET/CT fusion":
                    pair_index = st.selectbox("Compatible CT/PET pair", range(len(fusion_pairs)),
                                             format_func=lambda i: f"CT/PET pair {i+1}",
                                             key=f"fusion-pair-{scope}")
                    render_fusion_viewer(*fusion_pairs[pair_index], f"{scope}-{pair_index}")
                else:
                    render_scan_viewer(study, scan_root, scope)

        render_annotation_inspection(study, roles, scope)
        with st.expander("Imaging source and interpretation"):
            st.markdown(study_description(study), unsafe_allow_html=True)

elif page == "Timeline":
    st.subheader("Recorded clinical events")
    st.caption("Events from the selected publication, positioned using their own recorded day offsets.")
    if patient.simulated:
        st.info("This is a simulated clinical export, not a new clinical assessment.")
    events = patient.timeline["events"]
    undated = patient.timeline["undated_records"]
    c1, c2 = st.columns(2)
    c1.metric("Dated source entries", len(events))
    c2.metric("Records without a supported offset", len(undated))
    if events:
        origins = sorted({e["time_origin"] for e in events})
        origin = st.selectbox("Source time reference", origins, key=f"timeline-origin-{bid}")
        categories = st.multiselect("Event categories", list(COLORS), default=list(COLORS),
                                    key=f"timeline-categories-{bid}")
        visible = [e for e in events if e["time_origin"] == origin and e["category"] in categories]
        if visible:
            chart_key = f"timeline-chart-{bid}-{origins.index(origin)}-{'-'.join(categories)}"
            event_key = f"timeline-selection-{chart_key}"

            def inspect_point():
                event = st.session_state.get(chart_key, {})
                points = event.get("selection", {}).get("points", [])
                if points:
                    selected = points[-1].get("customdata")
                    if isinstance(selected, int) and 0 <= selected < len(visible):
                        st.session_state[event_key] = selected

            st.plotly_chart(timeline_figure(visible), use_container_width=True,
                            key=chart_key, on_select=inspect_point, selection_mode="points",
                            config={"displayModeBar": False})
            selected = st.selectbox(
                "Inspect recorded event", range(len(visible)),
                format_func=lambda i: f"Day {visible[i]['day']} · {visible[i]['label']} · record {i + 1}",
                key=event_key,
            )
            e = visible[selected]
            with st.container(border=True):
                st.markdown(f"**{e['label']} · day {e['day']}**")
                st.write("Category:", e["category"])
                if e["drug_name"]:
                    st.write("Drug recorded in source:", e["drug_name"])
                if e["radiation_type"]:
                    st.write("Radiation type recorded in source:", e["radiation_type"])
                st.write("Source field:", e["field"])
                st.write("Record context:", e["context"])
                st.write("Source record ID:", e["source_record_id"])
                st.write("Time reference:", e["time_origin"])
                st.caption("Repeated source entries are retained; they are not necessarily separate clinical events.")
        else:
            st.info("No dated entries match the selected filters.")
    else:
        st.info("No supported dated clinical offsets are available in this publication.")
    if undated:
        with st.expander("Source records without a supported time offset"):
            st.dataframe(undated, use_container_width=True, hide_index=True)
    st.info("This timeline does not reconstruct tumor progression or infer a current disease state. "
            "Imaging acquisition dates and lakehouse publication timestamps are separate time references.")

elif page == "Clinical records":
    render_clinical_records(patient, bid)

elif page == "Predictions":
    st.subheader("Prediction visualization")
    output_type = st.radio("Output type", ["Published survival", "Illustrative treatment response", "Illustrative spatial field"],
                           horizontal=True, key=f"prediction-type-{bid}")
    if output_type == "Illustrative treatment response":
        render_treatment_response_demo(bid)
    elif output_type == "Illustrative spatial field":
        render_spatial_field_demo(patient, bid)
    else:
        st.subheader("Overall survival · published model output")
        if patient.simulated:
            st.info("Published predictions are withheld for simulated clinic publications.")
        elif patient.cohort_id != "TCGA-LUAD":
            st.info("The currently integrated survival model does not cover this cohort.")
        else:
            try:
                predictions = source.predictions(patient)
            except Exception as exc:
                st.error(f"Prediction unavailable: {exc}")
                st.stop()
            if not predictions:
                st.info("No published model output is available for this patient.")
            else:
                options = {r["model"]["version"]: r for r in predictions}
                version = st.selectbox("Published model output", list(options), index=0 if len(options) == 1 else None,
                                       key=f"prediction-{bid}")
                if version is not None:
                    render_prediction_output(options[version], patient, bid, version)
                else:
                    st.caption("Select a published model output to inspect its visualization.")

else:
    st.subheader("Publication and asset provenance")
    st.json(patient.provenance)
    st.dataframe(patient.asset_checks, use_container_width=True, hide_index=True)
