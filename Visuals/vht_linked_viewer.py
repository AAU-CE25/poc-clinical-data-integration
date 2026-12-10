"""Linked research imaging workspace. Geometry is in patient-space millimetres."""
import json
import base64
import io
from contextlib import nullcontext
from pathlib import Path
import uuid
from types import SimpleNamespace
import numpy as np
import pydicom
import streamlit as st
import streamlit.components.v1 as components
import plotly.graph_objects as go
import matplotlib as mpl
from scipy.ndimage import binary_erosion, binary_dilation, label as component_label, find_objects
from PIL import Image, ImageDraw

from vht_anatomy_viewer import enhanced_figure, CAMERAS, _camera
from vht_scan_viewer import index_source_scans, load_scan_study, read_scan_slice
from vht_fusion_viewer import find_fusion_pairs, load_fusion_pair, load_fused_slice, series_metadata, validate_grid, load_candidate

MPR_COLORS = {"Axial": "#f4b942", "Coronal": "#36e17b", "Sagittal": "#57c4ff"}
MPR_ANATOMY_COLOR = "#a58bd4"
MPR_PANEL_HEIGHT = 300
MPR_CONTROLS_HEIGHT = 740
MPR_PANEL_SUBTITLE = {"3D anatomy": "Segmentation surfaces", "Axial": "Transverse",
                      "Coronal": "Frontal", "Sagittal": "Side"}


def mpr_panel_header(name, detail):
    """Match the color coding in the MPR controls and reference lines."""
    color = MPR_COLORS.get(name, MPR_ANATOMY_COLOR)
    subtitle = MPR_PANEL_SUBTITLE[name]
    st.markdown(
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:.5rem;'
        f'border-bottom:1px solid rgba(128,128,128,.2);padding:0 0 .5rem;min-height:2rem">'
        f'<div style="display:flex;align-items:center;gap:.5rem">'
        f'<span style="width:9px;height:9px;border-radius:50%;background:{color};flex:none"></span>'
        f'<div><div style="font-weight:650;font-size:1rem;line-height:1.1">{name}</div>'
        f'<div style="font-size:.72rem;opacity:.65;margin-top:.18rem">{subtitle}</div></div></div>'
        f'<span style="font-size:.73rem;line-height:1.2;border:1px solid rgba(128,128,128,.25);'
        f'border-radius:5px;padding:.25rem .4rem;white-space:nowrap;opacity:.85">{detail}</span>'
        f'</div>', unsafe_allow_html=True)


def mpr_panel_styles(panel_height=MPR_PANEL_HEIGHT):
    # Keep scan proportions while fitting every viewport to the same height.
    st.markdown(f"""
    <style>
    [class*="st-key-vht-mpr-view-"] [data-testid="stImage"] {{
        width: 100% !important;
        background: #080b10;
        border-radius: 6px;
        overflow: hidden;
        display: flex !important;
        justify-content: center !important;
    }}
    [class*="st-key-vht-mpr-view-"] [data-testid="stImage"] > div {{
        width: 100% !important;
        display: flex !important;
        justify-content: center !important;
    }}
    [class*="st-key-vht-mpr-view-"] [data-testid="stImage"] img {{
        display: block;
        width: 100% !important;
        height: {panel_height}px !important;
        object-fit: contain !important;
    }}
    [class*="st-key-vht-mpr-view-"] iframe {{
        display: block;
        border-radius: 6px;
    }}
    </style>
    """, unsafe_allow_html=True)


COLORS = {"lung": "#568da5", "nodule": "#8746bc", "tumor": "#d64e2a", "tumour": "#d64e2a"}


def plane_geometry(header, study, registration=None, transform=None):
    """Return scan pixel-edge corners in the selected mesh's RAS frame."""
    if str(header.PatientID) != str(study["patient_id"]) or str(header.StudyInstanceUID) != str(study["study_uid"]):
        raise ValueError("Selected slice and surface identity differ")
    origin = np.asarray(header.ImagePositionPatient, dtype=float)
    orientation = np.asarray(header.ImageOrientationPatient, dtype=float)
    spacing = np.asarray(header.PixelSpacing, dtype=float)
    if (origin.shape != (3,) or orientation.shape != (6,) or spacing.shape != (2,)
            or not np.isfinite(np.r_[origin, orientation, spacing]).all()
            or np.any(spacing <= 0) or header.Rows <= 0 or header.Columns <= 0):
        raise ValueError("Invalid slice geometry")
    row, col = orientation[:3], orientation[3:]
    if not np.allclose([np.linalg.norm(row), np.linalg.norm(col), row @ col], [1, 1, 0], atol=.001):
        raise ValueError("Invalid slice orientation")
    corners = np.array([
        origin + c * spacing[1] * row + r * spacing[0] * col
        for r, c in [(-.5, -.5), (-.5, header.Columns-.5),
                     (header.Rows-.5, header.Columns-.5), (header.Rows-.5, -.5)]
    ])
    mesh_frame = str(study["frame_of_reference_uid"])
    slice_frame = str(header.FrameOfReferenceUID)
    if slice_frame != mesh_frame:
        if (registration is None or transform is None
                or str(header.SeriesInstanceUID) != registration["fixed_series_uid"]
                or slice_frame != registration["fixed_frame_uid"]
                or mesh_frame != registration["moving_frame_uid"]
                or str(header.PatientID) != registration["patient_id"]
                or registration["transform_direction"] != "Fixed CT to moving PET"):
            raise ValueError("No verified mapping between slice and surface frames")
        corners = np.array([transform.TransformPoint(tuple(p)) for p in corners])
    return corners * [-1, -1, 1]


@st.cache_resource(show_spinner=False, max_entries=4)
def base_figure(study):
    fig = enhanced_figure(study)
    # The independent anatomy viewer still provides its full browser-local controls.
    fig.update_layout(height=570, showlegend=True,
                      legend=dict(orientation="h", x=0, y=0),
                      margin=dict(l=5, r=5, t=10, b=35))
    fig.update_layout(scene=dict(domain=dict(x=[0, 1], y=[.08, 1])))
    return fig


@st.cache_resource(show_spinner=False, max_entries=4)
def model_points(study):
    fig = base_figure(study)
    return np.concatenate([np.column_stack([t.x, t.y, t.z]) for t in fig.data])


def plane_patch(study, corners):
    points = model_points(study)
    a, b = corners[1]-corners[0], corners[3]-corners[0]
    u, v = a / np.linalg.norm(a), b / np.linalg.norm(b)
    normal = np.cross(u, v)
    distances = (points-corners[0]) @ normal
    intersects = bool(distances.min() <= 0 <= distances.max())
    pu, pv = (points-corners[0]) @ u, (points-corners[0]) @ v
    lo_u, hi_u = max(0, pu.min()-8), min(np.linalg.norm(a), pu.max()+8)
    lo_v, hi_v = max(0, pv.min()-8), min(np.linalg.norm(b), pv.max()+8)
    if intersects and lo_u < hi_u and lo_v < hi_v:
        return np.array([corners[0]+x*u+y*v for x,y in
                         [(lo_u,lo_v),(hi_u,lo_v),(hi_u,hi_v),(lo_u,hi_v)]])
    return None


