"""Observed longitudinal inspection and synthetic scenario visualization."""
from pathlib import Path
import numpy as np
import plotly.graph_objects as go
import streamlit as st

from vht_anatomy_viewer import compact_surface
from vht_imaging import read_surface
from vht_linked_viewer import lesion_measurements
from vht_prediction_geometry import spatial_lesion_components, treatment_interval
from vht_prediction_views import patient_spatial_geometry
from vht_body import body_figure, REGIONS, LABELS
from vht_progression_geometry import (
    DAYS, SCENARIOS, ROLE_FIELDS, SITES, SITE_EXAMPLES, study_date,
    comparison_pairs, percent_change, centered, transformed_vertices, mesh_comparison, risk_change_rates,
)

ASSETS = Path(__file__).resolve().parent


def label(study):
    date = study_date(study)
    return f"{date or 'Unknown date'} · {study.get('series_description','Annotation')} · {str(study.get('seg_sop_uid',''))[-12:]}"


def native_volume(geometry):
    # Avoid summing potentially overlapping named segmentation groups.
    components = geometry["components"]
    if not components or len({c["name"] for c in components}) != 1:
        return None
    return sum(lesion_measurements(c)["volume_cm3"] for c in components)


def render_separate_examinations(first, second, field, scope, *, scan_root):
    """Display independent surfaces and verified native measurements for each examination."""
    items, rows, components = [], [], []
    role = next((name for name, mesh in ROLE_FIELDS.items() if mesh == field and name != "Lungs"), None)
    try:
        for index, (study, color) in enumerate(zip((first, second), ("#7da8ba", "#b97078")), 1):
            vertices, faces = read_surface(study[field])
            spans = np.ptp(vertices, axis=0)
            date = str(study_date(study) or "Undated")
            row = {"Examination": date, "R/L surface span (mm)": round(float(spans[0]), 2),
                   "A/P surface span (mm)": round(float(spans[1]), 2), "S/I surface span (mm)": round(float(spans[2]), 2)}
            if role:
                volume = None
                try:
                    geometry = patient_spatial_geometry(study, str(scan_root), role)
                    volume = native_volume(geometry)
                    for component in geometry["components"]:
                        measures = lesion_measurements(component)
                        components.append({"Examination": date, "Annotation": component["name"],
                                           "Component": component["number"],
                                           "Native volume (cm³)": round(measures["volume_cm3"], 3)})
                except ValueError:
                    pass
                row["Native component volume sum (cm³)"] = f"{volume:.3f}" if volume is not None else "Unavailable"
            rows.append(row)
            compact, faces = compact_surface(vertices, faces)
            items.append((f"{index} · {date}", centered(compact), faces, color))
        st.plotly_chart(mesh_comparison(items), width="stretch",
                        key=f"replay-exams-{scope}-{first['seg_sop_uid']}-{second['seg_sop_uid']}-{field}")
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption("Independent centered surfaces at a shared millimetre scale. The table reports whole-surface spans and, "
                   "where verified, native source-mask volumes. Clinical lesion diameters require separate measurements.")
        if components:
            with st.expander("Native mask components by examination"):
                st.dataframe(components, hide_index=True, width="stretch")
    except (OSError, ValueError) as exc:
        st.info(f"Could not display both surfaces. {exc}")


