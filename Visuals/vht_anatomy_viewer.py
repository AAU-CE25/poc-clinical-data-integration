"""Standalone controls for verified, scan-specific segmentation surfaces."""
import base64
import gzip
import json
from functools import lru_cache
from pathlib import Path
import numpy as np
from vht_imaging import imaging_figure, read_surface

ROLES = {"lung": "Lungs", "tumour": "Tumor annotation", "nodule": "Nodule annotation"}
SURFACE_COLORS = {"lung": "#568da5", "tumour": "#d94736", "nodule": "#8746bc"}
CAMERAS = {
    "Oblique": (1.35, 2.3, .7),
    "Anterior": (0, 2.8, 0),
    "Posterior": (0, -2.8, 0),
    "Patient right": (2.8, 0, 0),
    "Patient left": (-2.8, 0, 0),
    "Superior": (0, 0, 2.8),
}


def available_roles(study):
    return [r for r in ROLES if study.get(r + "_mesh")]


def _camera(name):
    x, y, z = CAMERAS[name]
    # Move the camera closer along each preset's viewing direction.
    return dict(eye=dict(x=.82*x, y=.82*y, z=.82*z),
                up=dict(x=0, y=1, z=0) if name == "Superior" else dict(x=0, y=0, z=1))


def compact_surface(vertices, faces):
    """Merge only exactly identical vertices; every triangle keeps its coordinates."""
    unique, inverse = np.unique(vertices, axis=0, return_inverse=True)
    return unique, inverse.reshape(-1)[faces]


def smooth_lung_geometry(vertices, faces, spacing_mm):
    """Bounded Taubin-style smoothing of a display copy; preserve connectivity."""
    from scipy.sparse import csr_matrix
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    spacing = np.asarray(spacing_mm, dtype=float)
    if spacing.size != 3 or not np.isfinite(spacing).all() or (spacing <= 0).any():
        raise ValueError("Valid source voxel spacing is required for geometric smoothing.")
    # Cap displacement relative to the smallest voxel dimension.
    limit = min(3.0, float(spacing.max()))
    edges = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    edges, counts = np.unique(edges, axis=0, return_counts=True)
    # Pin boundaries and non-manifold edge vertices.
    pinned = np.zeros(len(vertices), dtype=bool)
    pinned[edges[counts != 2].ravel()] = True
    row = np.concatenate([edges[:, 0], edges[:, 1]])
    col = np.concatenate([edges[:, 1], edges[:, 0]])
    adj = csr_matrix((np.ones(len(row)), (row, col)), shape=(len(vertices), len(vertices)))
    degree = np.asarray(adj.sum(axis=1)).ravel()
    pinned |= degree == 0
    denominator = np.maximum(degree, 1)[:, None]
    result = vertices.copy()
    for _ in range(20):
        for weight in (.5, -.42):
            delta = adj @ result / denominator - result
            candidate = result + weight * delta
            displacement = candidate - vertices
            norm = np.linalg.norm(displacement, axis=1)
            scale = np.minimum(1., limit / np.maximum(norm, 1e-15))
            result = vertices + displacement * scale[:, None]
            result[pinned] = vertices[pinned]
    distances = np.linalg.norm(result - vertices, axis=1)
    metrics = {"limit_mm": limit, "mean_mm": float(distances.mean()),
               "rms_mm": float(np.sqrt(np.mean(distances ** 2))),
               "max_mm": float(distances.max())}
    return result, metrics


def _geometry_payload(fig, roles, study):
    if "lung" not in roles:
        return None
    trace = fig.data[roles.index("lung")]
    vertices = np.column_stack([trace.x, trace.y, trace.z])
    faces = np.column_stack([trace.i, trace.j, trace.k])
    try:
        smoothed, metrics = smooth_lung_geometry(vertices, faces, study.get("seg_spacing_mm"))
    except (ValueError, TypeError):
        return None
    # Lossless compression of all three float64 coordinate arrays.
    raw = np.ascontiguousarray(smoothed.T, dtype="<f8").tobytes()
    encoded = base64.b64encode(gzip.compress(raw, compresslevel=1, mtime=0)).decode("ascii")
    return {"compressed_coords": encoded, "vertex_count": len(smoothed), "metrics": metrics}