def linked_scene_html(study, channel, multi=False, panel_height=MPR_PANEL_HEIGHT, detached=False):
    fig = go.Figure(base_figure(study))
    lung_index = next((i for i,t in enumerate(fig.data) if t.name=="Lungs"), -1)
    plane_index = len(fig.data)
    plane_names = list(MPR_COLORS) if multi else ["Selected"]
    for name in plane_names:
        fig.add_trace(go.Mesh3d(x=[0]*4,y=[0]*4,z=[0]*4,i=[0,0],j=[1,2],k=[2,3],
                                color=MPR_COLORS.get(name, "#f4b942"),
                                opacity=.23 if multi else .35,name=f"{name} slice plane",
                                hoverinfo="skip",showlegend=False,visible=False))
    marker_index = len(fig.data)
    for color, width in [("#15202b", 7), ("#ff00ff", 4)]:
        fig.add_trace(go.Scatter3d(x=[0], y=[0], z=[0], mode="lines",
            line=dict(color=color, width=width), hoverinfo="skip",
            name="Selected lesion bounds", showlegend=False, visible=False))
    fig.update_layout(height=panel_height if multi and not detached else (None if detached else 520), showlegend=True,
                      paper_bgcolor="#f6f9fc",font=dict(color="#193044"),
                      legend=dict(orientation="h",x=0,y=0,font=dict(color="#193044",size=13),
                                  bgcolor="#f6f9fc"),
                      margin=dict(l=5,r=5,t=10,b=35))
    script = """
    const graph = document.getElementById('{plot_id}');
    const lungIndex = LUNG_INDEX;
    const planeIndex = PLANE_INDEX;
    const planeNames = PLANE_NAMES;
    const markerIndex = MARKER_INDEX;
    const channel = new BroadcastChannel(CHANNEL_NAME);
    const slider = document.getElementById('lung-opacity');
    const value = document.getElementById('lung-value');
    const status = document.getElementById('sync-status');
    if (slider && lungIndex < 0) slider.disabled = true;
    if (slider) slider.addEventListener('input', () => {
        value.textContent = Number(slider.value).toFixed(2);
        slider.style.setProperty(
            '--position',
            (Number(slider.value) * 100) + '%'
        );
    });
    if (slider) slider.addEventListener('change', () => {
      if (lungIndex >= 0) Plotly.restyle(graph, {opacity:Number(slider.value)}, [lungIndex]);
    });
    let last = null;
    function syncImages(images) {
      if (!images) return;
      for (const [name, image] of Object.entries(images)) {
        const node = document.getElementById('scan-'+name);
        const title = document.getElementById('slice-'+name);
        if (!node || !title) continue;
        title.textContent = image.label;
        if (image.png) {
          node.src = 'data:image/png;base64,' + image.png;
          node.hidden = false;
        } else {
          node.removeAttribute('src');
          node.hidden = true;
        }
      }
    }
    const anatomyTraces = Array.from({length:planeIndex}, (_, i) => i);
    let anatomy = {};
    function syncAnatomy(settings) {
      if (!settings) return;
      if (lungIndex >= 0 && settings.opacity !== anatomy.opacity)
        Plotly.restyle(graph,{opacity:settings.opacity},[lungIndex]);
      if (settings.axes !== anatomy.axes)
        Plotly.relayout(graph,{'scene.xaxis.visible':settings.axes,
                              'scene.yaxis.visible':settings.axes,
                              'scene.zaxis.visible':settings.axes});
      if (settings.smooth !== anatomy.smooth && anatomyTraces.length)
        Plotly.restyle(graph,{flatshading:!settings.smooth},anatomyTraces);
      if (settings.camera && (settings.camera_name !== anatomy.camera_name ||
                              settings.reset !== anatomy.reset))
        Plotly.relayout(graph,{'scene.camera':settings.camera});
      anatomy = settings;
    }
    const visibility = Object.fromEntries(planeNames.map(name => [name, true]));
    function getPatch(message, name) {
      return message && (message.patches ? message.patches[name] : message.patch);
    }
    function syncPlanes(previous, previousVisibility) {
      const changed = [], xs = [], ys = [], zs = [], visible = [];
      const visibilityOnly = [], visibleOnly = [];
      planeNames.forEach((name, i) => {
        const p = getPatch(last, name);
        const shown = Boolean(p && visibility[name]);
        if (previous && JSON.stringify(getPatch(previous,name)) === JSON.stringify(p)) {
          if (previousVisibility[name] !== visibility[name]) {
            visibilityOnly.push(planeIndex+i);
            visibleOnly.push(shown);
          }
          return;
        }
        changed.push(planeIndex+i);
        const points = p || [[0,0,0],[0,0,0],[0,0,0],[0,0,0]];
        xs.push(points.map(v=>v[0]));
        ys.push(points.map(v=>v[1]));
        zs.push(points.map(v=>v[2]));
        visible.push(shown);
      });
      if (changed.length) Plotly.restyle(graph,{x:xs,y:ys,z:zs,visible:visible},changed);
      if (visibilityOnly.length) Plotly.restyle(graph,{visible:visibleOnly},visibilityOnly);
    }
    planeNames.forEach((name,i) => {
      const toggle = document.getElementById('show-plane-'+name);
      if (toggle) toggle.addEventListener('change', () => {
        visibility[name] = toggle.checked;
        Plotly.restyle(graph,{visible:Boolean(visibility[name] && getPatch(last,name))},[planeIndex+i]);
      });
    });
    channel.onmessage = event => {
      const m = event.data;
      if (!m) return;
      if (m.type !== 'plane') return;
      if (last && last.id === m.id) {
        channel.postMessage({type:'ack',id:m.id,visibility:visibility});
        return;
      }
      const previous = last;
      const previousVisibility = {...visibility};
      if (m.plane_visibility) {
        planeNames.forEach(name => {
          if (name in m.plane_visibility) visibility[name] = Boolean(m.plane_visibility[name]);
        });
      }
      last = m;
      syncPlanes(previous, previousVisibility);
      syncAnatomy(m.anatomy);
      syncImages(m.images);
      if ((!previous || JSON.stringify(previous.marker) !== JSON.stringify(m.marker)) && m.marker) {
        const coords = [0,1,2].map(axis => m.marker.map(p => p === null ? null : p[axis]));
        Plotly.restyle(graph,{x:[coords[0],coords[0]],y:[coords[1],coords[1]],
          z:[coords[2],coords[2]],visible:true},[markerIndex,markerIndex+1]);
      } else if (previous && previous.marker && !m.marker) {
        Plotly.restyle(graph,{visible:false},[markerIndex,markerIndex+1]);
      }
      if (status) status.textContent = m.patch ? m.orientation + ' slice ' + m.slice : 'Selected slice outside model extent';
      channel.postMessage({type:'ack',id:m.id,visibility:visibility});
    };
    channel.postMessage({type:'request'});
    if (document.getElementById('detached-grid')) {
      const resize = new ResizeObserver(() => Plotly.Plots.resize(graph));
      resize.observe(document.getElementById('detached-plot'));
      window.addEventListener('pagehide', () => resize.disconnect());
    }
    window.addEventListener('pagehide',()=>channel.close());
    """.replace("LUNG_INDEX",str(lung_index)).replace("PLANE_INDEX",str(plane_index)).replace("PLANE_NAMES",json.dumps(plane_names)).replace("MARKER_INDEX",str(marker_index)).replace("CHANNEL_NAME",json.dumps(channel))
    plot = fig.to_html(full_html=False,include_plotlyjs=True,div_id="linked-plot",post_script=script,
                       config={"scrollZoom":True,"displaylogo":False,"responsive":True})
    if detached:
        cards = "".join(
            f'<section><header><span style="color:{color}">●</span> {name}'
            f'<small id="slice-{name}">Waiting for dashboard</small></header>'
            f'<div class="viewport"><img id="scan-{name}" alt="{name} scan" hidden></div></section>'
            for name,color in MPR_COLORS.items()
        )
        return """<!doctype html><meta charset="utf-8"><title>Virtual Human Twin · Linked MPR</title>
        <style>
        *{box-sizing:border-box} html,body{margin:0;height:100%;background:#15171a;color:#e5e7eb;font:14px system-ui}
        body{display:flex;flex-direction:column;padding:10px;gap:8px}
        .top{display:flex;align-items:center;justify-content:space-between;font-size:13px;flex-shrink:0}
        #detached-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:repeat(2,minmax(0,1fr));gap:10px;flex:1;min-height:0}
        section{min-height:0;min-width:0;display:flex;flex-direction:column;border:1px solid #444;border-radius:8px;padding:8px;gap:6px;overflow:hidden}
        header{display:flex;align-items:center;gap:6px;font-weight:650;flex-shrink:0}
        small{margin-left:auto;font-weight:400;color:#b6bcc6}
        .viewport{flex:1;min-height:0;min-width:0;background:#080b10;display:flex;justify-content:center;align-items:center;overflow:hidden;border-radius:5px}
        .viewport img{width:100%;height:100%;object-fit:contain}
        .viewport img[hidden]{display:none}
        #detached-plot{background:#f6f9fc;display:block}
        #detached-plot>div,#linked-plot{height:100%!important;width:100%!important}
        button{font:inherit;background:#292d34;color:inherit;border:1px solid #555;padding:5px 10px;border-radius:5px;cursor:pointer}
        </style>
        <div class="top"><b>Virtual Human Twin · Linked MPR</b><span>Research visualization · research use only</span><button onclick="window.close()">Close viewer</button></div>
        <main id="detached-grid"><section><header><span style="color:#a58bd4">●</span> 3D anatomy<small>Interactive</small></header>
        <div class="viewport" id="detached-plot">""" + plot + "</div></section>" + cards + "</main>"
    if multi:
        return ('<!doctype html><meta charset="utf-8"><style>'
                'html,body{margin:0;padding:0;overflow:hidden;background:#f6f9fc}'
                '</style>' + plot)
    return """<!doctype html><meta charset="utf-8"><style>
    body{margin:0;color:#e5e7eb;font:14px system-ui;background:transparent}
    .linked-layout{display:flex;flex-direction:column}
    .linked-plot{order:0;min-width:0}
    .controls{order:1;background:transparent;color:inherit;padding:12px 4px;box-sizing:border-box}
    label{display:block;margin:8px 0}input[type=range] {
    --position:18%;
    appearance: none;
    -webkit-appearance: none;
    width: 100%;
    height: 4px;
    margin: 18px 0 12px;
    border-radius: 2px;
    background: linear-gradient(
        to right,
        #cf4555 0%,
        #cf4555 var(--position),
        #454545 var(--position),
        #454545 100%
    );
    cursor: pointer;
}

input[type=range]::-webkit-slider-thumb {
    appearance: none;
    -webkit-appearance: none;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: #cf4555;
    cursor: grab;
}

#lung-value {
    color: #cf4555;
}

.controls {
    background: transparent;
}
    #sync-status{font-size:12px;color:#cbd5e1}
    </style><div class="linked-layout"><div class="controls"><label>3D lung opacity <span id="lung-value">0.18</span></label>
    <input id="lung-opacity" type="range" min="0" max="1" step=".02" value=".18" style="--position:18%">
    """ + ("" if multi else '<label><input id="show-plane-Selected" type="checkbox" checked> Show slice plane</label><span id="sync-status">Waiting for linked slice...</span>') + """</div><div class="linked-plot">""" + plot + "</div></div>"


