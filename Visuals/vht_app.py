"""Standalone research dashboard. Launch with python -m streamlit run vht_app.py."""
from importlib.util import find_spec
from pathlib import Path
import os

import streamlit as st

from vht_data_source import IsolatedLakehouseDataSource
from vht_body import REGIONS
from vht_timeline import timeline_figure, COLORS
from vht_model_library import render_model_library

from vht_workspace import (render_navigation, availability_panel, anatomical_overview, clinical_summary_panel, render_imaging_inspection)

ASSETS = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("VHT_LAKEHOUSE_ROOT", ASSETS.parent / "database/data/lakehouse_pilot"))
ARCHIVE = ASSETS.parent / "ML/survival_demo/data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz"


def replay_installed():
    try:
        return find_spec("lakehouse_poc.vht_replay") is not None
    except ModuleNotFoundError:
        return False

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


@st.cache_data(show_spinner=False, max_entries=32)
def published_predictions(root, assets, patient_id, publication_id, cohort_id, simulated, _patient):
    """Reuse the read-only prediction worker result for this publication."""
    return IsolatedLakehouseDataSource(root, assets).predictions(_patient)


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
    availability_panel(values)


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


source = IsolatedLakehouseDataSource(ROOT, ASSETS)


def refresh_publications():
    publication_index.clear()
    patient_view.clear()
    published_predictions.clear()
    read_surface.cache_clear()
    clear_viewer_cache()
    patient_spatial_geometry.clear()


with st.sidebar:
    st.markdown("""
<div style="padding:0 0 .75rem;border-bottom:1px solid rgba(128,128,128,.25)">
  <h1 style="font-size:1.28rem;font-weight:650;line-height:1.25;margin:0 0 .4rem;padding:0">
    Virtual Human Twin
  </h1>
  <div style="font-size:.8rem;line-height:1.4;opacity:.72">Patient-specific research environment</div>
  <div style="font-size:.73rem;line-height:1.4;opacity:.7;margin-top:.3rem">
    Research prototype · Research use only
  </div>
</div>
""", unsafe_allow_html=True)
    has_replay = replay_installed()
    has_archive = has_replay and ARCHIVE.is_file()
    has_publications = (ROOT / "gold/patient_bundles").is_dir()
    workspaces = ["Patient workspace", "Cohort research", "Research resources"]
    default_workspace = "Patient workspace" if has_replay or has_publications else "Research resources"
    workspace = st.radio("Workspace", workspaces, index=workspaces.index(default_workspace),
                         key="vht-workspace")

previous_workspace = st.session_state.get("vht-active-workspace")
st.session_state["vht-active-workspace"] = workspace
if previous_workspace != workspace:
    st.session_state["cohort-visibility"] = "Cutoff-restricted replay"
    st.session_state["replay-visibility"] = "Cutoff-restricted replay"

if workspace == "Research resources":
    resource = st.sidebar.radio("Resource", ["Computational model catalogue", "Illustrative VHT demonstration"],
                                key="vht-resource")
    if resource == "Computational model catalogue":
        render_model_library(scope="global")
    else:
        try:
            from vht_dynamic_demo import render_demo
        except ImportError as exc:
            st.error(f"The illustrative demo needs the full Visuals/requirements.txt environment: {exc}")
        else:
            render_demo()
    st.stop()

if workspace == "Cohort research":
    st.title("Cohort research")
    if has_replay:
        from vht_replay_view import render_cohort_research

        render_cohort_research(ASSETS)
    else:
        st.info("Cohort research requires the frozen LUAD source and the replay package.")
    st.stop()

sources = ["Patient replay", "TCGA publications", "I3LUNG"]
default_source = "Patient replay" if has_archive or (has_replay and not has_publications) else "TCGA publications"
provider = st.sidebar.radio("Representation source", sources, index=sources.index(default_source),
                            key="vht-patient-source")
if provider == "Patient replay":
    if not has_replay:
        st.info("Patient replay requires the replay package.")
        st.stop()
    from vht_replay_view import render_patient_evolution

    render_patient_evolution(ASSETS, ROOT, publication_index, patient_view, archive_available=has_archive)
    st.stop()

