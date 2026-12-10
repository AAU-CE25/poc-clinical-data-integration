"""Standalone research dashboard. Launch with python -m streamlit run vht_app.py."""
from importlib.util import find_spec
from pathlib import Path
import os

import streamlit as st

from vht_model_library import render_model_library
from vht_patient_workspace import consume_transition, enter_workspace, render_patient_workspace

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

transition = consume_transition(ASSETS, ROOT)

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

enter_workspace(workspace)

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

render_patient_workspace(ASSETS, ROOT, has_replay=has_replay, has_archive=has_archive,
                         has_publications=has_publications, transition=transition)