def render_detached_launcher(study, channel):
    html = linked_scene_html(study, channel, multi=True, detached=True)
    encoded = base64.b64encode(html.encode("utf-8")).decode("ascii")
    script = """
    <style>body{margin:0;font:14px system-ui;color:#888}button{font:inherit;border:1px solid #777;border-radius:6px;padding:8px 14px;background:#292929;color:#eee;cursor:pointer}span{margin-left:10px}</style>
    <button id="open">Open / focus viewer window</button><span id="feedback" role="status"></span>
    <script>
    let viewer = null;
    document.getElementById('open').onclick = () => {
      const feedback = document.getElementById('feedback');
      try {
        if (viewer && !viewer.closed) {viewer.focus(); return;}
        viewer = window.open('about:blank', WINDOW_NAME, 'popup,width=1200,height=900,resizable=yes');
        if (!viewer) {feedback.textContent='Allow pop-ups for this dashboard, then try again.'; return;}
        const bytes = Uint8Array.from(atob(HTML_BASE64), c => c.charCodeAt(0));
        viewer.document.open();
        viewer.document.write(new TextDecoder().decode(bytes));
        viewer.document.close();
        viewer.focus();
        feedback.textContent = 'Viewer opened. Keep this dashboard open for controls.';
      } catch (error) {
        if (viewer && !viewer.closed) viewer.close();
        feedback.textContent = 'Could not open viewer. Check browser pop-up permissions.';
      }
    };
    window.addEventListener('pagehide', () => {if(viewer && !viewer.closed) viewer.close();});
    </script>
    """.replace("WINDOW_NAME",json.dumps(channel)).replace("HTML_BASE64",json.dumps(encoded))
    components.html(script, height=56)


def detached_scan_payload(image, index):
    buffer = io.BytesIO()
    if not isinstance(image, Image.Image):
        image = Image.fromarray(np.asarray(image, dtype=np.uint8))
    image.save(buffer, format="PNG")
    return {"label": f"Slice {index+1}", "png": base64.b64encode(buffer.getvalue()).decode("ascii")}


def send_plane(channel, patch, index, orientation="Axial", marker=None, lesion=None, patches=None, plane_visibility=None, anatomy=None, images=None):
    payload = {"type":"plane","patch":None if patch is None else patch.tolist(),
               "marker":marker,"lesion":lesion,"slice":int(index)+1,"orientation":orientation,"id":uuid.uuid4().hex}
    if patches is not None:
        payload["patches"] = {name: None if value is None else value.tolist()
                              for name,value in patches.items()}
    if plane_visibility is not None:
        payload["plane_visibility"] = plane_visibility
    if anatomy is not None:
        payload["anatomy"] = anatomy
    if images is not None:
        payload["images"] = images
    script = """
    <script>
    const channel = new BroadcastChannel(CHANNEL_NAME);
    const message = PAYLOAD;
    const status = document.getElementById('status');
    function send(){channel.postMessage(message);}
    channel.onmessage = (event) => {
        if(event.data?.type==='request') send();
        if(event.data?.type==='ack' && event.data.id===message.id) {
            clearInterval(timer);
            status.textContent=message.patches ? 'Three slice positions synchronized' : 'Slice position synchronized';
        }
    };
    const timer=setInterval(send,250); send();
    setTimeout(()=>{clearInterval(timer); if(status.textContent==='Synchronizing slice...') status.textContent=message.images ? 'Waiting for detached viewer window.' : 'Slice sync not acknowledged; reload linked workspace.';},8000);
    window.addEventListener('pagehide',()=>{clearInterval(timer);channel.close();});
    </script>
    """.replace("CHANNEL_NAME",json.dumps(channel)).replace("PAYLOAD",json.dumps(payload).replace("<", "\\u003c"))
    components.html('<div id="status" style="font:12px/20px system-ui;color:#888;margin-top:4px">Synchronizing slice...</div>'+script,
                    height=36)

def render_rgb(pixels, masks, selected, modality, window, pet=None,
               pet_opacity=.6, threshold=.15, annotation_opacity=.4,
               style="Outline"):
    if modality == "PT":
        positive = pixels[np.isfinite(pixels) & (pixels > 0)]
        vmax = float(np.percentile(positive, 99.5)) if positive.size else 1.
        gray = 1 - np.clip(pixels/max(vmax, 1e-6), 0, 1)
    else:
        lo, hi = {"Lung":(-1000,400), "Soft tissue":(-160,240), "Bone":(-450,1050)}[window]
        gray = np.clip((pixels-lo)/(hi-lo), 0, 1)
    rgb = np.repeat(np.nan_to_num(gray)[...,None], 3, axis=-1)*255
    if pet is not None:
        values = np.nan_to_num(pet, nan=0.)
        colors = mpl.colormaps["hot"](values)[...,:3]*255
        alpha = np.where(np.isfinite(pet)&(values>=threshold), values*pet_opacity, 0)[...,None]
        rgb = rgb*(1-alpha)+colors*alpha
    for label in selected:
        mask = masks[label]
        color = next((c for k,c in COLORS.items() if k in label.lower()), "#e39e45")
        color = np.array([int(color[i:i+2],16) for i in (1,3,5)])
        if style in ("Filled","Both"):
            rgb[mask] = rgb[mask]*(1-annotation_opacity)+color*annotation_opacity
        if style in ("Outline","Both"):
            boundary = mask & ~binary_erosion(mask)
            rgb[boundary] = rgb[boundary]*(1-annotation_opacity)+color*annotation_opacity
    return np.clip(rgb,0,255).astype(np.uint8)


@st.cache_data(show_spinner=False)
def local_series_inventory(source_root, patient_id, study_uid):
    """List locally indexed CT/PET series for this exact patient and study."""
    rows = []
    for uid, paths in index_source_scans(source_root).items():
        if not paths:
            continue
        meta = series_metadata(paths[0])
        if meta["patient"] != patient_id or meta["study"] != study_uid:
            continue
        header = pydicom.dcmread(paths[0], stop_before_pixels=True)
        rows.append({"uid": uid, "Modality": "PET" if meta["modality"] == "PT" else meta["modality"],
                     "Series": str(getattr(header, "SeriesDescription", "")) or "Unnamed series",
                     "Local files": len(paths)})
    return sorted(rows, key=lambda row: (row["Modality"], row["Series"], row["uid"]))


def render_imaging_inventory(study, studies, source_root):
    with st.expander("Local imaging inventory"):
        try:
            rows = local_series_inventory(str(source_root), str(study["patient_id"]), str(study["study_uid"]))
            pairs = find_fusion_pairs(study, studies, source_root)
        except Exception as exc:
            st.info(f"Imaging inventory unavailable: {exc}")
            return
        ct_col, pet_col, pair_col = st.columns(3)
        ct_col.metric("Local CT series", sum(r["Modality"] == "CT" for r in rows))
        pet_col.metric("Local PET series", sum(r["Modality"] == "PET" for r in rows))
        pair_col.metric("Candidate fusion pairs", len(pairs))
        referenced = {uid for item in studies
                      if item["patient_id"] == study["patient_id"] and item["study_uid"] == study["study_uid"]
                      for uid in item.get("referenced_series_uids", [])}
        if rows:
            st.dataframe([{"Modality": r["Modality"], "Series": r["Series"],
                           "Series ID suffix": r["uid"][-12:], "Local files": r["Local files"],
                           "Referenced by annotation": "Yes" if r["uid"] in referenced else "No"}
                          for r in rows], hide_index=True, use_container_width=True)
        if pairs:
            st.dataframe([{"CT series": ct["uid"][-12:], "PET series": pet["uid"][-12:],
                           "Mapping": "Experimental rigid registration" if ct.get("registration")
                           else "Shared DICOM frame"} for ct, pet in pairs],
                         hide_index=True, use_container_width=True)
        else:
            st.caption("No compatible fusion candidate identified for this annotation selection.")
        st.caption("Local series inventory for the selected DICOM study. Candidate pairs still require "
                   "geometry checks when loaded; a shared frame does not establish clinical alignment.")


def render_lesion_overview(lesions, complete=True):
    with st.expander("Lesion inventory"):
        if not complete:
            st.warning("The annotation catalog could not be fully prepared; counts and measurements may be incomplete.")
        if not lesions:
            st.caption("No lesion components available for comparison in this source.")
            return
        ct_count = sum(l["modality"] == "CT" and "nodule" in l["name"].lower() for l in lesions)
        pet_count = sum(l["modality"] == "PT" and ("tumor" in l["name"].lower() or "tumour" in l["name"].lower()) for l in lesions)
        a, b = st.columns(2)
        a.metric("CT nodule components", ct_count)
        b.metric("PET tumor components", pet_count)
        names = [f"{l['name']} ({'PET' if l['modality']=='PT' else l['modality']}) · {l['number']}" for l in lesions]
        rows = []
        for lesion, name in zip(lesions, names):
            row = {"Annotation": name, "Series ID suffix": str(lesion["header"].SeriesInstanceUID)[-12:]}
            try:
                m = lesion_measurements(lesion)
                row.update({"Volume (cm³)": round(m["volume_cm3"], 3),
                            "LR (mm)": round(m["lr_mm"], 2), "AP (mm)": round(m["ap_mm"], 2),
                            "SI (mm)": round(m["si_mm"], 2), "Max axial area (mm²)": round(m["max_axial_area_mm2"], 2)})
            except ValueError:
                row.update({"Volume (cm³)": None, "LR (mm)": None, "AP (mm)": None,
                            "SI (mm)": None, "Max axial area (mm²)": None})
            rows.append(row)
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.caption("Native mask estimates. CT and PET components are listed independently: matching "
                   "component numbers do not establish correspondence, and volumes should not be added. "
                   "These extents are voxel bounds, not clinical tumor diameters.")


def _file_revisions(paths):
    revisions = []
    for path in paths:
        stat = Path(path).stat()
        revisions.append((str(path), stat.st_size, stat.st_mtime_ns))
    return tuple(revisions)