def render_recorded_comparison(patient,bid):
    st.markdown("**Recorded anatomy comparison**")
    st.caption("Compare two dated annotation sets from the selected publication. "
               "De-identified imaging dates are separate from clinical follow-up.")
    roles = [role for role in ROLE_FIELDS if comparison_pairs(patient.studies,role)]
    if not roles:
        st.info("No two distinct dated examinations with the same annotation role and algorithm are verified locally. "
                "A single examination or publication revision is not longitudinal evidence.")
        return
    role=st.radio("Annotation type",roles,horizontal=True,key=f"long-role-{bid}")
    pairs=comparison_pairs(patient.studies,role)
    algorithms=sorted({a["algorithm"] for a,b in pairs})
    algorithm=st.selectbox("Annotation algorithm",algorithms,key=f"long-alg-{bid}-{role}") if len(algorithms)>1 else algorithms[0]
    pairs=[(a,b) for a,b in pairs if a["algorithm"]==algorithm]
    # One row per annotation object; retain alternatives acquired on the same day.
    studies={s["seg_sop_uid"]:s for pair in pairs for s in pair}
    observations=sorted(studies.values(),key=lambda s:(study_date(s),s["seg_sop_uid"]))
    keys={s["seg_sop_uid"]:i for i,s in enumerate(observations)}
    valid_pairs=[(keys[a["seg_sop_uid"]],keys[b["seg_sop_uid"]]) for a,b in pairs]
    st.caption(f"{len(observations)} annotation observations · {len({study_date(s) for s in observations})} examination dates · {algorithm}")
    left,right=st.columns(2)
    with left:
        first=st.selectbox("Reference examination",sorted({i for i,j in valid_pairs}),
                           format_func=lambda i:label(observations[i]),key=f"long-first-{bid}-{role}-{algorithm}")
    with right:
        candidates=[j for i,j in valid_pairs if i==first]
        last=st.selectbox("Compare with",candidates,index=len(candidates)-1,
                          format_func=lambda i:label(observations[i]),key=f"long-last-{bid}-{role}-{algorithm}-{first}")
    earlier,later=observations[first],observations[last]
    st.caption(f"Recorded acquisition interval: {(study_date(later)-study_date(earlier)).days} days")
    st.warning("These examinations are not longitudinally registered or lesion-matched. "
               "Surfaces are centered separately at the same physical scale. "
               "Differences may reflect acquisition, segmentation or positioning, not biological change.")
    try:
        items=[];rows=[]
        for i,study in enumerate(observations):
            v,f=read_surface(study[ROLE_FIELDS[role]])
            extent=np.ptp(v,axis=0)
            row={"Examination":str(study_date(study)), "Annotation":str(study["seg_sop_uid"])[-12:],
                 "R/L span (mm)":float(extent[0]),"A/P span (mm)":float(extent[1]),"S/I span (mm)":float(extent[2])}
            if role!="Lungs":
                try:
                    g=patient_spatial_geometry(study,str(ASSETS/"data/dicom_source_scans"),role)
                    row["Source modality"]=g["components"][0]["modality"]
                    row["Native component volume sum (cm³)"]=native_volume(g)
                except Exception:
                    row["Source modality"]="Not verified"
                    row["Native component volume sum (cm³)"]=None
            if i in (first,last):
                cv,cf=compact_surface(v,f)
                items.append((f"{'Reference' if i==first else 'Comparison'} · {study_date(study)}",
                              centered(cv),cf,"#7da8ba" if i==first else "#cf4555"))
            rows.append(row)
        volume_key="Native component volume sum (cm³)"
        # Compare native volumes only when both modality labels are verified and identical.
        a,b=rows[first],rows[last]
        if role!="Lungs" and a.get("Source modality")==b.get("Source modality") and a.get("Source modality")!="Not verified":
            delta=percent_change(a.get(volume_key),b.get(volume_key))
            if delta is not None:
                c1,c2,c3=st.columns(3)
                c1.metric("Reference annotation volume",f"{a[volume_key]:.3f} cm³")
                c2.metric("Comparison annotation volume",f"{b[volume_key]:.3f} cm³")
                c3.metric("Recorded volume difference",f"{delta:+.1f}%",delta_color="off")
        st.plotly_chart(mesh_comparison(items),width="stretch",key=f"long-mesh-{bid}-{role}-{first}-{last}")
        metrics=["R/L span (mm)","A/P span (mm)","S/I span (mm)"]
        if role!="Lungs": metrics.insert(0,volume_key)
        metric=st.selectbox("Longitudinal chart measurement",metrics,key=f"long-metric-{bid}-{role}")
        fig=go.Figure()
        groups={}
        for i,row in enumerate(rows):
            modality=row.get("Source modality","Surface span") if metric==volume_key else "Surface span"
            groups.setdefault(modality,[]).append((i,row))
        for modality,group in groups.items():
            if metric==volume_key and modality=="Not verified":continue
            dates=[r["Examination"] for i,r in group]
            values=[r.get(metric) for i,r in group]
            # Do not draw a path through competing annotations at the same date.
            mode="lines+markers" if len(set(dates))==len(dates) else "markers"
            fig.add_trace(go.Scatter(x=dates,y=values,mode=mode,name=modality,
                                     connectgaps=False,customdata=[r["Annotation"] for i,r in group],
                                     hovertemplate="%{x}<br>%{y:.3f}<br>Annotation %{customdata}<extra></extra>"))
        for i,color in ((first,"#7da8ba"),(last,"#cf4555")):
            if rows[i].get(metric) is not None:
                fig.add_trace(go.Scatter(x=[rows[i]["Examination"]],y=[rows[i][metric]],mode="markers",
                    marker=dict(size=12,color=color,line=dict(color="white",width=1)),
                    name="Reference" if i==first else "Comparison"))
        fig.update_layout(height=310,xaxis=dict(title="Recorded acquisition date",type="date"),yaxis_title=metric,
                          margin=dict(l=5,r=5,t=10,b=30),legend=dict(orientation="h"))
        st.plotly_chart(fig,width="stretch",key=f"long-trend-{bid}-{role}-{algorithm}")
        if len({r["Examination"] for r in rows})<len(rows):
            st.caption("Multiple annotations share an acquisition date. Alternatives remain separate markers; no automatic matching is inferred.")
        for row in rows:
            if metric==volume_key and row.get("Source modality")!=a.get("Source modality"):
                change=None
            else:
                change=percent_change(a.get(metric),row.get(metric))
            row[f"{metric} · difference from reference (%)"]=round(change,1) if change is not None else None
            for key in metrics:
                if isinstance(row.get(key),float):row[key]=round(row[key],4)
        st.dataframe(rows,hide_index=True,width="stretch")
        st.caption("All recorded observations are shown in the chart and table; the two selected examinations determine the 3D comparison. "
                   "Percent change is relative to the selected reference, not a clinical growth rate. "
                   "Spans describe the complete surface group, not lesion diameters.")
    except Exception as exc:
        st.error(f"Cannot prepare recorded comparison: {exc}")


