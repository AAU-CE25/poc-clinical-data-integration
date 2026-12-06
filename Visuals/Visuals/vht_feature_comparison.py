"""Patient feature inspection with an optional, source-specific reference distribution."""
import json
from math import isfinite, prod
import plotly.graph_objects as go
import streamlit as st


def render_feature_panel(subject, features, reference, cohort, source, scope):
    """features: display label -> numeric value or None; reference(label) excludes subject."""
    if not features:
        st.info("No comparable measurements are available for this selection.")
        return
    with st.container(border=True):
        st.markdown("**Compare a radiomics feature**")
        feature = st.selectbox("Feature", list(features), key=f"{scope}-feature")
        value = features[feature]
        if value is None:
            st.info("No recorded numeric value for the selected feature.")
            return
        st.metric("Recorded value", f"{value:,.6g}")
        st.caption(f"Subject {subject} · {source}")
        if not st.toggle(f"Compare with other {cohort} subjects", key=f"{scope}-compare"):
            return
        others = reference(feature)
        if not others:
            st.info("No other subjects have a matching measurement in this reference set.")
            return
        fig = go.Figure(go.Histogram(x=others, nbinsx=min(45,len(others)), marker_color="#589fa2"))
        fig.add_vline(x=value, line_color="#e8a34f", annotation_text="Selected subject")
        fig.update_layout(height=280, margin=dict(t=28,b=8), xaxis_title=feature, yaxis_title="Other subjects")
        st.plotly_chart(fig, width="stretch")
        st.caption(f"{len(others):,} other subjects · descriptive comparison, not a clinical reference range.")


def segment_values(study):
    prep = study.get("preparation", {})
    spacing = prep.get("spacing_mm") or []
    if study.get("units") != "mm" or len(spacing) != 3 or not all(isinstance(v,(float,int)) and isfinite(v) and v>0 for v in spacing):
        return {}
    values = {}
    for seg in prep.get("segments", []):
        count = seg.get("positive_voxels")
        role = seg.get("role")
        if role not in ("lung","tumour","nodule") or not isinstance(count,int) or count <= 0:
            continue
        label = f"{seg['label']} · annotated volume (cm³)"
        values[label] = count * prod(spacing) / 1000
    return values


def tcga_reference(study, feature, studies):
    result = {}
    for other in sorted(studies, key=lambda x:(x.get("study_date") or "99999999", x.get("seg_sop_uid",""))):
        sid = other.get("patient_id")
        if (not sid or sid == study["patient_id"] or sid in result or
                not study.get("algorithm") or other.get("algorithm") != study["algorithm"] or
                other.get("cohort_id") != study["cohort_id"]):
            continue
        value = segment_values(other).get(feature)
        if value is not None:
            result[sid] = value
    return list(result.values())


def render_tcga_features(study, path, scope):
    def reference(feature):
        if not path.is_file():
            return []
        return tcga_reference(study, feature, json.loads(path.read_text(encoding="utf-8"))["studies"])
    render_feature_panel(study["patient_id"], segment_values(study), reference, study["cohort_id"],
                         "Native segmentation voxel count × grid voxel volume. Includes all components of the selected label.",
                         scope)
    st.caption("Reference: local imaging manifest, same cohort, annotation algorithm and label. "
               "One earliest eligible study per other patient. Scan-intensity features are not computed here.")
