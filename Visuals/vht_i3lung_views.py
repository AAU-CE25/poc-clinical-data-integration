"""Patient browser pages for the retrospective I3LUNG release."""
from zipfile import BadZipFile
import plotly.graph_objects as go
import streamlit as st
from vht_i3lung import ENDPOINTS, VARIANTS, load_cohort
from vht_workspace import render_navigation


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


def _prediction_panel(scores, outcome):
    st.subheader("Published endpoint predictions")
    st.caption("Each pair compares two models for the same subject and endpoint. Observed outcomes are listed separately.")
    rows = []
    fig = go.Figure()
    for i, (variant, label) in enumerate(VARIANTS.items()):
        endpoints = [e for e in ENDPOINTS if e in scores]
        if endpoints:
            fig.add_scatter(name=label, mode="markers", x=[scores[e][variant] * 100 for e in endpoints],
                            y=[ENDPOINTS[e] for e in endpoints], marker=dict(size=17 if i == 0 else 9,
                            symbol="circle-open" if i == 0 else "diamond", color=("#51c6be", "#eca550")[i]),
                            hovertemplate="%{y}: %{x:.1f}%<extra>%{fullData.name}</extra>")
    for e, label in ENDPOINTS.items():
        pair = scores.get(e, {})
        rows.append({"Endpoint": label, **{name: f"{pair[v]:.1%}" if v in pair else "No published prediction"
                     for v, name in VARIANTS.items()}, "Recorded outcome": _outcome(e, outcome)})
    if scores:
        fig.update_xaxes(title="Model-reported probability (%)", range=[-2, 102], tickvals=list(range(0,101,20)))
        fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(list(ENDPOINTS.values()))))
        fig.update_layout(height=275, margin=dict(t=10,b=10), legend=dict(orientation="h",y=1.1))
        st.plotly_chart(fig, width="stretch")
    else:
        st.info("No published prediction for this subject in the loaded sample.")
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
    subject = st.sidebar.selectbox("Subject", ids, index=ids.index("105") if "105" in ids else 0,
                                   key="i3-subject", format_func=lambda s: f"I3LUNG · {s}")
    cb, out = clinical[subject], outcomes.get(subject, {})
    page = render_navigation("i3-page")
    st.caption(f"I3LUNG · Subject {subject} · Center {cb['CENTER']} · {cb['SET']}")
    if page == "Predictions":
        _prediction_panel(scores.get(subject, {}), out)
    elif page == "Overview":
        st.subheader("Patient overview")
        a,b,c = st.columns(3)
        a.metric("Age at diagnosis", cb.get("AGE AT DIAGNOSIS") or "Not recorded")
        b.metric("ECOG performance status", cb.get("ECOG PS") or "Not recorded")
        c.metric("Paired prediction endpoints", f"{len(scores.get(subject, {}))} / 3")
        st.markdown("**Available records**")
        st.write(" · ".join(["Clinical and blood"] + (["Outcomes"] if out else []) +
                 (["Genomics"] if subject in genomics else []) + [k for k,v in features.items() if subject in v]))
        st.caption("Availability indicates a subject row in the source table; individual fields may be missing.")
    elif page == "Clinical records":
        tables = {"Clinical and blood": cb, "Outcomes": out, "Genomics": genomics.get(subject)}
        label = st.radio("Record type", [k for k,v in tables.items() if v], horizontal=True)
        _records(tables[label])
    elif page == "Imaging":
        st.subheader("Imaging-derived data")
        for label in ("Radiomics", "Imaging embeddings"):
            st.write(f"{label}: " + ("available" if subject in features[label] else "not supplied"))
        st.caption("The release supplies extracted features. It contains no CT/PET images or segmentation surfaces to display.")
    elif page == "Timeline":
        st.subheader("Recorded follow-up")
        st.caption("The release reports durations in months; it does not supply a dated sequence of scans or visits.")
        _records({k:out.get(k) for k in ("OS MONTHS", "PFS MONTHS", "TTF MONTHS")})
    else:
        st.subheader("Data provenance")
        st.markdown("[I3LUNG public release · Zenodo](https://zenodo.org/records/17535424)")
        st.write("Records are linked by the release’s Subject identifier. Prediction comparisons use MLEF, cohort C2, "
                 "CB_DP_PYRAD and its cb-only comparator, TEST and EXVAL exports.")
        st.caption("Scores come from y_proba; observed endpoints come from outcomes.csv. The dashboard does not run or train a model.")