def enhanced_figure(study):
    """Render once per study. Camera, visibility and opacity controls run in Plotly."""
    roles = available_roles(study)
    fig = imaging_figure(study)
    for role, trace in zip(roles, fig.data):
        vertices, faces = read_surface(study[role + "_mesh"])
        vertices, faces = compact_surface(vertices, faces)
        # Float32 is exact for native STL coordinates. Keep float64 whenever
        # conversion would alter even one coordinate (e.g. other mesh formats).
        compact = vertices.astype(np.float32)
        if np.array_equal(compact.astype(vertices.dtype), vertices):
            vertices = compact
        trace.x, trace.y, trace.z = vertices.T
        trace.i, trace.j, trace.k = faces.T
        trace.name = ROLES[role]
        trace.hovertemplate = ROLES[role] + "<extra></extra>"
        trace.visible = True
        trace.showlegend = True
        # Interpolate normals across shared vertices, without changing any vertex
        # coordinates or face connectivity. Keep the original geometry intact.
        trace.flatshading = False
        trace.color = SURFACE_COLORS[role]
        trace.lighting = dict(ambient=.55, diffuse=.85, specular=.21,
                              roughness=.72, fresnel=.08)
        trace.lightposition = dict(x=1000, y=2000, z=2500)

    revision = str(study.get("seg_sop_uid", study["study_uid"]))
    fig.update_layout(
        height=620, margin=dict(l=12, r=12, t=12, b=12),
        showlegend=False,
        paper_bgcolor="#f6f9fc", plot_bgcolor="#f6f9fc", font=dict(color="#193044"),
        uirevision=revision,
        scene=dict(domain=dict(x=[0, 1], y=[0, 1]), camera=_camera("Oblique"),
                   uirevision=revision, bgcolor="#f6f9fc"),
    )
    fig.layout.updatemenus = []
    fig.layout.sliders = []
    return fig


def inspect_role(study, role):
    """Report mesh and source segment metadata, not clinical measurements."""
    if role not in available_roles(study):
        raise ValueError("Annotation surface is unavailable.")
    vertices, faces = read_surface(study[role + "_mesh"])
    segments = [
        {"Segment number": s.get("number"), "Source label": s.get("label"),
         "Algorithm type": s.get("algorithm_type"), "Algorithm": s.get("algorithm"),
         "Positive source voxels": s.get("positive_voxels")}
        for s in (study.get("preparation") or {}).get("segments", [])
        if s.get("role") == role
    ]
    return {"vertices": len(vertices), "triangles": len(faces), "segments": segments}


def viewer_html(study, theme=None):
    """Reuse identical HTML while limiting the in-process cache to two viewers."""
    signature = tuple((path, Path(path).stat().st_size, Path(path).stat().st_mtime_ns)
                      for role in available_roles(study) for path in [str(study[role + "_mesh"])])
    return _cached_viewer_html(json.dumps(study,sort_keys=True,default=str), theme, signature)


def clear_viewer_cache():
    _cached_viewer_html.cache_clear()


@lru_cache(maxsize=2)
def _cached_viewer_html(study_json, theme, signature):
    return _generate_viewer_html(json.loads(study_json), theme)