def _fusion_revision(candidate):
    seg = candidate["study"].get("source_seg")
    revisions = _file_revisions((*candidate["paths"], seg) if seg else candidate["paths"])
    return dict(candidate, linked_revision=revisions)


def _linked_position(identity, index_options, target_for):
    active_identity, position = st.session_state.get("vht-linked-position", (None, None))
    if active_identity != identity:
        position = {
            "indices": next((target for target in target_for if target is not None), None),
            "lesion": 0,
            "orientation": "Axial",
        }
        if position["indices"] is None:
            position["indices"] = tuple(options[len(options) // 2] for options in index_options)
        st.session_state["vht-linked-position"] = identity, position
        st.session_state["vht-linked-version"] = st.session_state.get("vht-linked-version", 0) + 1
    return position


def _linked_lesion(lesions, position, key, target_for, study, registration, transform):
    if not lesions:
        return None, None, False, None
    names = ["None"] + [f"{item['name']} ({'PET' if item['modality'] == 'PT' else item['modality']})"
                        f" · {item['number']}" for item in lesions]
    widget_key = f"{key}-lesion"
    if widget_key not in st.session_state:
        st.session_state[widget_key] = position["lesion"]
    choice = st.selectbox("Lesion", range(len(names)), format_func=lambda i: names[i], key=widget_key)
    changed = choice != position["lesion"]
    position["lesion"] = choice
    if not choice:
        return None, None, False, None
    active = lesions[choice - 1]
    highlight = st.checkbox("Show lesion highlight", value=True, key=f"{key}-highlight")
    marker = None
    if highlight:
        try:
            marker = lesion_bounds(active, study, registration, transform)
        except ValueError as exc:
            st.caption(str(exc))
    jump = st.button("Jump to lesion", key=f"{key}-jump")
    if changed or jump:
        target = target_for(active)
        if target is None:
            st.info("No sampled lesion voxel in this imaging coverage.")
        else:
            position["indices"] = target
    return active, names[choice], highlight, marker


def render_linked_viewer(study, studies, source_root, scope):
    source_index = index_source_scans(str(source_root))
    options = []
    for uid in study.get("referenced_series_uids", []):
        if uid not in source_index or not source_index[uid]:
            continue
        meta = series_metadata(source_index[uid][0])
        if (meta["patient"] == study["patient_id"] and meta["study"] == study["study_uid"]
                and meta["frame"] == study["frame_of_reference_uid"]):
            options.append(("source", uid, f"Source {meta['modality']} · {uid[-12:]}"))
    pairs = find_fusion_pairs(study, studies, source_root)
    for i, (ct, pet) in enumerate(pairs):
        meta = ct.get("registration")
        if meta and study["frame_of_reference_uid"] not in (meta["fixed_frame_uid"],meta["moving_frame_uid"]):
            continue
        if not meta and ct["metadata"]["frame"] != study["frame_of_reference_uid"]:
            continue
        options.append(("fusion", i, "PET/CT fusion · " + ("experimental registration" if meta else "shared DICOM frame")))
    if not options:
        st.info("No source scan with a verified mapping to this surface is available.")
        return
    choice = st.selectbox("Linked imaging source", range(len(options)),
                          format_func=lambda i: options[i][2], key=f"linked-source-{scope}")
    kind, identifier, label = options[choice]
    key = f"{scope}-{kind}-{identifier}"
    try:
        if kind == "fusion":
            ct, pet = (_fusion_revision(candidate) for candidate in pairs[identifier])
            data = load_fusion_pair(ct, pet)
            revision = (ct, pet)
            headers = data["ct_headers"]
            indices = list(map(int,data["overlap"]))
            labels = list(data["annotation_sources"])
            modality = "CT"
            registration, transform = data["registration"], data["transform"]
        else:
            paths = tuple(source_index[identifier])
            revision = _file_revisions((*paths, study["source_seg"]))
            data = load_scan_study(study["source_seg"], paths,
                                   str(study["patient_id"]), str(study["study_uid"]), identifier, revision)
            headers = source_headers(tuple(data["paths"]), revision)
            indices = list(range(len(data["paths"])))
            labels = list(data["labels"].values())
            modality = data["modality"]
            registration = transform = None
    except Exception as exc:
        st.error(f"Cannot load linked imaging: {exc}")
        return
    lesions = []
    catalog_complete = True
    try:
        if kind == "fusion":
            if data["annotation_sources"].get("Nodules") == "CT":
                lesions.extend(lesion_catalog(data["ct_data"], headers, "Nodules"))
            if data["annotation_sources"].get("Tumor") == "PET":
                pet_source = load_candidate(pet)
                pet_headers = source_headers(tuple(pet_source["paths"]), pet["linked_revision"])
                lesions.extend(lesion_catalog(pet_source, pet_headers, "Tumor"))
        else:
            lesions = lesion_catalog(data, headers)
    except Exception as exc:
        catalog_complete = False
        st.caption(f"Lesion navigation unavailable: {exc}")
    try:
        axes = native_axes(headers)
    except (ValueError, AssertionError):
        axes = None
    index_options = (indices, range(headers[indices[0]].Rows), range(headers[indices[0]].Columns))

    def target_for(lesion):
        return mpr_jump(lesion, axes, indices, transform, kind == "fusion") if axes is not None else None

    identity = (key, study["patient_id"], study["study_uid"], study["seg_sop_uid"],
                study["frame_of_reference_uid"], tuple(sorted(study.get("sha256", {}).items())),
                revision, catalog_complete)
    position = _linked_position(identity, index_options, (target_for(item) for item in lesions))
    widget_key = f"{key}-{st.session_state['vht-linked-version']}"
    if registration:
        st.warning("Experimentally registered fusion; qualitative assessment only.")
    st.caption("Slice plane in the selected segmentation's coordinate frame. Original surface geometry is preserved.")
    channel = "vht-linked-" + uuid.uuid4().hex
    layout = st.radio("Imaging layout", ["Single slice", "Four-panel MPR"],
                      horizontal=True, key=f"linked-layout-{key}")
    if layout == "Four-panel MPR":
        workspace = st.radio("MPR workspace", ["Compact", "Expanded", "Detached"],
                             horizontal=True, key=f"mpr-workspace-{key}")
        detached = workspace == "Detached"
        compact = workspace == "Compact"
        panel_height = MPR_PANEL_HEIGHT
        if workspace == "Expanded":
            panel_height = st.slider("Viewer height", 360, 720, 480, 40,
                                     key=f"mpr-view-height-{key}")
        if detached:
            render_detached_launcher(study, channel)
            st.caption("Use this window for controls and move the separate viewer to your preferred monitor. "
                       "Changing the imaging source or workspace closes the detached viewer.")
            controls = st.container(border=True)
            slots = (None, None, None)
        else:
            mpr_panel_styles(panel_height)
            if compact:
                grid, control_col = st.columns([2.8, 1], gap="medium")
                with control_col:
                    controls = st.container(height=MPR_CONTROLS_HEIGHT, border=True)
            else:
                controls = st.container(border=True)
                grid = st.container()
            with grid:
                left, right = st.columns(2, gap="small")
                with left:
                    with st.container(border=True, key="vht-mpr-view-anatomy"):
                        mpr_panel_header("3D anatomy", "Interactive")
                        components.html(linked_scene_html(study, channel, multi=True, panel_height=panel_height),
                                        height=panel_height, scrolling=False)
                with right:
                    axial_slot = st.empty()
                lower_left, lower_right = st.columns(2, gap="small")
                with lower_left:
                    coronal_slot = st.empty()
                with lower_right:
                    sagittal_slot = st.empty()
            slots = (axial_slot, coronal_slot, sagittal_slot)
        with controls:
            render_mpr_panel(study, kind, data, indices, labels, modality, widget_key,
                             registration, transform, channel,
                             ct if kind=="fusion" else None,
                             pet if kind=="fusion" else None,
                             headers, lesions, slots, position, target_for, compact=compact, detached=detached)
        render_lesion_overview(lesions, catalog_complete)
        return
    left, right = st.columns([1, 1.65])
    with left:
        with st.container(border=True):
            mpr_panel_header("3D anatomy", "Interactive")
            try:
                components.html(linked_scene_html(study, channel), height=685, scrolling=True)
                st.caption("Click the surface names below the model to toggle visibility.")
            except Exception as exc:
                st.error(f"Cannot render linked surface: {exc}")
                return
    with right:
        render_slice_panel(study, kind, data, indices, labels, modality, widget_key,
                           registration, transform, channel,
                           ct if kind=="fusion" else None,
                           pet if kind=="fusion" else None,
                           headers, label, lesions, position, target_for)
    render_lesion_overview(lesions, catalog_complete)


@st.cache_resource(show_spinner=False, max_entries=4)
def source_headers(paths, revision=None):
    return [pydicom.dcmread(path, stop_before_pixels=True) for path in paths]


@st.cache_resource(show_spinner="Preparing multiplanar images...", max_entries=1)
def mpr_volume(paths):
    first, _ = read_scan_slice(paths[0])
    volume = np.empty((len(paths), *first.shape), dtype=np.float32)
    volume[0] = first
    for i, path in enumerate(paths[1:], 1):
        volume[i] = read_scan_slice(path)[0]
    return volume


def reformat_plane(data, headers, indices, orientation, index, fusion=False):
    """Sample an orthogonal plane in the native source or fixed CT frame."""
    source = data["ct_data"] if fusion else data
    z_all = validate_grid(headers)
    indices = np.asarray(indices, dtype=int)
    z = z_all[indices]
    if len(z) < 2:
        raise ValueError("Multiplanar imaging requires at least two slices")
    first = headers[indices[0]]
    x0, y0, _ = map(float, first.ImagePositionPatient)
    sr, sc = map(float, first.PixelSpacing)
    # Display superior at the top, with a regular physical z grid.
    display_z = np.linspace(z[-1], z[0], len(z))
    dz = (z[-1] - z[0]) / (len(z) - 1)
    if orientation == "Coronal":
        origin = [x0, y0 + index * sr, display_z[0]]
        direction = [1, 0, 0, 0, 0, -1]
        width, horizontal_spacing = first.Columns, sc
    elif orientation == "Sagittal":
        origin = [x0 + index * sc, y0, display_z[0]]
        direction = [0, 1, 0, 0, 0, -1]
        width, horizontal_spacing = first.Rows, sr
    else:
        raise ValueError("Unknown reformat orientation")
    header = SimpleNamespace(
        **{name: getattr(first, name) for name in (
            "PatientID", "StudyInstanceUID", "SeriesInstanceUID", "FrameOfReferenceUID")},
        ImagePositionPatient=origin, ImageOrientationPatient=direction,
        PixelSpacing=[dz, horizontal_spacing], Rows=len(z), Columns=width,
    )
    volume = mpr_volume(tuple(source["paths"]))
    native = (volume[indices, index, :] if orientation == "Coronal"
              else volume[indices, :, index])
    # Interpolate intensity along z, but keep segmentation labels discrete.
    hi = np.clip(np.searchsorted(z, display_z), 1, len(z)-1)
    lo = hi - 1
    weight = (display_z-z[lo])/(z[hi]-z[lo])
    pixels = native[lo]*(1-weight[:, None])+native[hi]*weight[:, None]
    nearest = indices[np.where(weight <= .5, lo, hi)]
    labels = data["annotation_sources"] if fusion else source["labels"].values()
    masks = {label: np.zeros(pixels.shape, dtype=bool) for label in labels}
    for r, source_index in enumerate(nearest):
        for number, mask in source["masks"].get(int(source_index), []):
            name = source["labels"][number]
            if fusion:
                name = ("Lungs" if "lung" in name.lower() else
                        "Nodules" if "nodule" in name.lower() else None)
                if data["annotation_sources"].get(name) != "CT":
                    continue
            if name in masks:
                masks[name][r] |= mask[index, :] if orientation == "Coronal" else mask[:, index]
    pet_pixels = None
    if fusion:
        # Match the existing axial fusion: map CT points into PET patient space.
        rr, cc = np.indices(pixels.shape, dtype=float)
        xyz = (np.asarray(origin) + cc[..., None]*horizontal_spacing*np.asarray(direction[:3])
               + rr[..., None]*dz*np.asarray(direction[3:]))
        transform = data["transform"]
        if transform is not None:
            offset = np.asarray(transform.TransformPoint((0., 0., 0.)))
            matrix = np.column_stack([
                np.asarray(transform.TransformPoint(tuple(axis)))-offset
                for axis in np.eye(3)])
            xyz = xyz @ matrix.T + offset
        coordinates = xyz[..., [2, 1, 0]]
        pet_pixels = np.clip(data["pet_interpolator"](coordinates)/data["pet_max"], 0, 1)
        for name, source_modality in data["annotation_sources"].items():
            if source_modality == "PET":
                masks[name] = data["pet_mask_interpolators"][name](coordinates) > 0
    return header, pixels, pet_pixels, masks


def native_axes(headers):
    z = validate_grid(headers)
    first = headers[0]
    x, y, _ = map(float, first.ImagePositionPatient)
    sr, sc = map(float, first.PixelSpacing)
    return (z, y + np.arange(first.Rows)*sr, x + np.arange(first.Columns)*sc)


def lesion_catalog(source, headers, role=None):
    """Find face-connected components on the original segmentation grid."""
    axes = native_axes(headers)
    groups = {}
    for z, annotations in source["masks"].items():
        for number, mask in annotations:
            name = source["labels"][number]
            lowered = name.lower()
            if "nodule" not in lowered and "tumor" not in lowered and "tumour" not in lowered:
                continue
            if role == "Nodules" and "nodule" not in lowered:
                continue
            if role == "Tumor" and not ("tumor" in lowered or "tumour" in lowered):
                continue
            y, x = np.nonzero(mask)
            if len(x):
                groups.setdefault(name, []).append(np.column_stack([np.full(len(x), z), y, x]))
    result = []
    for name, chunks in sorted(groups.items()):
        coords = np.concatenate(chunks)
        start = coords.min(axis=0)
        end = coords.max(axis=0)+1
        mask = np.zeros(tuple(end-start), dtype=bool)
        mask[tuple((coords-start).T)] = True
        components, count = component_label(mask)
        for k, bounds in enumerate(find_objects(components), 1):
            if bounds is None:
                continue
            component = components[bounds] == k
            offset = start + np.array([b.start for b in bounds])
            points = np.argwhere(component) + offset
            center = np.array([axis[points[:, i]].mean() for i,axis in enumerate(axes)])[::-1]
            result.append(dict(name=name, role=role or name, number=k, mask=component,
                               offset=offset, axes=axes, center=center,
                               modality=str(headers[0].Modality), header=headers[0]))
    return result


def map_points(xyz, transform):
    if transform is None:
        return xyz
    origin = np.asarray(transform.TransformPoint((0., 0., 0.)))
    matrix = np.column_stack([np.asarray(transform.TransformPoint(tuple(axis)))-origin
                              for axis in np.eye(3)])
    return np.asarray(xyz) @ matrix.T + origin


def sample_component(lesion, xyz):
    """Nearest-neighbor component identity, retaining original grid boundaries."""
    native = np.asarray(xyz)[..., ::-1]
    valid = np.ones(native.shape[:-1], dtype=bool)
    indices = []
    for i, axis in enumerate(lesion["axes"]):
        values = native[..., i]
        valid &= (values >= axis[0]-1e-6) & (values <= axis[-1]+1e-6)
        hi = np.clip(np.searchsorted(axis, values), 0, len(axis)-1)
        lo = np.maximum(hi-1, 0)
        nearest = np.where(np.abs(values-axis[lo]) <= np.abs(values-axis[hi]), lo, hi)
        local = nearest-lesion["offset"][i]
        valid &= (local >= 0) & (local < lesion["mask"].shape[i])
        indices.append(np.clip(local, 0, lesion["mask"].shape[i]-1))
    return valid & lesion["mask"][tuple(indices)]


def lesion_display_transform(lesion, transform, fusion):
    # Existing registration maps fixed CT coordinates into moving PET coordinates.
    return transform if fusion and lesion["modality"] == "PT" else None


def display_xyz(header):
    rr, cc = np.indices((header.Rows, header.Columns), dtype=float)
    sr, sc = map(float, header.PixelSpacing)
    orientation = np.asarray(header.ImageOrientationPatient, dtype=float)
    return (np.asarray(header.ImagePositionPatient, dtype=float)
            + cc[..., None]*sc*orientation[:3] + rr[..., None]*sr*orientation[3:])


def jump_target(lesion, headers, indices, orientation, transform, fusion):
    """Find the largest displayed cross-section within available scan coverage."""
    z, y, x = native_axes(headers)
    indices = np.asarray(indices, dtype=int)
    display_z = z[indices] if orientation == "Axial" else np.linspace(z[indices[0]], z[indices[-1]], len(indices))
    axes = [display_z, y, x]
    mapping = lesion_display_transform(lesion, transform, fusion)
    # Restrict sampling to the projected bounding box of the native component.
    limits = []
    for i, axis in enumerate(lesion["axes"]):
        start = int(lesion["offset"][i])
        end = start + lesion["mask"].shape[i]-1
        limits.append((axis[max(0,start-1)], axis[min(len(axis)-1,end+1)]))
    bounds = np.array([[a,b,c] for a in limits[2] for b in limits[1] for c in limits[0]])
    if mapping is not None:
        bounds = map_points(bounds, mapping.GetInverse())
    clipped = [np.flatnonzero((axis >= bounds[:,2-i].min()-1e-6) &
                              (axis <= bounds[:,2-i].max()+1e-6))
               for i,axis in enumerate(axes)]
    if not all(len(k) for k in clipped):
        return None
    dim = {"Axial":0, "Coronal":1, "Sagittal":2}[orientation]
    best, largest = None, 0
    for pos in clipped[dim]:
        choices = [axis[k] if i != dim else axis[[pos]] for i,(axis,k) in enumerate(zip(axes,clipped))]
        zz, yy, xx = np.meshgrid(*choices, indexing="ij")
        xyz = np.stack([xx,yy,zz],axis=-1)
        # Match MPR's nearest native CT z for CT/source component masks.
        if orientation != "Axial" and mapping is None and not (fusion and lesion["modality"]=="PT"):
            zz_native = z[indices]
            hi = np.clip(np.searchsorted(zz_native, zz), 0, len(zz_native)-1)
            lo = np.maximum(hi-1,0)
            xyz[...,2] = zz_native[np.where(np.abs(zz-zz_native[lo]) <= np.abs(zz-zz_native[hi]),lo,hi)]
        n = int(sample_component(lesion,map_points(xyz,mapping)).sum())
        if n > largest:
            best, largest = int(pos), n
    return (int(indices[best]) if dim==0 else best) if best is not None else None


def lesion_to_surface(lesion, points, study, registration, transform):
    h = lesion["header"]
    points = np.asarray(points, dtype=float)
    if str(h.PatientID) != str(study["patient_id"]) or str(h.StudyInstanceUID) != str(study["study_uid"]):
        raise ValueError("Lesion and surface identity differ")
    frame, mesh = str(h.FrameOfReferenceUID), str(study["frame_of_reference_uid"])
    if frame != mesh:
        if (registration is None or transform is None
                or registration["patient_id"] != str(h.PatientID)
                or registration["transform_direction"] != "Fixed CT to moving PET"):
            raise ValueError("No verified lesion-to-surface mapping")
        if frame == registration["fixed_frame_uid"] and mesh == registration["moving_frame_uid"] and str(h.SeriesInstanceUID)==registration["fixed_series_uid"]:
            points = map_points(points, transform)
        elif frame == registration["moving_frame_uid"] and mesh == registration["fixed_frame_uid"] and str(h.SeriesInstanceUID)==registration["moving_series_uid"]:
            points = map_points(points, transform.GetInverse())
        else:
            raise ValueError("Lesion-to-surface registration identifiers differ")
    return points * [-1,-1,1]


def lesion_bounds(lesion, study, registration, transform):
    """Padded native voxel bounds in mesh coordinates; not a surface segmentation."""
    limits = []
    for i, axis in enumerate(lesion["axes"]):
        start = int(lesion["offset"][i])
        end = start + lesion["mask"].shape[i] - 1
        left = (axis[start]-axis[start-1] if start else
                axis[1]-axis[0] if len(axis)>1 else 1.)
        right = (axis[end+1]-axis[end] if end+1<len(axis) else
                 axis[-1]-axis[-2] if len(axis)>1 else 1.)
        limits.append((axis[start]-left/2-2., axis[end]+right/2+2.))
    corners = np.array([[x,y,z] for x in limits[2] for y in limits[1] for z in limits[0]])
    corners = lesion_to_surface(lesion, corners, study, registration, transform)
    lines = []
    for i in range(8):
        for bit in (1,2,4):
            j = i ^ bit
            if i < j:
                lines.extend([corners[i].tolist(), corners[j].tolist(), None])
    return lines


def native_cell_edges(axis):
    """Voxel cell boundaries derived from adjacent slice/pixel centers."""
    axis = np.asarray(axis, dtype=float)
    if axis.ndim != 1 or len(axis)<2 or not np.isfinite(axis).all():
        raise ValueError("At least two valid grid positions are needed")
    steps = np.diff(axis)
    if np.any(steps<=0):
        raise ValueError("Grid positions must increase strictly")
    return np.r_[axis[0]-steps[0]/2,
                 axis[:-1]+steps/2, axis[-1]+steps[-1]/2]


def lesion_measurements(lesion):
    """Grid-based estimates for the selected native binary component."""
    mask = np.asarray(lesion["mask"], dtype=bool)
    offset = np.asarray(lesion["offset"], dtype=int)
    if mask.ndim != 3 or not mask.any():
        raise ValueError("Empty or invalid 3D component")
    edges = [native_cell_edges(axis) for axis in lesion["axes"]]
    widths = []
    for axis, start, size in zip(edges, offset, mask.shape):
        if start<0 or start+size>=len(axis):
            raise ValueError("Component outside the source grid")
        widths.append(np.diff(axis)[start:start+size])
    dz, dy, dx = widths
    # Integrate each occupied voxel using its native cell volume.
    area_by_slice = np.einsum("zyx,y,x->z", mask, dy, dx)
    occupied = np.argwhere(mask)
    lower = occupied.min(axis=0)+offset
    upper = occupied.max(axis=0)+offset+1
    extents = [float(e[hi]-e[lo]) for e,lo,hi in zip(edges,lower,upper)]
    return dict(volume_cm3=float(area_by_slice @ dz)/1000.,
                lr_mm=extents[2], ap_mm=extents[1], si_mm=extents[0],
                max_axial_area_mm2=float(area_by_slice.max()),
                voxel_count=int(mask.sum()),
                spacing_mm=tuple(float(np.median(np.diff(a))) for a in lesion["axes"]),
                variable_z=not np.allclose(np.diff(lesion["axes"][0]),
                                           np.median(np.diff(lesion["axes"][0])),
                                           rtol=0, atol=0.01))


def render_lesion_measurements(lesion):
    with st.expander("Selected lesion measurements"):
        try:
            values = lesion_measurements(lesion)
        except ValueError as exc:
            st.caption(f"Measurements unavailable: {exc}")
            return
        st.metric("Segmented volume", f"{values['volume_cm3']:.3f} cm³")
        st.markdown(
            "| Native mask measurement | Value |\n|---|---:|\n"
            f"| Left–right extent | {values['lr_mm']:.2f} mm |\n"
            f"| Anterior–posterior extent | {values['ap_mm']:.2f} mm |\n"
            f"| Superior–inferior extent | {values['si_mm']:.2f} mm |\n"
            f"| Maximum axial area | {values['max_axial_area_mm2']:.2f} mm² |\n"
            f"| Occupied voxels | {values['voxel_count']:,} |"
        )
        modality = "PET" if lesion["modality"]=="PT" else lesion["modality"]
        dz,dy,dx = values["spacing_mm"]
        st.caption(f"Source: {modality} · {lesion['name']} · component {lesion['number']}")
        st.caption(f"Native grid spacing (x × y × z): {dx:.3f} × {dy:.3f} × {dz:.3f} mm"
                   + (" (median z interval; nonuniform)" if values["variable_z"] else ""))
        st.caption(f"Source series UID: {lesion['header'].SeriesInstanceUID}")
        st.caption("Research estimates from the original annotation grid; extents are axis-aligned "
                   "voxel bounds, not clinical tumor diameters. Volume uses slice-center intervals. "
                   "Independent of display, registration and mesh smoothing.")


def draw_lesion_highlight(rgb, mask):
    """Draw a high-contrast two-tone outline at the rendered image resolution."""
    mask = np.asarray(mask, dtype=bool)
    rgb = np.asarray(rgb, dtype=np.uint8).copy()
    if not mask.any():
        return rgb
    boundary = mask & ~binary_erosion(mask)
    outer = binary_dilation(boundary, iterations=3)
    inner = binary_dilation(boundary, iterations=1)
    rgb[outer] = [12, 21, 28]
    rgb[inner] = [255, 0, 255]
    return rgb


@st.fragment
def render_slice_panel(study,kind,data,indices,labels,modality,key,registration,transform,channel,ct,pet,headers,label,
                       lesions,position,target_for):
    image_col, controls_col = st.columns([1.3, 1])
    with controls_col:
        st.markdown("**2D controls**")
        orientations = list(MPR_COLORS)
        orientation_key = f"linked-orientation-{key}"
        if orientation_key not in st.session_state:
            st.session_state[orientation_key] = position["orientation"]
        orientation = st.selectbox("Orientation", orientations, key=orientation_key)
        position["orientation"] = orientation
        axis = orientations.index(orientation)
        slice_options = indices
        idx = indices[len(indices)//2]
        try:
            if orientation != "Axial":
                if headers is None:
                    headers = source_headers(tuple(data["paths"]))
                validate_grid(headers)
                first = headers[indices[0]]
                count = first.Rows if orientation == "Coronal" else first.Columns
                slice_options = list(range(count))
        except Exception as exc:
            send_plane(channel, None, idx, orientation)
            st.error(f"Multiplanar view unavailable: {exc}")
            return
        before = position["indices"]
        active, lesion_name, highlight, marker = _linked_lesion(
            lesions, position, f"linked-{key}", target_for, study, registration, transform)
        slider_key = f"linked-index-{key}-{orientation}"
        cursor = list(position["indices"])
        if len(slice_options) == 1:
            idx = slice_options[0]
        else:
            if position["indices"] != before or st.session_state.get(slider_key) not in slice_options:
                st.session_state[slider_key] = cursor[axis]
            idx = st.select_slider("Linked slice", options=slice_options, key=slider_key)
        cursor[axis] = idx
        position["indices"] = tuple(cursor)
        def annotation_label(name):
            if kind != "fusion":
                return name
            display = "FDG-avid tumor" if name == "Tumor" else name
            return f"{display} ({data['annotation_sources'][name]})"
        selected = st.multiselect("Annotations",labels,default=labels,
                                  format_func=annotation_label,key=f"linked-labels-{key}")
        style = st.selectbox("Annotation style",["Outline","Filled","Both"],key=f"linked-style-{key}")
        annotation_opacity = st.slider("Annotation opacity",0.,1.,.4,.05,key=f"linked-annotation-opacity-{key}")
        window = st.selectbox("CT window",["Lung","Soft tissue","Bone"],key=f"linked-window-{key}") if modality=="CT" else "Lung"
        show_pet = st.checkbox("Show PET activity",True,key=f"linked-pet-{key}") if kind=="fusion" else False
        opacity = st.slider("PET opacity",0.,1.,.6,.05,key=f"linked-pet-opacity-{key}") if kind=="fusion" else 0.
        threshold = st.slider("Minimum PET intensity",0.,1.,.15,.05,key=f"linked-threshold-{key}") if kind=="fusion" else 0.
        if active is not None:
            render_lesion_measurements(active)
    try:
        if orientation != "Axial":
            header, pixels, pet_pixels, masks = reformat_plane(
                data, headers, indices, orientation, idx, fusion=kind=="fusion")
        elif kind=="fusion":
            header = headers[idx]
            pixels, pet_pixels, masks = load_fused_slice(ct,pet,idx)
        else:
            path = data["paths"][idx]
            header = pydicom.dcmread(path,stop_before_pixels=True)
            pixels,_ = read_scan_slice(path)
            pet_pixels = None
            masks = {label:np.zeros(pixels.shape,dtype=bool) for label in labels}
            for number,mask in data["masks"].get(idx,[]):
                masks[data["labels"][number]] |= mask
        corners = plane_geometry(header,study,registration,transform)
        rgb = render_rgb(pixels,masks,selected,modality,window,
                         pet_pixels if show_pet else None,opacity,threshold,annotation_opacity,style)
        focus = None
        if active is not None and highlight:
            points = display_xyz(header)
            mapping = lesion_display_transform(active, transform, kind=="fusion")
            if orientation != "Axial" and mapping is None and not (kind=="fusion" and active["modality"]=="PT"):
                source_z = native_axes(headers)[0][np.asarray(indices, dtype=int)]
                zz = points[...,2]
                hi = np.clip(np.searchsorted(source_z,zz),0,len(source_z)-1)
                lo = np.maximum(hi-1,0)
                points[...,2] = source_z[np.where(np.abs(zz-source_z[lo])<=np.abs(zz-source_z[hi]),lo,hi)]
            focus = sample_component(active, map_points(points, mapping))
        # Preserve physical pixel proportions.
        sr,sc = map(float,header.PixelSpacing)
        aspect = header.Rows*sr/(header.Columns*sc)
        width = 512 if orientation == "Axial" else max(1, round(512/max(1, aspect)))
        height = max(1, round(width*aspect))
        rgb = Image.fromarray(rgb).resize((width,height),Image.Resampling.NEAREST)
        if focus is not None:
            focus_display = np.asarray(Image.fromarray(focus.astype(np.uint8)).resize(
                (width,height), Image.Resampling.NEAREST), dtype=bool)
            rgb = draw_lesion_highlight(rgb, focus_display)
        patch = plane_patch(study,corners)
    except Exception as exc:
        send_plane(channel, None, idx, orientation)
        st.error(f"Linked view unavailable: {exc}")
        return
    with image_col:
        with st.container(border=True):
            mpr_panel_header(orientation, f"Slice {idx+1}")
            st.caption(label)
            st.image(rgb, width="stretch" if orientation == "Axial" else width)
            send_plane(channel, patch, idx, orientation, marker, lesion_name)
            if active is not None and highlight:
                st.caption("Magenta outline: selected lesion. Magenta 3D box: padded annotation bounds.")
            if show_pet:
                gradient = np.tile(np.linspace(0,1,256),(12,1))
                st.image((mpl.colormaps["hot"](gradient)[...,:3]*255).astype(np.uint8),width="stretch" if orientation == "Axial" else width)
                st.caption("0.0 — Relative PET intensity — 1.0")
            elif modality=="PT":
                st.caption("PET intensity scaled per slice; not an SUV measurement.")
            st.caption("Research visualization; no clinical registration validation.")


def nearest_indices(axis, values):
    hi = np.clip(np.searchsorted(axis, values), 0, len(axis)-1)
    lo = np.maximum(hi-1, 0)
    return np.where(np.abs(values-axis[lo]) <= np.abs(values-axis[hi]), lo, hi)


def mpr_jump(lesion, axes, indices, transform, fusion):
    """Select an occupied voxel near the lesion center on the display grid."""
    coords = np.argwhere(lesion["mask"]) + lesion["offset"]
    native = np.column_stack([a[coords[:, i]] for i,a in enumerate(lesion["axes"])])[:, ::-1]
    mapping = lesion_display_transform(lesion, transform, fusion)
    display = map_points(native, mapping.GetInverse() if mapping is not None else None)
    z,y,x = axes
    zi = np.asarray(indices, dtype=int)
    selections = np.column_stack([zi[nearest_indices(z[zi],display[:,2])],
                                  nearest_indices(y,display[:,1]),
                                  nearest_indices(x,display[:,0])])
    snapped = np.column_stack([x[selections[:,2]],y[selections[:,1]],z[selections[:,0]]])
    valid = sample_component(lesion,map_points(snapped,mapping))
    if not valid.any():
        return None
    center = map_points(lesion["center"], mapping.GetInverse() if mapping is not None else None)
    valid_indices = np.flatnonzero(valid)
    best = valid_indices[np.argmin(np.sum((snapped[valid]-center)**2,axis=1))]
    return tuple(map(int,selections[best]))


def cursor_pixel(header, xyz, width, height):
    delta = np.asarray(xyz)-np.asarray(header.ImagePositionPatient,dtype=float)
    orientation = np.asarray(header.ImageOrientationPatient,dtype=float)
    sr,sc = map(float, header.PixelSpacing)
    c = delta @ orientation[:3]/sc
    r = delta @ orientation[3:]/sr
    return ((c+.5)*width/header.Columns-.5, (r+.5)*height/header.Rows-.5)


def mpr_crosshair(rgb, header, xyz, orientation, plane_visibility):
    img = Image.fromarray(np.asarray(rgb,dtype=np.uint8))
    w,h = img.size
    x,y = cursor_pixel(header,xyz,w,h)
    vertical,horizontal = {
        "Axial": ("Sagittal","Coronal"),
        "Coronal": ("Sagittal","Axial"),
        "Sagittal": ("Coronal","Axial")
    }[orientation]
    draw = ImageDraw.Draw(img)
    for line, name in [((x,0,x,h-1),vertical),((0,y,w-1,y),horizontal)]:
        if not plane_visibility.get(name, False):
            continue
        draw.line(line,fill="#101820",width=4)
        draw.line(line,fill=MPR_COLORS[name],width=2)
    return img


def mpr_render_slice(study,kind,data,indices,labels,modality,registration,transform,
                     ct,pet,headers,orientation,index,selected,window,show_pet,
                     opacity,threshold,annotation_opacity,style,active,highlight,xyz,plane_visibility):
    if orientation != "Axial":
        header,pixels,pet_pixels,masks = reformat_plane(data,headers,indices,orientation,index,fusion=kind=="fusion")
    elif kind=="fusion":
        header = headers[index]
        pixels,pet_pixels,masks = load_fused_slice(ct,pet,index)
    else:
        header = headers[index]
        pixels,_ = read_scan_slice(data["paths"][index])
        pet_pixels = None
        masks = {name:np.zeros(pixels.shape,dtype=bool) for name in labels}
        for number,mask in data["masks"].get(index,[]):
            masks[data["labels"][number]] |= mask
    rgb = render_rgb(pixels,masks,selected,modality,window,pet_pixels if show_pet else None,
                     opacity,threshold,annotation_opacity,style)
    focus = None
    if active is not None and highlight:
        points = display_xyz(header)
        mapping = lesion_display_transform(active,transform,kind=="fusion")
        if orientation!="Axial" and not (kind=="fusion" and active["modality"]=="PT"):
            source_z = native_axes(headers)[0][np.asarray(indices,dtype=int)]
            points[...,2] = source_z[nearest_indices(source_z,points[...,2])]
        focus = sample_component(active,map_points(points,mapping))
    sr,sc = map(float,header.PixelSpacing)
    aspect = header.Rows*sr/(header.Columns*sc)
    width = max(1,round(512/max(1,aspect)))
    height = max(1,round(width*aspect))
    rgb = Image.fromarray(rgb).resize((width,height),Image.Resampling.NEAREST)
    if focus is not None:
        mask = np.asarray(Image.fromarray(focus.astype(np.uint8)).resize((width,height),Image.Resampling.NEAREST),dtype=bool)
        rgb = draw_lesion_highlight(rgb,mask)
    if any(plane_visibility.values()):
        rgb = mpr_crosshair(rgb,header,xyz,orientation,plane_visibility)
    patch = plane_patch(study,plane_geometry(header,study,registration,transform))
    return rgb,patch,width


@st.fragment
def render_mpr_panel(study,kind,data,indices,labels,modality,key,registration,transform,
                     channel,ct,pet,headers,lesions,slots,position,target_for,compact=True,detached=False):
    key = f"{key}-mpr"
    try:
        if headers is None:
            headers = source_headers(tuple(data["paths"]))
        axes = native_axes(headers)
        if len(indices)<2:
            raise ValueError("At least two image slices are required.")
    except Exception as exc:
        st.error(f"Cannot prepare MPR: {exc}")
        send_plane(channel,None,0,patches={name:None for name in MPR_COLORS})
        return
    z,y,x = axes
    keys = [f"{key}-{name}" for name in MPR_COLORS]
    options = [indices,list(range(len(y))),list(range(len(x)))]
    for k, opt, value in zip(keys, options, position["indices"]):
        if st.session_state.get(k) not in opt:
            st.session_state[k] = value
    with st.container():
        st.markdown("**Linked MPR controls**")
        individual = st.checkbox("Show individual controls",value=False,key=f"{key}-individual")
        anatomy_state_key = f"{key}-anatomy-settings"
        anatomy = st.session_state.get(anatomy_state_key, {
            "opacity": .18, "axes": True, "smooth": True,
            "camera_name": "Current view", "camera": None, "reset": None,
        }).copy()
        def anatomy_opacity():
            opacity_key = f"{key}-anatomy-opacity"
            if opacity_key not in st.session_state:
                st.session_state[opacity_key] = anatomy["opacity"]
            return st.slider("3D lung opacity", 0., 1., step=.02,
                             key=opacity_key,
                             disabled=not bool(study.get("lung_mesh")))
        shared_state_key = f"{key}-shared-settings"
        shared = st.session_state.get(shared_state_key, {
            "labels": list(labels), "style": "Outline", "anno": .4, "window": "Lung",
            "pet": kind == "fusion", "opacity": .6 if kind == "fusion" else 0.,
            "threshold": .15 if kind == "fusion" else 0., "crosshairs": True,
        }).copy()
        def annotation_label(name):
            return (f"{'FDG-avid tumor' if name=='Tumor' else name} ({data['annotation_sources'][name]})"
                    if kind=="fusion" else name)
        if compact:
            first = st.container()
            second = third = None
        else:
            first, second, third = st.columns(3)
        # Reserve a position for the slice sliders before display settings, but
        # instantiate them after lesion navigation has updated their state.
        slice_controls = st.container()
        info_slot = st.container() if compact else first.container()
        if not individual:
            for field,value in shared.items():
                widget_key = f"{key}-{field}"
                if widget_key not in st.session_state:
                    st.session_state[widget_key] = value
        with first:
            before = position["indices"]
            active, lesion_name, highlight, marker = _linked_lesion(
                lesions, position, key, target_for, study, registration, transform)
            if position["indices"] != before:
                for k, value in zip(keys, position["indices"]):
                    st.session_state[k] = value
            if not individual:
                shared["crosshairs"] = st.checkbox("Show slice planes and crosshairs", key=f"{key}-crosshairs",
                    help="Show the planes in 3D and their reference lines in all 2D views.")
        if not individual:
            with (st.container() if compact else second):
                shared["labels"] = st.multiselect("Annotations",labels,format_func=annotation_label,key=f"{key}-labels")
                shared["style"] = st.selectbox("Annotation style",["Outline","Filled","Both"],key=f"{key}-style")
                shared["anno"] = st.slider("Annotation opacity",0.,1.,step=.05,key=f"{key}-anno")
                if modality=="CT":
                    shared["window"] = st.selectbox("CT window",["Lung","Soft tissue","Bone"],key=f"{key}-window")
            with (st.container() if compact else third):
                if kind=="fusion":
                    shared["pet"] = st.checkbox("Show PET activity",key=f"{key}-pet")
                    shared["opacity"] = st.slider("PET opacity",0.,1.,step=.05,key=f"{key}-opacity")
                    shared["threshold"] = st.slider("Minimum PET intensity",0.,1.,step=.05,key=f"{key}-threshold")
                anatomy["opacity"] = anatomy_opacity()
        st.session_state[shared_state_key] = shared
        selected,window,show_pet,opacity,threshold,annotation_opacity,style,show_planes = (
            shared[k] for k in ("labels","window","pet","opacity","threshold","anno","style","crosshairs"))
        shared_settings = (selected,window,show_pet,opacity,threshold,annotation_opacity,style)
        settings_by_view = {name:shared_settings for name in MPR_COLORS}
        plane_visibility = {name:show_planes for name in MPR_COLORS}
        if individual:
            st.caption("Each view has its own display settings. Slice positions remain linked.")
            anatomy_col, *view_cols = (st.tabs(["3D", "Axial", "Coronal", "Sagittal"]) if compact else st.columns(4))
            with anatomy_col:
                st.markdown('<span style="color:#a58bd4">●</span> <b>3D anatomy display</b>', unsafe_allow_html=True)
                # Persist controls when the individual section is hidden.
                axis_key, smooth_key, camera_key = (f"{key}-anatomy-{name}" for name in ("axes","smooth","camera"))
                for widget_key, field in ((axis_key,"axes"), (smooth_key,"smooth"), (camera_key,"camera_name")):
                    if widget_key not in st.session_state:
                        st.session_state[widget_key] = anatomy[field]
                anatomy["axes"] = st.checkbox("Show anatomical axes (mm)", key=axis_key)
                anatomy["opacity"] = anatomy_opacity()
                anatomy["smooth"] = st.checkbox("Smooth shading", key=smooth_key)
                camera_name = st.selectbox("Camera orientation", ["Current view", *CAMERAS], key=camera_key)
                anatomy["camera_name"] = camera_name
                anatomy["camera"] = _camera(camera_name) if camera_name != "Current view" else None
                if st.button("Reset camera", key=f"{key}-anatomy-reset"):
                    target = camera_name if camera_name != "Current view" else "Oblique"
                    anatomy["camera"] = _camera(target)
                    anatomy["reset"] = uuid.uuid4().hex
                st.caption("Click the surface names below the model to toggle visibility.")
            for name,col in zip(MPR_COLORS,view_cols):
                vk = f"{key}-individual-{name}"
                with col:
                    st.markdown(f'<span style="color:{MPR_COLORS[name]}">●</span> <b>{name} display</b>',unsafe_allow_html=True)
                    initial = {
                        "labels":list(selected), "style":style, "anno":annotation_opacity,
                        "window":window,"pet":show_pet,"opacity":opacity,"threshold":threshold,
                        "plane":show_planes
                    }
                    initial = st.session_state.get(f"{vk}-settings", initial)
                    for field,value in initial.items():
                        widget_key=f"{vk}-{field}"
                        if widget_key not in st.session_state:
                            st.session_state[widget_key]=value
                    plane_visibility[name] = st.checkbox("Show slice plane and its reference lines",
                                                         key=f"{vk}-plane")
                    v_selected = st.multiselect("Annotations",labels,format_func=annotation_label,key=f"{vk}-labels")
                    v_style = st.selectbox("Annotation style",["Outline","Filled","Both"],key=f"{vk}-style")
                    v_anno = st.slider("Annotation opacity",0.,1.,step=.05,key=f"{vk}-anno")
                    v_window = st.selectbox("CT window",["Lung","Soft tissue","Bone"],key=f"{vk}-window") if modality=="CT" else "Lung"
                    v_pet = st.checkbox("Show PET activity",key=f"{vk}-pet") if kind=="fusion" else False
                    v_opacity = st.slider("PET opacity",0.,1.,step=.05,key=f"{vk}-opacity") if kind=="fusion" else 0.
                    v_threshold = st.slider("Minimum PET intensity",0.,1.,step=.05,key=f"{vk}-threshold") if kind=="fusion" else 0.
                    settings_by_view[name]=(v_selected,v_window,v_pet,v_opacity,v_threshold,v_anno,v_style)
                    st.session_state[f"{vk}-settings"] = {
                        "labels": list(v_selected), "window": v_window, "pet": v_pet,
                        "opacity": v_opacity, "threshold": v_threshold, "anno": v_anno,
                        "style": v_style, "plane": plane_visibility[name],
                    }
        st.session_state[anatomy_state_key] = anatomy
        selected_indices=[]
        with slice_controls:
            slider_cols = [st.container() for _ in MPR_COLORS] if compact else st.columns(3)
            for name,opt,k,col in zip(MPR_COLORS,options,keys,slider_cols):
                with col:
                    st.markdown(f'<span style="color:{MPR_COLORS[name]}">●</span> {name}',unsafe_allow_html=True)
                    selected_indices.append(st.select_slider(f"{name} slice",options=opt,key=k,label_visibility="collapsed") if len(opt)>1 else opt[0])
        if active is not None:
            render_lesion_measurements(active)
    position["indices"] = tuple(selected_indices)
    iz,iy,ix = selected_indices
    xyz=np.array([x[ix],y[iy],z[iz]])
    # Render one stable text element before the potentially expensive image updates.
    with info_slot:
        pet_scale = ""
        if any(settings[2] for settings in settings_by_view.values()):
            stops = ", ".join(mpl.colors.to_hex(mpl.colormaps["hot"](v)) for v in np.linspace(0,1,16))
            pet_scale = (
                f'<div style="height:7px;border-radius:4px;background:linear-gradient(to right,{stops});margin:.4rem 0 .15rem"></div>'
                '<div>0.0 — Relative PET intensity — 1.0</div>'
            )
        st.markdown(
            '<div style="font-size:.8rem;line-height:1.45;opacity:.76">'
            f'<div>Shared cursor (LPS mm): {xyz[0]:.1f}, {xyz[1]:.1f}, {xyz[2]:.1f}</div>'
            + pet_scale +
            '<div style="margin-top:.3rem">Research visualization; no clinical registration validation.</div></div>',
            unsafe_allow_html=True)
        sync_slot = st.container()
    patches={}
    images = {} if detached else None
    for orientation,index,slot in zip(MPR_COLORS,selected_indices,slots):
        with (nullcontext() if detached else slot.container()):
            with (nullcontext() if detached else st.container(border=True, key=f"vht-mpr-view-{orientation.lower()}")):
                if not detached:
                    mpr_panel_header(orientation, f"Slice {index+1}")
                try:
                    image,patch,width = mpr_render_slice(study,kind,data,indices,labels,modality,
                        registration,transform,ct,pet,headers,orientation,index,*settings_by_view[orientation],
                        active,highlight,xyz,plane_visibility)
                    patches[orientation]=patch
                    if detached:
                        images[orientation] = detached_scan_payload(image, index)
                    else:
                        st.image(image,width="stretch")
                except Exception as exc:
                    patches[orientation]=None
                    if detached:
                        images[orientation] = {"label": "Unavailable", "png": None}
                    st.error(f"{orientation} unavailable: {exc}")
    with sync_slot:
        send_plane(channel,None,iz,marker=marker,lesion=lesion_name,patches=patches,
                   plane_visibility=plane_visibility,anatomy=anatomy,images=images)
