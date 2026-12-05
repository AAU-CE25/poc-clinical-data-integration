"""Standalone research dashboard. Launch with python -m streamlit run vht_app.py."""
from pathlib import Path
import os

import streamlit as st
import streamlit.components.v1 as components

from vht_data_source import IsolatedLakehouseDataSource
from vht_imaging import study_description, read_surface
from vht_anatomy_viewer import ROLES, available_roles, viewer_html, inspect_role, clear_viewer_cache
from vht_body import body_figure, REGIONS
from vht_timeline import timeline_figure, COLORS
from vht_scan_viewer import render_scan_viewer
from vht_fusion_viewer import find_fusion_pairs, render_fusion_viewer
from vht_linked_viewer import render_linked_viewer, render_imaging_inventory, mpr_panel_header
from vht_prediction_views import (render_prediction_output,
                                  render_spatial_field_demo, patient_spatial_geometry)

from vht_progression_views import (render_recorded_comparison, render_lesion_progression, render_metastatic_demo)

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


@st.cache_data(show_spinner=False, max_entries=32)
def published_predictions(root, assets, patient_id, publication_id, cohort_id, simulated, _patient):
    """Reuse the read-only prediction worker result for this publication."""
    return IsolatedLakehouseDataSource(root, assets).predictions(_patient)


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
                        st.dataframe(info["segments"], width="stretch", hide_index=True)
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
            st.plotly_chart(body_figure(len(patient.studies), theme=st.get_option("theme.base") or "dark"), width="stretch",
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
        imaging_view = st.radio("Imaging view", ["Inspect imaging", "Recorded comparison"], horizontal=True,
                                key=f"imaging-view-{bid}")
        if imaging_view == "Recorded comparison":
            render_recorded_comparison(patient, bid)
            st.stop()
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
    st.subheader("Prediction visualization")
    output_type = st.radio("Output type", ["Published survival", "Illustrative lesion & treatment progression", "Illustrative spatial field", "Illustrative metastatic progression"],
                           horizontal=True, key=f"prediction-type-{bid}")
    if output_type == "Illustrative lesion & treatment progression":
        render_lesion_progression(patient, bid)
    elif output_type == "Illustrative spatial field":
        render_spatial_field_demo(patient, bid)
    elif output_type == "Illustrative metastatic progression":
        render_metastatic_demo(patient, bid)
    else:
        st.subheader("Overall survival · published model output")
        if patient.simulated:
            st.info("Published predictions are withheld for simulated clinic publications.")
        elif patient.cohort_id != "TCGA-LUAD":
            st.info("The currently integrated survival model does not cover this cohort.")
        else:
            try:
                predictions = published_predictions(str(ROOT), str(ASSETS), patient.patient_id,
                                                    patient.publication_id, patient.cohort_id, patient.simulated, patient)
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
    st.dataframe(patient.asset_checks, width="stretch", hide_index=True)
