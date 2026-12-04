"""Streamlit presentation of published and illustrative prediction outputs."""
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import streamlit as st

from vht_imaging import read_surface
from vht_scan_viewer import index_source_scans, load_scan_study
from vht_linked_viewer import source_headers, lesion_catalog
from vht_prediction_geometry import (
    treatment_spatial_figure, treatment_interval, spatial_lesion_components,
    spatial_mask, mesh_section_segments, mesh_section_mask, spatial_field_figure,
    spatial_prediction, spatial_prediction_sd,
)

ASSETS = Path(__file__).resolve().parent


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

