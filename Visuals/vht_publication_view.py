"""Browse retrospective TCGA publications under a source-specific case binding."""
import streamlit as st

from vht_data_source import IsolatedLakehouseDataSource
from vht_body import REGIONS
from vht_timeline import timeline_figure, COLORS
from vht_model_library import render_model_library
from vht_patient_workspace import PublicationCase, RETROSPECTIVE, render_patient_header

from vht_workspace import (PATIENT_PAGE_LABELS, PATIENT_PAGES, render_navigation, availability_panel, anatomical_overview,
                           clinical_summary_panel, render_imaging_inspection)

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
        ("Archived Cox output", model),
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


def _case(root, row):
    return PublicationCase(str(root), row.project_id, row.participant_id, row.bundle_id, row.source_label)


def _select_publication(index, root):
    cohort = st.selectbox("Cohort", ["All TCGA", "TCGA-LUAD", "TCGA-LUSC"], key="tcga-cohort")
    source = st.radio("Publication source", ["GDC publications", "Simulated clinic publications"], key="tcga-source")
    rows = index[index.source_label.eq("") if source == "GDC publications" else index.source_label.ne("")]
    if cohort != "All TCGA":
        rows = rows[rows.project_id.eq(cohort)]
    if st.checkbox("Only publications declaring 3D assets"):
        rows = rows[rows.has_declared_model]
    search = st.text_input("Search patient ID").strip().upper()
    if search:
        rows = rows[rows.participant_id.str.contains(search, regex=False)]
    st.caption(f"{rows.participant_id.nunique():,} patients · {len(rows):,} publications")
    if rows.empty:
        st.caption("No patients match the current filters.")
    pid = st.selectbox("Patient", sorted(rows.participant_id.unique()), index=None,
                       key=f"tcga-patient-{cohort}-{source}-{root}", placeholder="Choose patient")
    if pid is None:
        return None
    available = rows[rows.participant_id.eq(pid)].sort_values(["published_at", "bundle_id"], ascending=False)
    cases = {row.bundle_id: _case(root, row) for row in available.itertuples(index=False)}
    if not cases:
        return None
    newest = next(iter(cases))
    labels = {
        row.bundle_id: f"{'Latest listed · ' if row.bundle_id == newest else 'Earlier · '}{row.published_at}"
        f" · {row.source_label or 'GDC'} · {row.bundle_id[:12]}"
        for row in available.itertuples(index=False)
    }
    bid = st.selectbox("Publication", list(labels), format_func=labels.get,
                       index=0 if len(labels) == 1 else None,
                       key=f"publication-{pid}-{cohort}-{source}-{root}", placeholder="Choose publication")
    return cases.get(bid)


def render_publication(assets, root, *, bound=None, page=None, open_replay=None):
    context = st.container()
    if bound is None:
        context.caption("TCGA publications · Retrospective review")
    else:
        with context:
            render_patient_header(bound.patient, bound.cohort, "GDC publication", RETROSPECTIVE)
    if bound is not None and (bound.root != str(root) or not bound.allows_replay):
        st.warning("The publication binding no longer matches the active source.")
        return
    # These dependencies are only needed by the TCGA publication views.
    try:
        from vht_imaging import read_surface
        from vht_anatomy_viewer import clear_viewer_cache
        from vht_prediction_views import render_spatial_field_demo, patient_spatial_geometry
        from vht_progression_views import (render_recorded_comparison, render_lesion_progression,
                                           render_metastatic_demo)
    except ImportError as exc:
        st.error(f"TCGA publication exploration needs the full Visuals/requirements.txt environment: {exc}")
        return

    def refresh_publications():
        publication_index.clear()
        patient_view.clear()
        published_predictions.clear()
        read_surface.cache_clear()
        clear_viewer_cache()
        patient_spatial_geometry.clear()

    with st.sidebar:
        try:
            index = publication_index(str(root), str(assets))
        except Exception as exc:
            st.error(f"Cannot read publications: {exc}")
            st.button("Refresh publications", on_click=refresh_publications)
            return
        selected = bound if bound is not None else _select_publication(index, root)
        st.button("Refresh publications", on_click=refresh_publications)

    if selected is None:
        st.session_state.pop("active_patient_selection", None)
        st.title("TCGA publications")
        st.caption("Choose a patient and publication version to inspect clinical evidence, imaging and model outputs.")
        return

    pid, bid = selected.patient, selected.publication
    matches = index[index.bundle_id.eq(bid)]
    if len(matches) != 1 or _case(root, next(matches.itertuples(index=False))) != selected:
        st.warning("The selected publication is unavailable or its source identity changed.")
        return
    version = next(matches.itertuples(index=False))
    try:
        with st.spinner("Reading selected patient publication"):
            patient = patient_view(str(root), str(assets), pid, bid)
        if not selected.matches(patient):
            raise ValueError("Loaded publication does not match the selected patient and source.")
    except Exception as exc:
        st.error(f"Cannot load this publication: {exc}")
        return

    if st.session_state.get("active_patient_selection") != selected or page is not None:
        st.session_state["active_patient_selection"] = selected
        st.session_state["patient_view_page"] = page or "Overview"
        st.session_state["anatomical_region"] = "Lungs"
    st.session_state["vht-publication-case"] = selected
    with context:
        if bound is None:
            render_patient_header(pid, patient.cohort_id, selected.source_label or "GDC publication", RETROSPECTIVE)
        st.caption(f"Publication version {version.published_at}")
    if patient.simulated:
        st.info("Simulated clinic export · recorded values reflect the fixture's publication.")
    elif open_replay and selected.allows_replay:
        if st.sidebar.button("Open cutoff-restricted replay", key=f"open-replay-{bid}"):
            open_replay(selected)
    elif bound is None and selected.allows_replay:
        st.sidebar.caption("Frozen LUAD replay requires the replay package and source archive.")
    elif bound is None:
        st.sidebar.caption("Frozen replay and archived Cox outputs apply to real TCGA-LUAD cases.")


    def load_patient_outputs(selected_patient):
        return published_predictions(str(root), str(assets), selected_patient.patient_id,
                                     selected_patient.publication_id, selected_patient.cohort_id,
                                     selected_patient.simulated, selected_patient)


    page = render_navigation("patient_view_page", PATIENT_PAGE_LABELS, sections=PATIENT_PAGES)

    if page == "Overview":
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
        st.subheader("Anatomy and imaging")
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
                return
            idx = st.selectbox("Imaging study", range(len(patient.studies)), format_func=lambda i:
                f"{patient.studies[i].get('study_date', 'Unknown date')} · {patient.studies[i].get('series_description', 'Annotation')}",
                key=f"study-{bid}")
            study = patient.studies[idx]
            if imaging_view == "Compare a radiomics feature":
                from vht_feature_comparison import render_tcga_features
                render_tcga_features(study, assets / "imaging_manifest.json", f"tcga-radiomics-{bid}-{idx}")
                return
            st.caption("Separate imaging context · acquisition date not aligned to clinical follow-up.")
            render_imaging_inspection(study,patient.studies,assets/"data/dicom_source_scans",f"{bid}-{idx}")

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
        all_versions = index[index.participant_id.eq(pid) & index.project_id.eq(selected.cohort)
                             & index.source_label.eq(selected.source_label)].sort_values(
                                 ["published_at", "bundle_id"], ascending=False)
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
                        earlier=patient_view(str(root),str(assets),pid,other)
                        other_row = next(all_versions[all_versions.bundle_id.eq(other)].itertuples(index=False))
                        if not _case(root, other_row).matches(earlier):
                            raise ValueError("Comparison publication has a different patient or source identity.")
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
