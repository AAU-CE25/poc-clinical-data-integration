"""Patient workspace sections for the retrospective I3LUNG release."""
from math import isfinite
from types import SimpleNamespace
from zipfile import BadZipFile, ZipFile
import plotly.graph_objects as go
import streamlit as st
from vht_i3lung import ENDPOINTS, VARIANTS, load_cohort, records
from vht_patient_workspace import RETROSPECTIVE, render_patient_header
from vht_workspace import (PATIENT_PAGE_LABELS, PATIENT_PAGES, render_prediction_selector, render_navigation,
                           clinical_summary_panel, availability_panel, prediction_options)


@st.cache_resource(max_entries=2, show_spinner="Reading I3LUNG cohort…")
def _load(data, results, signature):
    return load_cohort(data, results)


def _records(row):
    st.dataframe([{"Source field": k, "Recorded value": v or "Not recorded"} for k, v in row.items()
                  if k not in ("Subject", "SET", "CENTER")], hide_index=True, width="stretch")


def _outcome(endpoint, row):
    value = row.get(endpoint)
    if value not in ("0", "0.0", "1", "1.0"):
        return "Not recorded"
    yes = float(value) == 1
    if endpoint == "DCR":
        return "Disease control recorded" if yes else "No disease control recorded"
    return ("Alive at " if yes else "Did not survive to ") + endpoint.split("_")[1] + " months"


def _prediction_panel(scores, outcome, endpoints):
    scores = {e: scores[e] for e in endpoints if e in scores}
    st.caption("Each pair compares two models for the same subject and endpoint. Observed outcomes are listed separately.")
    rows = []
    fig = go.Figure()
    for i, (variant, label) in enumerate(VARIANTS.items()):
        present = [e for e in endpoints if e in scores]
        if present:
            fig.add_scatter(name=label, mode="markers", x=[scores[e][variant] * 100 for e in present],
                            y=[ENDPOINTS[e] for e in present], marker=dict(size=17 if i == 0 else 9,
                            symbol="circle-open" if i == 0 else "diamond", color=("#51c6be", "#eca550")[i]),
                            hovertemplate="%{y}: %{x:.1f}%<extra>%{fullData.name}</extra>")
    for e in endpoints:
        label = ENDPOINTS[e]
        pair = scores.get(e, {})
        rows.append({"Endpoint": label, **{name: f"{pair[v]:.1%}" if v in pair else "No published prediction"
                     for v, name in VARIANTS.items()}, "Difference (multimodal − clinical)": f"{100 * (pair[''] - pair['cb-only/']):+.1f} pp" if pair else "—", "Recorded outcome": _outcome(e, outcome)})
    if scores:
        fig.update_xaxes(title="Model-reported probability (%)", range=[-2, 102], tickvals=list(range(0,101,20)))
        fig.update_yaxes(categoryorder="array", categoryarray=[ENDPOINTS[e] for e in reversed(endpoints)])
        fig.update_layout(height=275, margin=dict(t=10,b=10), legend=dict(orientation="h",y=1.1))
        st.plotly_chart(fig, width="stretch")
    else:
        st.info("No published prediction for the selected endpoint(s) and subject in the loaded sample.")
    st.dataframe(rows, hide_index=True, width="stretch")


