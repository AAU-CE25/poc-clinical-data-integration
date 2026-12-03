"""Linked research imaging workspace. Geometry is in patient-space millimetres."""
import json
import uuid
from types import SimpleNamespace
import numpy as np
import pydicom
import streamlit as st
import streamlit.components.v1 as components
import plotly.graph_objects as go
import matplotlib as mpl
from scipy.ndimage import binary_erosion, binary_dilation, label as component_label, find_objects
from PIL import Image

from vht_anatomy_viewer import enhanced_figure
from vht_scan_viewer import index_source_scans, load_scan_study, read_scan_slice
from vht_fusion_viewer import find_fusion_pairs, load_fusion_pair, load_fused_slice, series_metadata, validate_grid, load_candidate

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
    marker_index = len(fig.data)
    for color, width in [("#15202b", 7), ("#ff00ff", 4)]:
        fig.add_trace(go.Scatter3d(x=[0], y=[0], z=[0], mode="lines",
            line=dict(color=color, width=width), hoverinfo="skip",
            name="Selected lesion bounds", showlegend=False, visible=False))
    fig.update_layout(height=520, showlegend=True,
                      paper_bgcolor="#f6f9fc",font=dict(color="#193044"),
                      legend=dict(orientation="h",x=0,y=0,font=dict(color="#193044",size=13),
                                  bgcolor="#f6f9fc"),
                      margin=dict(l=5,r=5,t=10,b=35))
    script = """
    const graph = document.getElementById('{plot_id}');
    const lungIndex = LUNG_INDEX;
    const planeIndex = PLANE_INDEX;
    const markerIndex = MARKER_INDEX;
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
      if (m.marker) {
        const coords = [0,1,2].map(axis => m.marker.map(p => p === null ? null : p[axis]));
        Plotly.restyle(graph,{x:[coords[0],coords[0]],y:[coords[1],coords[1]],
          z:[coords[2],coords[2]],visible:true},[markerIndex,markerIndex+1]);
      } else {
        Plotly.restyle(graph,{visible:false},[markerIndex,markerIndex+1]);
      }
      status.textContent = m.patch ? m.orientation + ' slice ' + m.slice : 'Selected slice outside model extent';
      channel.postMessage({type:'ack',id:m.id});
    };
    channel.postMessage({type:'request'});
    window.addEventListener('pagehide',()=>channel.close());
    """.replace("LUNG_INDEX",str(lung_index)).replace("PLANE_INDEX",str(plane_index)).replace("MARKER_INDEX",str(marker_index)).replace("CHANNEL_NAME",json.dumps(channel))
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


def send_plane(channel, patch, index, orientation="Axial", marker=None, lesion=None):
    payload = {"type":"plane","patch":None if patch is None else patch.tolist(),
               "marker":marker,"lesion":lesion,"slice":int(index)+1,"orientation":orientation,"id":uuid.uuid4().hex}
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
    components.html('<div id="status" style="font:12px/20px system-ui;color:#888">Synchronizing slice...</div>'+script,height=36)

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
    lesions = []
    try:
        if kind == "fusion":
            if data["annotation_sources"].get("Nodules") == "CT":
                lesions.extend(lesion_catalog(data["ct_data"], headers, "Nodules"))
            if data["annotation_sources"].get("Tumor") == "PET":
                pet_source = load_candidate(pet)
                lesions.extend(lesion_catalog(pet_source, source_headers(tuple(pet_source["paths"])), "Tumor"))
        else:
            lesions = lesion_catalog(data, source_headers(tuple(data["paths"])))
    except Exception as exc:
        st.caption(f"Lesion navigation unavailable: {exc}")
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
                           headers if kind=="fusion" else None, label, lesions)


@st.cache_resource(show_spinner=False, max_entries=4)
def source_headers(paths):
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
    with st.expander("Selected lesion measurements", expanded=True):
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
def render_slice_panel(study,kind,data,indices,labels,modality,key,registration,transform,channel,ct,pet,headers,label,lesions):
    image_col, controls_col = st.columns([1.3, 1])
    with controls_col:
        st.markdown("**2D controls**")
        orientation = st.selectbox("Orientation", ["Axial", "Coronal", "Sagittal"],
                                   key=f"linked-orientation-{key}")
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
        active = None
        lesion_name = None
        marker = None
        highlight = False
        slider_key = f"linked-index-{key}-{orientation}"
        if lesions:
            names = ["None"] + [f"{l['name']} ({'PET' if l['modality']=='PT' else l['modality']}) · {l['number']}" for l in lesions]
            choice = st.selectbox("Lesion", range(len(names)), format_func=lambda i: names[i],
                                  key=f"linked-lesion-{key}")
            if choice:
                active = lesions[choice-1]
                lesion_name = names[choice]
                highlight = st.checkbox("Show lesion highlight", value=True,
                                        key=f"linked-highlight-{key}")
                if highlight:
                    try:
                        marker = lesion_bounds(active, study, registration, transform)
                    except ValueError as exc:
                        st.caption(str(exc))
                if st.button("Jump to lesion", key=f"linked-jump-{key}"):
                    try:
                        target_headers = headers if headers is not None else source_headers(tuple(data["paths"]))
                        target = jump_target(active, target_headers, indices, orientation, transform, kind=="fusion")
                        if target is None:
                            st.info("No visible cross-section in this imaging coverage.")
                        else:
                            st.session_state[slider_key] = target
                    except Exception as exc:
                        st.warning(f"Cannot locate lesion: {exc}")
        else:
            st.caption("No lesion annotations available in this source.")
        if len(slice_options) == 1:
            idx = slice_options[0]
        else:
            if st.session_state.get(slider_key) not in slice_options:
                st.session_state[slider_key] = slice_options[len(slice_options)//2]
            idx = st.select_slider("Linked slice", options=slice_options, key=slider_key)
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
        st.markdown("**2D imaging**")
        st.image(rgb,caption=f"{label} · {orientation} slice {idx+1}",
                 width="stretch" if orientation == "Axial" else width)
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