# Keep the independent I3LUNG release accessible without the TCGA lakehouse
# or its imaging dependencies.
if provider == "I3LUNG":
    from vht_i3lung_views import render_i3lung

    render_i3lung(ASSETS / "data" / "i3lung")
    st.stop()

st.title("TCGA publications")
st.caption("Retrospective publication exploration · clinical offsets, acquisition dates and publication versions use their own time references.")
cohort = st.sidebar.selectbox("Cohort", ["All TCGA", "TCGA-LUAD", "TCGA-LUSC"])
# These dependencies are only needed by the TCGA publication views.
try:
    from vht_imaging import read_surface
    from vht_anatomy_viewer import clear_viewer_cache
    from vht_prediction_views import render_spatial_field_demo, patient_spatial_geometry
    from vht_progression_views import (render_recorded_comparison, render_lesion_progression,
                                       render_metastatic_demo)
except ImportError as exc:
    st.error(f"TCGA publication exploration needs the full Visuals/requirements.txt environment: {exc}")
    st.stop()

with st.sidebar:
    try:
        index = publication_index(str(ROOT), str(ASSETS))
    except Exception as exc:
        st.error(f"Cannot read publications: {exc}")
        st.button("Refresh publications", on_click=refresh_publications)
        st.stop()
    rows = index if cohort == "All TCGA" else index[index.project_id.eq(cohort)]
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
        available = rows[rows.participant_id.eq(pid)].sort_values(["published_at","bundle_id"],ascending=False)
        newest=available.iloc[0].bundle_id
        labels = {
            row.bundle_id: f"{'Latest listed · ' if row.bundle_id==newest else 'Earlier · '}{row.published_at} · {row.source_label or 'GDC'} · {row.bundle_id[:12]}"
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
previous=st.session_state.get("active_patient_selection")
if previous != selection:
    st.session_state["active_patient_selection"] = selection
    if previous is None or previous[:2]!=selection[:2]:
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


def load_patient_outputs(selected_patient):
    return published_predictions(str(ROOT), str(ASSETS), selected_patient.patient_id,
                                 selected_patient.publication_id, selected_patient.cohort_id,
                                 selected_patient.simulated, selected_patient)


pages = ["Overview", "Imaging", "Timeline", "Clinical records", "Predictions", "Provenance"]
if st.session_state.get("patient_view_page") not in pages:
    st.session_state["patient_view_page"] = "Overview"
# Keep the navigation below the native toolbar and visible while scrolling.
# Streamlit versions may wrap keyed containers in an additional layout element.
page = render_navigation("patient_view_page")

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
        caption=(f"{len(patient.studies)} verified local thoracic annotation set(s)" if patient.studies
                 else "Thoracic annotations declared; local files not verified." if patient.annotation_count
                 else "No thoracic annotations published for this selection.")
        anatomical_overview(len(patient.studies),caption,body_key,select_region,open_anatomy)
    with clinical_col:
        cards=patient.summary["cards"]
        groups=[
            ("Patient and diagnosis",{"Cohort","Age at initial pathological diagnosis (years)","Recorded gender","Recorded histology"}),
            ("Recorded staging",{"Pathological stage","Clinical stage","Staging edition"}),
        ]
        sections=[(heading,[item for item in cards if item["label"] in names]) for heading,names in groups]
        rendered={item["label"] for _,items in sections for item in items}
        sections.append(("Recorded follow-up",[item for item in cards if item["label"] not in rendered]+patient.summary["followup"]))
        clinical_summary_panel(sections,"Source records are not a reconciled current disease state. Follow-up offsets are not dates of every field in those records.")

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
        st.info(f"No patient-specific imaging is connected for {region}. "
                "You can explore the registered models and their input requirements below.")
        st.caption("This does not indicate whether the organ is healthy or diseased.")
        render_model_library(patient=patient, scope=f"organ-{region}", initial_organ=region,
                             published_loader=load_patient_outputs)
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
        imaging_view = st.radio("Imaging view", ["Inspect imaging", "Recorded comparison", "Compare a radiomics feature"], horizontal=True,
                                key=f"imaging-view-{bid}")
        if imaging_view == "Recorded comparison":
            render_recorded_comparison(patient, bid)
            st.stop()
        idx = st.selectbox("Imaging study", range(len(patient.studies)), format_func=lambda i:
            f"{patient.studies[i].get('study_date', 'Unknown date')} · {patient.studies[i].get('series_description', 'Annotation')}",
            key=f"study-{bid}")
        study = patient.studies[idx]
        if imaging_view == "Compare a radiomics feature":
            from vht_feature_comparison import render_tcga_features
            render_tcga_features(study, ASSETS / "imaging_manifest.json", f"tcga-radiomics-{bid}-{idx}")
            st.stop()
        st.caption("Separate imaging context · acquisition date not aligned to clinical follow-up.")
        render_imaging_inspection(study,patient.studies,ASSETS/"data/dicom_source_scans",f"{bid}-{idx}")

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

            st.plotly_chart(timeline_figure(visible), width="stretch",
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
            st.dataframe(undated, width="stretch", hide_index=True)
    st.info("This timeline does not reconstruct tumor progression or infer a current disease state. "
            "Imaging acquisition dates and lakehouse publication timestamps are separate time references.")

elif page == "Clinical records":
    render_clinical_records(patient, bid)

elif page == "Predictions":
    section = st.radio("Prediction workspace", ["Model library", "Illustrative views"],
                       horizontal=True, key=f"prediction-workspace-{bid}")
    if section == "Model library":
        render_model_library(patient=patient, scope="patient-predictions",
                             published_loader=load_patient_outputs)
    else:
        st.caption("These visual demonstrations use invented prediction values; they are separate from the model library.")
        output_type = st.radio("Illustrative output", ["Lesion & treatment progression",
                              "Spatial field", "Metastatic progression"], horizontal=True,
                              key=f"illustrative-type-{bid}")
        if output_type == "Lesion & treatment progression":
            render_lesion_progression(patient, bid)
        elif output_type == "Spatial field":
            render_spatial_field_demo(patient, bid)
        else:
            render_metastatic_demo(patient, bid)

else:
    st.subheader("Publication and asset provenance")
    all_versions=index[index.participant_id.eq(pid)].sort_values(["published_at","bundle_id"],ascending=False)
    with st.expander("Publication history and comparison",expanded=True):
        st.caption("Publication timestamps represent data versions, not examination dates. Repeated versions must not be interpreted as disease progression.")
        st.dataframe([{"Publication":r.bundle_id[:12],"Published":r.published_at,
                       "Source":r.source_label or "GDC","Status":"Selected" if r.bundle_id==bid else "Available"}
                      for r in all_versions.itertuples(index=False)],width="stretch",hide_index=True)
        other_ids=[r.bundle_id for r in all_versions.itertuples(index=False) if r.bundle_id!=bid]
        if other_ids:
            other=st.selectbox("Compare selected publication against",other_ids,index=None,
                               format_func=lambda v:v[:12],key=f"compare-publication-{bid}")
            if other:
                try:
                    earlier=patient_view(str(ROOT),str(ASSETS),pid,other)
                    def summary_values(p):
                        return {item["label"]:item["value"] for item in p.summary["cards"]+p.summary["followup"]}
                    current_values,other_values=summary_values(patient),summary_values(earlier)
                    keys=list(dict.fromkeys([*current_values,*other_values]))
                    st.dataframe([{"Field":k,"Selected publication":str(current_values.get(k,"Not supplied")),
                                   "Comparison publication":str(other_values.get(k,"Not supplied")),
                                   "Difference":"Changed" if current_values.get(k)!=other_values.get(k) else "Same"} for k in keys],
                                 width="stretch",hide_index=True)
                    st.caption(f"Verified annotation sets: {len(patient.studies)} vs {len(earlier.studies)}. Differences describe source snapshots only.")
                except Exception as exc:
                    st.error(f"Comparison publication unavailable: {exc}")
    st.json(patient.provenance)
    st.dataframe(patient.asset_checks, width="stretch", hide_index=True)
