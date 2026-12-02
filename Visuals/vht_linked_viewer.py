"""Linked research imaging workspace. Geometry is in patient-space millimetres."""
import json
import uuid
import numpy as np
import pydicom
import streamlit as st
import streamlit.components.v1 as components
import plotly.graph_objects as go
import matplotlib as mpl
from scipy.ndimage import binary_erosion
from PIL import Image

from vht_anatomy_viewer import enhanced_figure
from vht_scan_viewer import index_source_scans, load_scan_study, read_scan_slice
from vht_fusion_viewer import find_fusion_pairs, load_fusion_pair, load_fused_slice, series_metadata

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


def linked_scene_html(study, channel):
    fig = go.Figure(base_figure(study))
    lung_index = next((i for i,t in enumerate(fig.data) if t.name=="Lungs"), -1)
    plane_index = len(fig.data)
    fig.add_trace(go.Mesh3d(x=[0]*4,y=[0]*4,z=[0]*4,i=[0,0],j=[1,2],k=[2,3],
                            color="#f4b942",opacity=.35,name="Selected slice plane",
                            hoverinfo="skip",showlegend=False,visible=False))
    fig.update_layout(height=520, showlegend=True,
                      paper_bgcolor="#f6f9fc",font=dict(color="#193044"),
                      legend=dict(orientation="h",x=0,y=0,font=dict(color="#193044",size=13),
                                  bgcolor="#f6f9fc"),
                      margin=dict(l=5,r=5,t=10,b=35))
    script = """
    const graph = document.getElementById('{plot_id}');
    const lungIndex = LUNG_INDEX;
    const planeIndex = PLANE_INDEX;
    const channel = new BroadcastChannel(CHANNEL_NAME);
    const slider = document.getElementById('lung-opacity');
    const value = document.getElementById('lung-value');
    const status = document.getElementById('sync-status');
    if (lungIndex < 0) slider.disabled = true;
    slider.addEventListener('input', () => {
        value.textContent = Number(slider.value).toFixed(2);
        slider.style.setProperty(
            '--position',
            (Number(slider.value) * 100) + '%'
        );
    });
    slider.addEventListener('change', () => {
      if (lungIndex >= 0) Plotly.restyle(graph, {opacity:Number(slider.value)}, [lungIndex]);
    });
    let last = null;
    const toggle = document.getElementById('show-plane');
    function updatePlane() {
      if (!last || !last.patch || !toggle.checked) {
        Plotly.restyle(graph,{visible:false},[planeIndex]);
      } else {
        const p = last.patch;
        Plotly.restyle(graph,{x:[p.map(v=>v[0])],y:[p.map(v=>v[1])],
                               z:[p.map(v=>v[2])],visible:true},[planeIndex]);
      }
    }
    toggle.addEventListener('change', updatePlane);
    channel.onmessage = event => {
      const m = event.data;
      if (!m || m.type !== 'plane') return;
      if (last && last.id === m.id) {
        channel.postMessage({type:'ack',id:m.id});
        return;
      }
      last = m;
      updatePlane();
      status.textContent = m.patch ? 'Linked slice ' + m.slice : 'Selected slice outside model extent';
      channel.postMessage({type:'ack',id:m.id});
    };
    channel.postMessage({type:'request'});
    window.addEventListener('pagehide',()=>channel.close());
    """.replace("LUNG_INDEX",str(lung_index)).replace("PLANE_INDEX",str(plane_index)).replace("CHANNEL_NAME",json.dumps(channel))
    plot = fig.to_html(full_html=False,include_plotlyjs=True,div_id="linked-plot",post_script=script,
                       config={"scrollZoom":True,"displaylogo":False,"responsive":True})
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
    <label><input id="show-plane" type="checkbox" checked> Show slice plane</label>
    <span id="sync-status">Waiting for linked slice...</span></div><div class="linked-plot">""" + plot + "</div></div>"


def send_plane(channel, patch, index):
    payload = {"type":"plane","patch":None if patch is None else patch.tolist(),
               "slice":int(index)+1,"id":uuid.uuid4().hex}
    script = """
    <script>
    const channel = new BroadcastChannel(CHANNEL_NAME);
    const message = PAYLOAD;
    const status = document.getElementById('status');
    function send(){channel.postMessage(message);}
    channel.onmessage = (event) => {
        if(event.data?.type==='request') send();
        if(event.data?.type==='ack' && event.data.id===message.id) {
            clearInterval(timer); status.textContent='Slice position synchronized';
        }
    };
    const timer=setInterval(send,250); send();
    setTimeout(()=>{clearInterval(timer); if(status.textContent==='Synchronizing slice...') status.textContent='Slice sync not acknowledged; reload linked workspace.';},8000);
    window.addEventListener('pagehide',()=>{clearInterval(timer);channel.close();});
    </script>
    """.replace("CHANNEL_NAME",json.dumps(channel)).replace("PAYLOAD",json.dumps(payload))
    components.html('<div id="status" style="font:12px system-ui;color:#888;line-height:20px">Synchronizing slice...</div>'+ script,height=36)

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
            rgb[mask & ~binary_erosion(mask)] = color
    return np.clip(rgb,0,255).astype(np.uint8)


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
            ct, pet = pairs[identifier]
            data = load_fusion_pair(ct, pet)
            headers = data["ct_headers"]
            indices = list(map(int,data["overlap"]))
            labels = list(data["annotation_sources"])
            modality = "CT"
            registration, transform = data["registration"], data["transform"]
        else:
            data = load_scan_study(study["source_seg"], tuple(source_index[identifier]),
                                   str(study["patient_id"]),str(study["study_uid"]),identifier)
            indices = list(range(len(data["paths"])))
            labels = list(data["labels"].values())
            modality = data["modality"]
            registration = transform = None
    except Exception as exc:
        st.error(f"Cannot load linked imaging: {exc}")
        return
    if registration:
        st.warning("Experimentally registered fusion; qualitative assessment only.")
    st.caption("Slice plane in the selected segmentation's coordinate frame. Original surface geometry is preserved.")
    channel = "vht-linked-" + uuid.uuid4().hex
    left, right = st.columns([1, 1.65])
    with left:
        st.markdown("**3D anatomy**")
        try:
            components.html(linked_scene_html(study, channel), height=685, scrolling=True)
            st.caption("Click the surface names below the model to toggle visibility.")
        except Exception as exc:
            st.error(f"Cannot render linked surface: {exc}")
            return
    with right:
        render_slice_panel(study, kind, data, indices, labels, modality, key,
                           registration, transform, channel,
                           ct if kind=="fusion" else None,
                           pet if kind=="fusion" else None,
                           headers if kind=="fusion" else None, label)


@st.fragment
def render_slice_panel(study,kind,data,indices,labels,modality,key,registration,transform,channel,ct,pet,headers,label):
    image_col, controls_col = st.columns([1.3, 1])
    with controls_col:
        st.markdown("**2D controls**")
        if len(indices) == 1:
            idx = indices[0]
        else:
            idx = st.select_slider("Linked slice", options=indices, value=indices[len(indices)//2],
                                   key=f"linked-index-{key}")
        def annotation_label(name):
            if kind == "fusion":
                source = data["annotation_sources"][name]
                display_name = "FDG-avid tumor" if name == "Tumor" else name
                return f"{display_name} ({source})"

            return name

        selected = st.multiselect(
            "Annotations",
            labels,
            default=labels,
            format_func=annotation_label,
            key=f"linked-labels-{key}"
        )
        style = st.selectbox("Annotation style",["Outline","Filled","Both"],key=f"linked-style-{key}")
        annotation_opacity = st.slider("Annotation opacity",0.,1.,.4,.05,key=f"linked-annotation-opacity-{key}")
        window = st.selectbox("CT window",["Lung","Soft tissue","Bone"],key=f"linked-window-{key}") if modality=="CT" else "Lung"
        show_pet = st.checkbox("Show PET activity",True,key=f"linked-pet-{key}") if kind=="fusion" else False
        opacity = st.slider("PET opacity",0.,1.,.6,.05,key=f"linked-pet-opacity-{key}") if kind=="fusion" else 0.
        threshold = st.slider("Minimum PET intensity",0.,1.,.15,.05,key=f"linked-threshold-{key}") if kind=="fusion" else 0.
    try:
        if kind=="fusion":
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
        # Preserve physical pixel proportions.
        sr,sc = map(float,header.PixelSpacing)
        height = max(1, round(512*header.Rows*sr/(header.Columns*sc)))
        rgb = Image.fromarray(rgb).resize((512,height),Image.Resampling.NEAREST)
        patch = plane_patch(study,corners)
    except Exception as exc:
        send_plane(channel, None, idx)
        st.error(f"Linked view unavailable: {exc}")
        return
    with image_col:
        st.markdown("**2D imaging**")
        st.image(rgb,caption=f"{label} · Slice {idx+1}",width="stretch")
        send_plane(channel, patch, idx)
        if show_pet:
            gradient = np.tile(np.linspace(0,1,256),(12,1))
            st.image((mpl.colormaps["hot"](gradient)[...,:3]*255).astype(np.uint8),width="stretch")
            st.caption("0.0 — Relative PET intensity — 1.0")
        elif modality=="PT":
            st.caption("PET intensity scaled per slice; not an SUV measurement.")
        st.caption("Research visualization; no clinical registration validation.")