def render_i3lung(directory):
    data = directory / "I3LUNG_DATA.zip"
    results = directory / "i3lung_prediction_sample.zip"
    if not data.is_file():
        st.info(f"Place I3LUNG_DATA.zip in {directory} to open this cohort.")
        return
    if not results.is_file():
        results = None
        st.caption("Prediction sample not installed. Clinical records are available.")
    try:
        clinical, outcomes, genomics, features, scores = _load(data, results, tuple(
            (p.stat().st_size, p.stat().st_mtime_ns) for p in (data, results) if p))
    except (OSError, KeyError, ValueError, BadZipFile) as exc:
        st.error(f"Cannot read the I3LUNG release: {exc}")
        return
    paired = st.sidebar.checkbox("Only subjects with prediction results", value=bool(scores), key="i3-paired")
    ids = sorted(scores if paired else clinical, key=int)
    if not ids:
        st.info("No matching subjects. Clear the prediction filter to browse the cohort.")
        return
    st.sidebar.caption(f"{len(ids):,} of {len(clinical):,} subjects")
    if st.session_state.get("i3-subject") not in ids and "i3-subject" in st.session_state:
        st.session_state["i3-subject"] = None
    subject = st.sidebar.selectbox("Subject", ids, index=None, placeholder="Search or choose a subject",
                                   key="i3-subject", format_func=lambda s: f"I3LUNG · {s}")
    if subject is None:
        st.title("I3LUNG")
        st.info("Choose an I3LUNG subject to inspect the published release.")
        return
    cb, out = clinical[subject], outcomes.get(subject, {})
    render_patient_header(f"Subject {subject}", "I3LUNG", "Published release", RETROSPECTIVE)
    st.caption(f"Center {cb['CENTER']} · {cb['SET']} · durations and endpoints use the release's time references.")
    page = render_navigation("i3-page", PATIENT_PAGE_LABELS, sections=PATIENT_PAGES)
    if page == "Predictions":
        st.subheader("Models and outputs")
        survival, *illustrations = prediction_options()
        mode = render_prediction_selector(f"i3-prediction-{subject}", options=(
            survival, "Published disease control", *illustrations, "Model library",
        ))
        if mode in ("Published survival", "Published disease control"):
            st.subheader("Survival at fixed horizons" if mode == "Published survival" else "Disease control")
            st.caption("I3LUNG · MLEF · published model outputs")
            if mode == "Published survival":
                st.caption("Independent estimates at 6 and 24 months. No continuous survival curve was released in this sample.")
            _prediction_panel(scores.get(subject, {}), out,
                              ("OS_6", "OS_24") if mode == "Published survival" else ("DCR",))
        elif mode == "Model library":
            from vht_model_library import render_model_library

            # Namespace the release's subject ID; it is not a TCGA patient or a
            # lakehouse publication. Draft input values remain user supplied.
            context = SimpleNamespace(patient_id=f"I3LUNG:{subject}", cohort_id="I3LUNG",
                                      publication_id=None, simulated=False)
            st.caption("I3LUNG results remain under Published survival and Published disease control. "
                       "The catalog below prepares separate requests for future model execution.")
            render_model_library(patient=context, scope="i3lung", initial_organ="Lungs")
        else:
            reasons = {"Illustrative lesion & treatment progression": "No serial lesion measurements or treatment trajectories.",
                       "Illustrative spatial field": "No voxel grid, lesion mask, or spatial prediction field.",
                       "Illustrative metastatic progression": "Recorded sites at immunotherapy start are available in Overview. No future site-risk estimates."}
            st.info("Unavailable for this release. " + reasons[mode])
    elif page == "Overview":
        _overview(subject, cb, out, genomics, features, scores)
    elif page == "Clinical records":
        tables = {"Clinical and blood": cb, "Outcomes": out, "Genomics": genomics.get(subject)}
        st.subheader("Clinical source records")
        left, right = st.columns([1, 2])
        tables = {k:v for k,v in tables.items() if v}
        category = left.selectbox("Record category", ["All", *tables], key=f"i3-kind-{subject}")
        search = right.text_input("Search source fields or recorded values", key=f"i3-search-{subject}").strip().casefold()
        missing = st.checkbox("Only missing source values", key=f"i3-missing-{subject}")
        matches = {kind: {k:v for k,v in row.items() if k not in ("Subject", "SET", "CENTER")
                          and (not missing or not v) and search in f"{k} {v}".casefold()}
                   for kind,row in tables.items() if category in ("All", kind)}
        matches = {k:v for k,v in matches.items() if v}
        st.caption(f"{len(matches)} matching source records · {sum(map(len,matches.values()))} matching source fields")
        if not matches:
            st.info("No source records match the selected filters.")
        else:
            label = st.selectbox("Inspect source record", list(matches), key=f"i3-record-{subject}")
            with st.container(border=True):
                st.markdown(f"**{label} · Subject {subject}**")
                name = {"Clinical and blood":"cb.csv","Outcomes":"outcomes.csv","Genomics":"genomics.csv"}[label]
                st.caption(f"Source: {name} · Subject {subject}")
                _records(matches[label])
    elif page == "Imaging":
        _imaging(subject, data, features)
    elif page == "Timeline":
        _timeline(out, subject)
    else:
        st.subheader("Data provenance")
        st.markdown("[I3LUNG public release · Zenodo](https://zenodo.org/records/17535424)")
        st.write("Records are linked by the release’s Subject identifier. Prediction comparisons use MLEF, cohort C2, "
                 "CB_DP_PYRAD and its cb-only comparator, TEST and EXVAL exports.")
        st.caption("Scores come from y_proba; observed endpoints come from outcomes.csv. The dashboard does not run or train a model.")