def _generate_viewer_html(study, theme=None):
    """Self-contained Plotly viewer with browser-local controls."""
    roles = available_roles(study)
    fig = enhanced_figure(study)
    fig.update_layout(height=620, showlegend=True,
                      legend=dict(orientation="h", x=0, y=0,
                                  font=dict(color="#193044", size=13), bgcolor="#f6f9fc"),
                      margin=dict(l=5,r=5,t=10,b=35))
    fig.update_layout(scene=dict(domain=dict(x=[0,1], y=[.08,1])))
    geometry = _geometry_payload(fig, roles, study)
    if geometry is not None:
        metrics = geometry["metrics"]
        geometry_control = (
            '<label class="axis"><input type="checkbox" id="smooth-geometry">Smooth lung geometry (optional)</label>'
            '<p id="geometry-note">Original segmentation surface displayed.</p>'
            '<p>Display-only smoothing. Tumor and nodule geometry is unchanged. '
            f'Mean vertex displacement: {metrics["mean_mm"]:.3f} mm; '
            f'RMS: {metrics["rms_mm"]:.3f} mm; maximum: {metrics["max_mm"]:.3f} mm.</p>'
        )
    else:
        geometry_control = '<p>Geometric smoothing unavailable for this study.</p>'
    camera_options = "".join(
        f'<button type="button" class="camera-option" data-camera="{name}" role="option" '
        f'aria-selected="{str(name=="Oblique").lower()}">{name}</button>' for name in CAMERAS
    )
    opacity_control = (
        '<label for="opacity">3D lung opacity <span id="opacity-value">0.18</span></label>'
        '<input id="opacity" type="range" min="0" max="1" step="0.02" value="0.18" style="--position:18%">'
        if "lung" in roles else
        '<label for="opacity">3D lung opacity (unavailable)</label><input id="opacity" type="range" disabled>'
    )
    script = """
    const graph = document.getElementById('{plot_id}');
    const cameras = CAMERAS_JSON;
    let camera = 'Oblique';
    const cameraMenu = document.getElementById('camera-menu');
    const opacity = document.getElementById('opacity');
    const geometry = GEOMETRY_JSON;
    const geometryToggle = document.getElementById('smooth-geometry');
    if (geometry && geometryToggle) {
      const lung = graph.data[LUNG_INDEX];
      let smoothed = null;
      let loading = false;
      function decode(encoded, dtype = 'f8') {
        const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
        const view = new DataView(bytes.buffer);
        const width = dtype === 'f4' ? 4 : 8;
        const values = new Float64Array(bytes.length / width);
        for (let i = 0; i < values.length; i++) {
          values[i] = width === 4 ? view.getFloat32(i * width, true) : view.getFloat64(i * width, true);
        }
        return values;
      }
      const original = [lung.x, lung.y, lung.z].map(values =>
        values && values.bdata ? decode(values.bdata, values.dtype) : Array.from(values));
      if (typeof DecompressionStream === 'undefined') {
        geometryToggle.disabled = true;
        document.getElementById('geometry-note').textContent =
          'Optional smoothing requires a browser with gzip decompression support.';
      }
      geometryToggle.addEventListener('change', async event => {
        if (loading) return;
        const note = document.getElementById('geometry-note');
        try {
          if (event.target.checked && !smoothed) {
            loading = true;
            geometryToggle.disabled = true;
            note.textContent = 'Preparing smoothed display surface…';
            const bytes = Uint8Array.from(atob(geometry.compressed_coords), c => c.charCodeAt(0));
            const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
            const buffer = await new Response(stream).arrayBuffer();
            const count = geometry.vertex_count;
            if (buffer.byteLength !== count * 3 * 8) throw new Error('Invalid smoothing payload');
            const view = new DataView(buffer);
            smoothed = [0, 1, 2].map(axis => {
              const values = new Float64Array(count);
              for (let i = 0; i < count; i++) values[i] = view.getFloat64((axis * count + i) * 8, true);
              return values;
            });
          }
          const coords = event.target.checked ? smoothed : original;
          await Plotly.restyle(graph, {
            x: [Array.from(coords[0])],
            y: [Array.from(coords[1])],
            z: [Array.from(coords[2])]
          }, [LUNG_INDEX]);
          note.textContent = event.target.checked
            ? 'Smoothed display surface; geometry differs from original.'
            : 'Original segmentation surface displayed.';
        } catch (error) {
          geometryToggle.checked = false;
          note.textContent = 'Optional smoothing unavailable: ' + error.message;
        } finally {
          loading = false;
          geometryToggle.disabled = false;
        }
      });
    }
    const options = [...document.querySelectorAll('[data-camera]')];
    options.forEach(option => {
      option.addEventListener('click', () => {
        camera = option.dataset.camera;
        document.getElementById('camera-value').textContent = camera;
        options.forEach(item => item.setAttribute('aria-selected', String(item === option)));
        cameraMenu.open = false;
        Plotly.relayout(graph, {'scene.camera': cameras[camera]});
      });
    });
    document.addEventListener('click', event => {
      if (!cameraMenu.contains(event.target)) cameraMenu.open = false;
    });
    document.getElementById('reset').addEventListener('click', () => {
      Plotly.relayout(graph, {'scene.camera': cameras[camera]});
    });
    document.getElementById('axes').addEventListener('change', event => {
      const visible = event.target.checked;
      Plotly.relayout(graph, {
        'scene.xaxis.visible': visible, 'scene.yaxis.visible': visible,
        'scene.zaxis.visible': visible
      });
    });
    document.getElementById('smooth-shading').addEventListener('change', event => {
      // Only lighting normals change. No geometry update or server interaction.
      Plotly.restyle(graph, {flatshading: !event.target.checked});
    });
    if (opacity && !opacity.disabled) {
      opacity.addEventListener('input', () => {
        document.getElementById('opacity-value').textContent = Number(opacity.value).toFixed(2);
        opacity.style.setProperty('--position', (Number(opacity.value) * 100) + '%');
      });
      opacity.addEventListener('change', () => {
        Plotly.restyle(graph, {opacity: Number(opacity.value)}, [LUNG_INDEX]);
      });
    }
    """.replace("CAMERAS_JSON", json.dumps({name: _camera(name) for name in CAMERAS})).replace(
        "LUNG_INDEX", str(roles.index("lung") if "lung" in roles else -1)).replace(
        "GEOMETRY_JSON", json.dumps(geometry))
    plot = fig.to_html(full_html=False, include_plotlyjs=True, div_id="anatomy-plot",
                       config={"scrollZoom": True, "displaylogo": False, "responsive": True},
                       post_script=script, default_width="100%")
    theme = theme if theme in ("light", "dark") else "auto"
    # The controls precede Plotly's script in the HTML, but are positioned beside the plot.
    return f"""<!doctype html><html lang="en" data-theme="{theme}"><meta charset="utf-8">
    <style>
      :root {{color-scheme:light;--fg:#31333f;--field:#f0f2f6;--border:#d6d6d8;--muted:#666;--accent:#cf4555;--track:#c8c9ce;--panel:#fff}}
      @media(prefers-color-scheme:dark) {{:root:not([data-theme="light"]) {{color-scheme:dark;--fg:#e5e7eb;--field:#292724;--border:#45413c;--muted:#9a9997;--track:#454545;--panel:#171614}}}}
      :root[data-theme="dark"] {{color-scheme:dark;--fg:#e5e7eb;--field:#292724;--border:#45413c;--muted:#9a9997;--track:#454545;--panel:#171614}}
      * {{box-sizing:border-box}}
      html,body {{margin:0;background:transparent;color:var(--fg);font:14px system-ui,sans-serif}}
      .layout {{display:grid;grid-template-columns:minmax(0,2.1fr) minmax(240px,1fr);gap:20px;align-items:start}}
      .plot {{grid-column:1;grid-row:1;min-width:0;overflow:hidden;border-radius:6px}}
      .controls {{grid-column:2;grid-row:1;padding:4px 2px;display:flex;flex-direction:column;gap:12px;min-width:0}}
      .control-column {{min-width:0}}
      label {{display:block;margin:8px 0}}
      input {{accent-color:var(--accent)}}
      input[type=range] {{--position:18%;appearance:none;-webkit-appearance:none;width:100%;height:4px;margin:18px 0 12px;border-radius:2px;background:linear-gradient(to right,var(--accent) 0%,var(--accent) var(--position),var(--track) var(--position),var(--track) 100%);cursor:pointer}}
      input[type=range]::-webkit-slider-thumb {{appearance:none;-webkit-appearance:none;width:14px;height:14px;border:0;border-radius:50%;background:var(--accent);cursor:grab}}
      input[type=range]::-moz-range-thumb {{width:14px;height:14px;border:0;border-radius:50%;background:var(--accent);cursor:grab}}
      #opacity-value {{color:var(--accent)}}
      .axis {{display:flex;gap:8px;align-items:center;margin:8px 0}}
      .axis input {{margin:0}}
      details {{position:relative}}
      summary {{cursor:pointer;list-style:none}}
      summary::-webkit-details-marker {{display:none}}
      #camera-menu summary,.reset {{border:1px solid var(--border);border-radius:7px;min-height:40px;padding:8px 10px;background:var(--field);color:var(--fg);font:inherit}}
      #camera-menu summary {{display:flex;align-items:center;justify-content:space-between}}
      .menu {{padding:4px;background:var(--panel);border:1px solid var(--border);border-radius:7px;margin-top:4px}}
      .camera-option {{display:block;width:100%;border:0;background:transparent;color:var(--fg);text-align:left;padding:9px 10px;border-radius:4px;cursor:pointer;font:inherit}}
      .camera-option:hover,.camera-option[aria-selected="true"] {{background:var(--field)}}
      .reset {{background:transparent;cursor:pointer;margin-top:10px}}
      .reset:hover {{border-color:var(--accent);color:var(--accent)}}
      .advanced {{margin:8px 0}}
      .advanced>summary {{color:var(--muted);font-size:13px}}
      .muted,p {{color:var(--muted);font-size:12px;line-height:1.5;margin:6px 0}}
      @media(max-width:700px) {{.layout {{grid-template-columns:1fr;gap:12px}} .plot {{grid-column:1;grid-row:1}} .controls {{grid-column:1;grid-row:2}}}}
    </style>
    <div class="layout">
      <aside class="controls" aria-label="3D display controls">
        <strong>3D display controls</strong>
        <div class="control-column">
          {opacity_control}
          <label class="axis"><input type="checkbox" id="axes" checked>Show anatomical axes (mm)</label>
          <label class="axis"><input type="checkbox" id="smooth-shading" checked>Smooth shading</label>
          <details class="advanced"><summary>▸ Optional geometry smoothing</summary>{geometry_control}</details>
        </div>
        <div class="control-column">
          <label>Camera orientation</label>
          <details id="camera-menu"><summary><span id="camera-value">Oblique</span><span aria-hidden="true">⌄</span></summary>
            <div class="menu" role="listbox" aria-label="Camera orientation">{camera_options}</div>
          </details>
          <button type="button" class="reset" id="reset">Reset camera</button>
          <p>Click the surface names below the model to toggle visibility. Drag to rotate; scroll to zoom.</p>
        </div>
      </aside>
      <div class="plot">{plot}</div>
    </div></html>"""