def render_lesion_progression(patient,bid):
    st.warning("Illustrative scenario output · no growth or treatment model is evaluated. "
               "All changes are invented and are not medical predictions.")
    options=[(s,r) for s in patient.studies for r in ("Tumor","Nodules") if s.get(ROLE_FIELDS[r])]
    modes=["Patient lesion annotation","Synthetic phantom"] if options else ["Synthetic phantom"]
    mode=st.radio("Baseline geometry",modes,horizontal=True,key=f"progress-mode-{bid}")
    volume=None;idx=choice=0
    units="mm" if mode=="Patient lesion annotation" else "arbitrary"
    try:
        if mode=="Patient lesion annotation":
            idx=st.selectbox("Baseline examination and annotation",range(len(options)),
                             format_func=lambda i:f"{label(options[i][0])} · {options[i][1]}",
                             key=f"progress-base-{bid}")
            study,role=options[idx]
            geometry=patient_spatial_geometry(study,str(ASSETS/"data/dicom_source_scans"),role)
            pieces=spatial_lesion_components(geometry)
            choices=[geometry]+pieces if len(pieces)>1 else [geometry]
            choice=st.selectbox("Lesion geometry",range(len(choices)),
                                format_func=lambda i:"Whole annotation" if i==0 else f"Surface component {i}",
                                key=f"progress-component-{bid}-{idx}")
            g=choices[choice]
            v,f=compact_surface(g["vertices"]*g["scale"],g["faces"])
            v=centered(v)
            volume=native_volume(g)
        else:
            import trimesh
            phantom=trimesh.creation.icosphere(subdivisions=3,radius=1)
            v=np.asarray(phantom.vertices)*[1,.82,1.14]
            f=np.asarray(phantom.faces)
        # Keep each connected surface at its baseline position in the group.
        import trimesh
        mesh=trimesh.Trimesh(vertices=v,faces=f,process=False)
        parts=list(mesh.split(only_watertight=False))
        if not parts:
            parts=[mesh]
        # At baseline concatenate the same connected surfaces; no geometry resampling.
        all_v=[];all_f=[];offset=0
        for part in parts:
            a,b=np.asarray(part.vertices),np.asarray(part.faces)
            all_v.append(a);all_f.append(b+offset);offset+=len(a)
        v=np.vstack(all_v);f=np.vstack(all_f)
        def scenario_vertices(ratio,shape,day):
            return np.vstack([transformed_vertices(a,ratio,shape,day) for a in all_v])
        fixed_extent=max(float(np.max(np.abs(scenario_vertices(value/100,change,d))))
                         for _,values in SCENARIOS.values()
                         for d,value in zip(DAYS,values) for change in (False,True))*1.12
    except Exception as exc:
        st.info(f"Baseline lesion geometry unavailable: {exc}");return
    st.caption(("Baseline = selected recorded annotation, not an assessment of present-day size. " if units=="mm" else "Baseline = synthetic phantom in arbitrary coordinates. ") +
               "Subsequent shape is an illustrative geometric encoding; no tissue constraints or biological mechanisms are modeled.")
    if volume is not None:
        st.metric("Native baseline annotation volume",f"{volume:.3f} cm³")
    else:
        st.caption("Native baseline volume unavailable for this surface selection; relative volume only.")
    controls,chart=st.columns([1,3],gap="medium")
    with controls:
        chosen=st.multiselect("Scenarios",list(SCENARIOS),default=list(SCENARIOS),key=f"progress-scenarios-{bid}")
        day=st.select_slider("Days from hypothetical baseline",options=DAYS,value=42,key=f"progress-day-{bid}")
        shape=st.checkbox("Show non-uniform shape change",False,key=f"progress-shape-{bid}",
                          help="Illustrative stretch in one direction and compression in another, preserving the example volume. This is not a predicted biological shape.")
        show_uncertainty=st.checkbox("Show example uncertainty bands",False,key=f"progress-uncertainty-{bid}")
        spread=st.radio("Example interval width",["Narrow spread","Wide spread"],key=f"progress-spread-{bid}") if show_uncertainty else "Narrow spread"
        reference=st.checkbox("Show baseline surface",True,key=f"progress-reference-{bid}")
    if not chosen:
        st.info("Select at least one scenario.");return
    sample=DAYS.index(day)
    fig=go.Figure()
    rows=[];items=[]
    for name in chosen:
        color,values=SCENARIOS[name];ratio=values[sample]/100
        if show_uncertainty:
            lower,upper=treatment_interval({"values":values},spread)
            fill=f"rgba({int(color[1:3],16)},{int(color[3:5],16)},{int(color[5:7],16)},.20)"
            fig.add_trace(go.Scatter(x=DAYS,y=lower,mode="lines",line=dict(color=color,width=1),showlegend=False,legendgroup=name))
            fig.add_trace(go.Scatter(x=DAYS,y=upper,mode="lines",line=dict(color=color,width=1),fill="tonexty",fillcolor=fill,showlegend=False,legendgroup=name))
        fig.add_trace(go.Scatter(x=DAYS,y=values,mode="lines+markers",name=name,legendgroup=name,line=dict(color=color,dash="dash")))
        deformed=scenario_vertices(ratio,shape,day)
        items.append((f"{name} · {values[sample]}%",deformed,f,color))
        row={"Scenario":name,"Relative volume (%)":values[sample],"Change from baseline (%)":values[sample]-100}
        if volume is not None:row["Illustrative volume (cm³)"]=round(volume*ratio,3)
        if show_uncertainty:row["Example range (% baseline)"]=f"{int(lower[sample])}–{int(upper[sample])}"
        rows.append(row)
    fig.add_vline(x=day,line_dash="dot",line_color="#cf4555")
    fig.update_layout(height=300,margin=dict(l=0,r=0,t=25,b=25),xaxis_title="Hypothetical day",
                      yaxis_title="Example volume (% baseline)",legend=dict(orientation="h"))
    with chart:
        st.plotly_chart(fig,width="stretch",key=f"progress-curve-{bid}")
        st.dataframe(rows,hide_index=True,width="stretch")
    st.plotly_chart(mesh_comparison(items,(v,f) if reference else None,fixed_extent,units),width="stretch",
                    key=f"progress-mesh-{bid}-{mode}-{idx}-{choice}")
    st.caption("All scenes share fixed axes across time and a common initial camera. Each connected surface retains its baseline center. "
               "Relative volume uses the cube root of the supplied ratio; the optional aspect-ratio deformation preserves that volume ratio. "
               "Opacity reference is the original baseline. Example bounds have no statistical coverage assigned. Example absolute volumes, if shown, are scaled from the native baseline.")


