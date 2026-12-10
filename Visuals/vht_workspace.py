"""Shared presentation components for the observed and replay patient workspaces."""
from pathlib import Path
from html import escape
import streamlit as st

PAGES = ("Overview","Imaging","Timeline","Clinical records","Predictions","Provenance")
PATIENT_PAGES = ("Overview", "Timeline", "Imaging", "Clinical records", "Predictions", "Provenance")
PATIENT_PAGE_LABELS = {"Timeline": "Evolution", "Imaging": "Anatomy and imaging", "Clinical records": "Clinical evidence",
                       "Predictions": "Models and outputs", "Provenance": "History and provenance"}

def render_navigation(key, labels=None, *, sections=PAGES):
    if st.session_state.get(key) not in sections:
        st.session_state[key] = sections[0]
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
        return st.radio("Patient section", sections, horizontal=True, key=key, label_visibility="collapsed",
                        format_func=lambda page: labels.get(page, page) if labels else page)


def prediction_options(synthetic=False):
    return ("Illustrative survival" if synthetic else "Published survival",
            "Illustrative lesion & treatment progression",
            "Illustrative spatial field","Illustrative metastatic progression")


def render_prediction_selector(key, synthetic=False, *, options=None):
    """Preserve the selection independently of the temporary radio widget."""
    if options is None:
        options = prediction_options(synthetic)
    stored_key=f"{key}-stored"
    selected=st.session_state.get(stored_key,options[0])
    if selected not in options:
        selected=options[0]
    st.session_state[key]=selected
    def remember():
        st.session_state[stored_key]=st.session_state[key]
    value=st.radio("Output type",options,horizontal=True,key=key,on_change=remember)
    st.session_state[stored_key]=value
    return value


def availability_panel(values):
    cells="".join(f'<div style="min-width:0"><div style="font-size:.72rem;opacity:.72">{escape(str(label))}</div>'
                  f'<div style="font-size:.85rem;font-weight:600;line-height:1.35">{escape(str(value))}</div></div>'
                  for label,value in values)
    st.markdown('<div style="border:1px solid rgba(128,128,128,.25);border-radius:8px;padding:.65rem .8rem">'
                '<div style="font-size:.76rem;font-weight:650;margin-bottom:.35rem">Data availability</div>'
                '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:.5rem 1rem">'
                +cells+'</div></div>',unsafe_allow_html=True)


def anatomical_overview(count,caption,key,on_select,on_open):
    from vht_body import body_figure
    with st.container(border=True):
        st.markdown("**Anatomical overview**")
        st.caption("Generic anatomical navigation map · not patient geometry.")
        st.plotly_chart(body_figure(count,theme=st.get_option("theme.base") or "dark"),width="stretch",
                        key=key,on_select=on_select,selection_mode="points",config={"displayModeBar":False})
        st.caption(caption)
        st.button("Inspect thoracic imaging",on_click=on_open,width="stretch")
        st.caption("Organ markers indicate data availability. Gray does not indicate health.")


def clinical_summary_panel(sections,caption):
    with st.container(border=True):
        st.markdown("**Clinical summary**")
        for heading,items in sections:
            if not items:
                continue
            st.caption(heading)
            for start in range(0,len(items),2):
                for col,item in zip(st.columns(2),items[start:start+2]):
                    with col,st.container(border=True):
                        st.caption(item["label"])
                        st.write(item["value"])
                        if item.get("note"):
                            st.caption(item["note"])
        st.caption(caption)


@st.fragment
def render_annotation_inspection(study,roles,scope):
    from vht_anatomy_viewer import inspect_role,ROLES
    with st.expander("Annotation inspection and mesh details"):
        if roles:
            role=st.selectbox("Inspect annotation",roles,format_func=ROLES.get,key=f"inspect-role-{scope}")
            try:
                info=inspect_role(study,role)
                with st.container(border=True):
                    c1,c2=st.columns(2)
                    c1.metric("Mesh vertices",f"{info['vertices']:,}")
                    c2.metric("Mesh triangles",f"{info['triangles']:,}")
                    if info["segments"]:
                        st.dataframe(info["segments"],width="stretch",hide_index=True)
                    else:
                        st.info("No per-segment preparation metadata was published.")
                    st.caption("Counts describe prepared mesh and source masks, not individual lesions or clinical volumes.")
            except Exception as exc:
                st.error(f"Annotation metadata unavailable: {exc}")


def render_imaging_inspection(study,studies,scan_root,scope):
    import streamlit.components.v1 as components
    from vht_anatomy_viewer import viewer_html,available_roles
    from vht_scan_viewer import render_scan_viewer
    from vht_fusion_viewer import find_fusion_pairs,render_fusion_viewer
    from vht_linked_viewer import render_linked_viewer,render_imaging_inventory,mpr_panel_header
    from vht_imaging import study_description
    context = (scope, study["study_uid"], study["seg_sop_uid"])
    if st.session_state.get("vht-imaging-context") != context:
        st.session_state.pop("vht-linked-position", None)
        st.session_state["vht-imaging-context"] = context
    layout=st.radio("Imaging workspace",["Independent viewers","Linked 2D / 3D"],horizontal=True,key=f"workspace-{scope}")
    if layout=="Linked 2D / 3D":
        render_linked_viewer(study,studies,scan_root,scope)
    else:
        with st.container(border=True):
            mpr_panel_header("3D anatomy","Interactive")
            try:
                components.html(viewer_html(study,theme=st.get_option("theme.base")),height=660,scrolling=True)
            except Exception as exc:
                st.error(f"Could not render verified surface: {exc}")
        pairs=find_fusion_pairs(study,studies,scan_root)
        mode=st.radio("Imaging display mode",["Source scan","PET/CT fusion"],horizontal=True,key=f"imaging-mode-{scope}") if pairs else "Source scan"
        with st.container(border=True):
            if mode=="PET/CT fusion":
                idx=st.selectbox("Compatible CT/PET pair",range(len(pairs)),format_func=lambda i:f"CT/PET pair {i+1}",key=f"fusion-pair-{scope}")
                render_fusion_viewer(*pairs[idx],f"{scope}-{idx}")
            else:
                render_scan_viewer(study,scan_root,scope)
    render_imaging_inventory(study,studies,scan_root)
    render_annotation_inspection(study,available_roles(study),scope)
    with st.expander("Imaging source and interpretation"):
        st.markdown(study_description(study),unsafe_allow_html=True)