def _number(value):
    try:
        v = float(value)
        return v if isfinite(v) else None
    except (ValueError, TypeError):
        return None


def _overview(subject, cb, out, genomics, features, scores):
    from vht_body import body_figure

    def flagged(prefix, labels):
        return ", ".join(label for key, label in labels if _number(cb.get(prefix + key)) == 1) or "Not specified"

    def item(label, value):
        display = str(value) if value not in ("", None) else "Not recorded"
        if label.startswith("Age") and display.startswith(">"):
            display = "Over " + display[1:].strip()
        return {"label": label, "value": display}

    availability_panel([
        ("Clinical and blood", "Available"), ("Genomics", "Available" if subject in genomics else "No row"),
        ("Derived feature tables", f"{sum(subject in ids for ids in features.values())} / {len(features)}"),
        ("Published endpoints", f"{len(scores.get(subject, {}))} / 3")])
    left, right = st.columns([1, 1.65])
    with left, st.container(border=True):
        st.markdown("**Anatomical overview**")
        st.caption("Generic anatomical reference · no patient geometry in this release.")
        st.plotly_chart(body_figure(0, theme=st.get_option("theme.base") or "dark"),
                        key="i3-body", width="stretch", config={"displayModeBar": False})
        st.button("Inspect imaging-derived features", width="stretch",
                  on_click=lambda: st.session_state.update({"i3-page": "Imaging"}))
        flags = {k.removesuffix(" METS AT IO START").capitalize(): _number(v) for k,v in cb.items()
                 if k.endswith(" METS AT IO START")}
        present = [site for site,value in flags.items() if value == 1]
        st.markdown("**Recorded metastatic sites at immunotherapy start**")
        st.text(", ".join(present) if present else "No site marked present")
        with st.expander("Inspect site records"):
            st.dataframe([{"Site field":site,"Source flag":{0:"No",1:"Yes"}.get(value,"Not recorded")}
                          for site,value in flags.items()], hide_index=True, width="stretch")
    with right:
        clinical_summary_panel([
            ("Recorded clinical context", [
                item("Age at diagnosis", cb.get("AGE AT DIAGNOSIS")),
                item("Histology", flagged("HISTOLOGY ", [("SQUAMOUS","Squamous"), ("ADENOCARCINOMA","Adenocarcinoma"), ("OTHER","Other")])),
                item("Smoking history", flagged("SMOKING ", [("FORMER","Former smoker"),("CURRENT","Current smoker"),("NEVER","Never smoked")])),
                item("Smoking exposure (pack-years)", cb.get("SMOKING PACKSYEAR"))]),
            ("Treatment context", [item("Age at immunotherapy start", cb.get("AGE AT IO START")),
                                   item("Recorded immunotherapy line", cb.get("IO LINE")),
                                   item("ECOG performance status", cb.get("ECOG PS"))]),
            ("Recorded outcomes", [item(ENDPOINTS[e], _outcome(e, out)) for e in ENDPOINTS])],
            "These are retrospective records. Published model estimates are in Predictions.")