def render_metastatic_demo(patient,bid):
    st.markdown("**Illustrative metastatic risk assessment**")
    st.warning("Synthetic demonstration — all probabilities are invented, independent of the selected patient. "
               "They do not estimate actual metastatic risk, treatment efficacy or a recommended treatment.")
    site_labels={"Lungs":"Additional lung lesions (intrapulmonary)",
                 "Liver":"Liver (distant spread)", "Brain":"Brain (distant spread)"}
    observations=[s for s in patient.studies if s.get("tumour_mesh") or s.get("nodule_mesh")]
    recorded=bool(observations)
    with st.expander(f"Recorded patient context · {len(observations)} annotation examination(s)",expanded=False):
        if observations:
            idx=st.selectbox("Recorded reference examination",range(len(observations)),
                format_func=lambda i:label(observations[i]),key=f"spread-reference-{bid}")
            reference=observations[idx]
            load_counts=st.checkbox("Load native component counts",value=False,key=f"spread-counts-{bid}",
                                    help="Reads the source segmentation and DICOM geometry only when requested.")
            rows=[]
            for role in ("Tumor","Nodules"):
                if not reference.get(ROLE_FIELDS[role]):continue
                count="Not loaded"
                if load_counts:
                    try:
                        g=patient_spatial_geometry(reference,str(ASSETS/"data/dicom_source_scans"),role)
                        count=len(g["components"])
                    except Exception:
                        count="Unavailable"
                rows.append({"Recorded annotation type":role,
                             "Native connected components":count,
                             "Recorded acquisition":str(study_date(reference) or "Unknown")})
            st.dataframe(rows,hide_index=True,width="stretch")
            st.caption("Components are not confirmed malignant lesions or metastases. Selecting an examination does not change the synthetic risk values.")
        else:
            st.caption("No verified tumor or nodule surface is available. This does not establish absence of disease.")
    st.caption("Additional-lesion risk is distinct from growth of existing recorded annotations.")
    render_metastatic_risk_controls(bid,recorded,site_labels)


@st.fragment
def render_metastatic_risk_controls(bid,recorded,site_labels,days=DAYS,examples=None,origin_label="Days from hypothetical baseline",synthetic_context=False):
    examples=SITE_EXAMPLES if examples is None else examples
    step=days[1]-days[0]
    if any(b-a!=step for a,b in zip(days,days[1:])):
        raise ValueError("Risk display requires evenly spaced samples")
    def changes(values):
        return [None,*[float(b-a) for a,b in zip(values,values[1:])]]
    interval=f"{step} days"
    context_label="Existing synthetic lesion region" if synthetic_context else "Recorded thoracic annotation region"

    controls,chart=st.columns([1,3],gap="medium")
    with controls:
        with st.container(border=True):
            st.markdown("**Risk assessment controls**")
            site=st.selectbox("Potential additional lesion location",SITES,format_func=site_labels.get,key=f"spread-site-{bid}")
            day=st.select_slider(origin_label,options=days,value=days[len(days)//2],key=f"spread-day-{bid}")
            chosen=st.multiselect("Scenarios",list(SCENARIOS),default=list(SCENARIOS),key=f"spread-scenarios-{bid}")
            view=st.radio("Chart measurement",["Cumulative example risk","Increase in example risk"],key=f"spread-measure-{bid}")
    sample=days.index(day)
    site_idx=SITES.index(site)
    if not chosen:
        st.info("Select at least one scenario.")
        return
    with chart:
        with st.container(border=True):
            st.markdown(f"**{site_labels[site]} · scenario risk comparison**  ·  Day {day}")
            fig=go.Figure()
            for name in chosen:
                color,_=SCENARIOS[name]
                values=examples[name][site_idx]
                rates=changes(values)
                rate_at_day=rates[sample]
                rate_label=f"{rate_at_day:+.1f} pp / {interval}" if rate_at_day is not None else "Not available at baseline"
                natural_values=examples["Natural progression"][site_idx]
                delta=values[sample]-natural_values[sample]
                comparison="Reference scenario" if name=="Natural progression" else f"vs. natural: {delta:+.1f} pp"
                legend=f"<b>{name}</b><br>Risk: {values[sample]:g}%<br>Recent change: {rate_label}<br>{comparison}"
                details=[[f"{r:+.1f} pp / {interval}" if r is not None else "Unavailable at baseline",
                          f"{v-n:+.1f} pp"] for v,n,r in zip(values,natural_values,rates)]
                if view=="Cumulative example risk":
                    fig.add_trace(go.Scatter(x=days,y=values,mode="lines+markers",name=legend,
                        line=dict(color=color,dash="dash",width=3),
                        marker=dict(size=[11 if d==day else 6 for d in days]),
                        customdata=details,
                        hovertemplate=name+"<br>Day %{x}<br>Example risk: %{y:.1f}%<br>Recent change: %{customdata[0]}<br>Difference vs natural: %{customdata[1]}<extra></extra>"))
                else:
                    fig.add_trace(go.Bar(x=days[1:],y=rates[1:],name=legend,marker_color=color,
                        marker=dict(opacity=[1 if d==day else .65 for d in days[1:]]),
                        customdata=[[v,delta[1]] for v,delta in zip(values[1:],details[1:])],
                        hovertemplate=name+"<br>Interval ending day %{x}<br>Increase: %{y:.1f} pp / "+interval+"<br>Example cumulative risk: %{customdata[0]}%<br>Difference vs natural: %{customdata[1]}<extra></extra>"))
            fig.add_vline(x=day,line_dash="dot",line_color="#cf4555")
            fig.update_layout(height=356,barmode="group",xaxis_title=origin_label,
                uirevision=f"spread-{bid}-{site}-{view}",
                yaxis=dict(title="Cumulative example risk (%)",range=[0,100],ticksuffix="%") if view=="Cumulative example risk"
                    else dict(title=f"Change in risk (pp per {interval})",rangemode="tozero"),
                legend=dict(orientation="h",yanchor="bottom",y=1.02,x=0,itemsizing="constant"),margin=dict(l=5,r=5,t=96,b=35))
            st.plotly_chart(fig,width="stretch",key=f"spread-chart-{bid}")
            st.caption(f"Recent change = difference from the previous {step}-day sample. pp = percentage points. Hover for the difference versus the natural example. "
                       "The interval change is not a metastasis hazard or a lesion growth rate.")
    st.markdown("**Site risk overview**")
    st.caption(f"Orange markers show example risk of additional lesions (0–100%); a red outline marks the {context_label.lower()}, if available. "
               "Gray organs have no example output. All markers are schematic and do not localize lesions.")
    st.markdown("""
<div style="max-width:320px;margin:0 auto 8px;font-size:12px">
  <div style="height:7px;border-radius:4px;background:linear-gradient(to right,#fff0c2,#ffc46b,#f99e37,#a84b08)"></div>
  <div style="display:flex;justify-content:space-between"><span>0%</span><span>Example risk</span><span>100%</span></div>
</div>""",unsafe_allow_html=True)
    rows=[]
    for col,name in zip(st.columns(len(chosen)),chosen):
        with col:
            st.markdown(f"**{name}**")
            fig=body_figure(0,theme=st.get_option("theme.base"))
            fig.data=()
            fig.layout.shapes=tuple(s for s in fig.layout.shapes if s.type!="line")
            risks=examples[name]
            vals=[series[sample] for series in risks]
            fig.add_trace(go.Scatter(x=[REGIONS[s][0] for s in SITES],
                y=[REGIONS[s][1] for s in SITES],mode="markers",
                marker=dict(size=[14+v*.32 for v in vals],color=vals,colorscale=[[0,"#fff0c2"],[.25,"#ffc46b"],[.5,"#f99e37"],[1,"#a84b08"]],
                            cmin=0,cmax=100,showscale=False,
                            line=dict(width=1,color="#8d8d8d")),
                text=[f"{s}: {v}% (example)" for s,v in zip(SITES,vals)],
                hovertemplate="%{text}<extra></extra>",showlegend=False))
            if recorded:
                # A hollow ring encodes observed annotation availability, never a new-lesion risk.
                x,y=REGIONS["Lungs"]
                fig.add_trace(go.Scatter(x=[x],y=[y],mode="markers",
                    marker=dict(size=54,symbol="circle-open",color="#ef4b55",line=dict(width=3)),
                    hovertemplate=context_label+" (schematic)<extra></extra>",
                    showlegend=False))
            for s,series in zip(SITES,risks):
                # Anchor labels inside the plot area, independent of the aspect-ratio constrained data axes.
                right=s=="Brain"
                fig.add_annotation(x=.98 if right else .02,xref="paper",y=LABELS[s][1],yref="y",
                                   text=f"{'Additional<br>lung' if s=='Lungs' else s}<br>{series[sample]:g}%",
                                   showarrow=False,xanchor="right" if right else "left",
                                   align="right" if right else "left",font=dict(size=11))
                rows.append({"Scenario":name,"Potential additional lesion location":site_labels[s],"Example risk (%)":series[sample],
                    f"Recent increase (pp / {interval})":changes(series)[sample],
                    "Difference vs natural (pp)":series[sample]-examples["Natural progression"][SITES.index(s)][sample]})
            fig.update_layout(height=330,margin=dict(l=8,r=8,t=6,b=6),
                              uirevision=f"spread-body-{bid}-{name}")
            st.plotly_chart(fig,width="stretch",key=f"spread-body-{bid}-{name}")
    with st.expander("Detailed site risk values",expanded=False):
        st.dataframe(rows,hide_index=True,width="stretch")
    st.caption("pp = percentage points. All values are fixed synthetic examples. Actual patient-specific assessment would require validated external model outputs.")