def _timeline(out, subject):
    st.subheader("Recorded clinical events")
    st.caption("I3LUNG reports endpoint durations in months; it does not supply a dated visit or scan history.")
    with st.container(border=True):
        st.markdown("**Endpoint durations**")
        st.caption("Each row shows a separately reported duration in months. Markers describe the source event flag.")
        fig = go.Figure()
        groups = [("OS MONTHS","DEATH EVENT","Overall survival"),
                  ("PFS MONTHS","PROGRESSION EVENT","Progression-free survival"),
                  ("TTF MONTHS","THERAPY END EVENT","Time to treatment failure")]
        labels = [g[2] for g in groups]
        chosen = st.multiselect("Event categories", labels, default=labels, key=f"i3-events-{subject}")
        details = {}
        missing = []
        for field, event, name in groups:
            if name not in chosen:
                continue
            months = _number(out.get(field))
            if months is None or months < 0:
                missing.append(name)
                continue
            flag = _number(out.get(event))
            status, symbol = {1:("Event recorded","diamond"), 0:("No event recorded","circle-open")}.get(
                flag, ("Event status unknown","square-open"))
            fig.add_scatter(x=[0, months], y=[name, name], mode="lines+markers",
                            line=dict(color="#51b8b0"), marker=dict(size=[0,12],symbol=symbol),
                            name=name, hovertemplate=f"{months:.1f} months · {status}<extra>{name}</extra>")
            details[name] = (months, status, field, event)
        if fig.data:
            fig.update_layout(height=220, showlegend=False, margin=dict(t=8,b=10))
            fig.update_xaxes(title="Recorded duration (months)", rangemode="tozero")
            st.plotly_chart(fig, width="stretch")
            selected = st.selectbox("Inspect recorded endpoint", list(details), key=f"i3-event-{subject}")
            months, status, field, flag = details[selected]
            st.write(f"{selected}: {months:.1f} months · {status}")
            st.caption(f"Source: outcomes.csv · Subject {subject} · {field} / {flag}")
        elif not chosen:
            st.info("Select an event category to inspect its duration.")
        if missing:
            st.caption("No usable duration: " + ", ".join(missing))


@st.cache_resource(max_entries=2, show_spinner=False)
def _radiomics(path, signature):
    with ZipFile(path) as archive:
        return {r["Subject"]: r for r in records(archive, "I3LUNG_DATA/pyradiomics.csv")}


def _imaging(subject, data, features):
    st.subheader("Imaging workspace")
    availability_panel([(label, "Available" if subject in features[label] else "No row")
                        for label in ("Radiomics", "Imaging embeddings")])
    st.caption("The release supplies numerical features, without the source scans or lesion masks.")
    view = st.radio("Imaging view", ["Inspect imaging", "Compare a radiomics feature"],
                    horizontal=True, key=f"i3-imaging-view-{subject}")
    if subject not in features["Radiomics"]:
        st.info("No radiomics record for this subject.")
        return
    from vht_feature_comparison import render_feature_panel
    table = _radiomics(data, (data.stat().st_size, data.stat().st_mtime_ns))
    row = table[subject]
    values = {k: _number(v) for k,v in row.items() if k not in ("Subject", "CENTER", "SET")}
    if view == "Inspect imaging":
        with st.container(border=True):
            st.markdown("**Recorded imaging measurements**")
            st.caption(f"Subject {subject} · pyradiomics.csv · {sum(v is not None for v in values.values())} numeric measurements")
            query = st.text_input("Search measurements", key=f"i3-imaging-search-{subject}").strip().casefold()
            fields = [{"Feature": key, "Recorded value": row[key] or "Not recorded"}
                      for key in values if query in key.casefold()]
            if fields:
                st.dataframe(fields, hide_index=True, width="stretch")
            else:
                st.info("No measurements match your search.")
        return

    def reference(key):
        return [v for sid,r in table.items() if sid != subject and (v := _number(r[key])) is not None]
    render_feature_panel(subject, values, reference, "I3LUNG", "Released feature values from pyradiomics.csv",
                         f"i3-radiomics-{subject}")
