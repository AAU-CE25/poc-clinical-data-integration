"""Standalone controls for verified, scan-specific segmentation surfaces."""
import json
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
    return dict(eye=dict(x=x, y=y, z=z),
                up=dict(x=0, y=1, z=0) if name == "Superior" else dict(x=0, y=0, z=1))


def compact_surface(vertices, faces):
    """Merge only exactly identical vertices; every triangle keeps its coordinates."""
    unique, inverse = np.unique(vertices, axis=0, return_inverse=True)
    return unique, inverse.reshape(-1)[faces]


def enhanced_figure(study):
    """Render once per study. Camera, visibility and opacity controls run in Plotly."""
    roles = available_roles(study)
    fig = imaging_figure(study)
    for role, trace in zip(roles, fig.data):
        vertices, faces = read_surface(study[role + "_mesh"])
        vertices, faces = compact_surface(vertices, faces)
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
    """Self-contained Plotly viewer with Streamlit-style browser-local controls."""
    roles = available_roles(study)
    fig = enhanced_figure(study)
    role_options = "".join(
        f'<label class="option"><input type="checkbox" data-trace="{i}" checked>'
        f'<span class="surface-swatch" style="background:{SURFACE_COLORS[role]}"></span>'
        f'{ROLES[role]}</label>' for i, role in enumerate(roles)
    )
    camera_options = "".join(f'<option>{name}</option>' for name in CAMERAS)
    opacity_control = (
        '<label for="opacity">Lung opacity</label><div class="opacity-slider" id="opacity-slider" style="--position:18%">'
        '<div class="range-value" id="opacity-value">0.18</div>'
        '<input id="opacity" type="range" min="0" max="1" step="0.02" value="0.18"></div>'
        if "lung" in roles else
        '<label for="opacity">Lung opacity</label><input id="opacity" type="range" disabled>'
    )
    script = """
    const graph = document.getElementById('{plot_id}');
    const cameras = CAMERAS_JSON;
    const roleNames = ROLES_JSON;
    const camera = document.getElementById('camera');
    const opacity = document.getElementById('opacity');
    const chips = document.getElementById('chips');
    const inputs = [...document.querySelectorAll('[data-trace]')];
    function renderChips() {
      chips.replaceChildren();
      inputs.filter(input => input.checked).forEach(input => {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.className = 'chip';
        chip.textContent = roleNames[Number(input.dataset.trace)] + ' ×';
        chip.setAttribute('aria-label', 'Hide ' + roleNames[Number(input.dataset.trace)]);
        chip.addEventListener('click', event => {
          event.preventDefault();
          event.stopPropagation();
          input.checked = false;
          input.dispatchEvent(new Event('change'));
        });
        chips.appendChild(chip);
      });
      if (!chips.children.length) {
        const empty = document.createElement('span');
        empty.textContent = 'Choose surfaces';
        empty.className = 'muted';
        chips.appendChild(empty);
      }
    }
    inputs.forEach(input => {
      input.addEventListener('change', () => {
        Plotly.restyle(graph, {visible: input.checked}, [Number(input.dataset.trace)]);
        renderChips();
      });
    });
    renderChips();
    camera.addEventListener('change', () => {
      Plotly.relayout(graph, {'scene.camera': cameras[camera.value]});
    });
    document.getElementById('reset').addEventListener('click', () => {
      Plotly.relayout(graph, {'scene.camera': cameras[camera.value]});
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
        document.getElementById('opacity-slider').style.setProperty('--position', (Number(opacity.value) * 100) + '%');
      });
      opacity.addEventListener('change', () => {
        Plotly.restyle(graph, {opacity: Number(opacity.value)}, [LUNG_INDEX]);
      });
    }
    """.replace("CAMERAS_JSON", json.dumps({name: _camera(name) for name in CAMERAS})).replace(
        "ROLES_JSON", json.dumps([ROLES[role] for role in roles])).replace(
        "LUNG_INDEX", str(roles.index("lung") if "lung" in roles else -1))
    plot = fig.to_html(full_html=False, include_plotlyjs=True, div_id="anatomy-plot",
                       config={"scrollZoom": True, "displaylogo": False, "responsive": True},
                       post_script=script, default_width="100%")
    theme = theme if theme in ("light", "dark") else "auto"
    # Controls are parsed BEFORE the Plotly post_script can execute, despite
    # being placed to the right of the plot with CSS grid.
    return f"""<!doctype html><html lang="en" data-theme="{theme}"><meta charset="utf-8">
    <style>
      :root {{color-scheme:light;--fg:#31333f;--field:#f0f2f6;--border:#d6d6d8;--muted:#666;--chip-bg:#ffe6e6;--chip-fg:#a72e36;--accent:#ff4b4b;--panel:#fff}}
      @media(prefers-color-scheme:dark) {{:root:not([data-theme="light"]) {{color-scheme:dark;--fg:#fafafa;--field:#262730;--border:#464854;--muted:#a3a8b8;--chip-bg:#682d39;--chip-fg:#fff;--panel:#16181c}}}}
      :root[data-theme="dark"] {{color-scheme:dark;--fg:#fafafa;--field:#262730;--border:#464854;--muted:#a3a8b8;--chip-bg:#682d39;--chip-fg:#fff;--panel:#16181c}}
      * {{box-sizing:border-box}}
      body {{margin:0;background:transparent;color:var(--fg);font:14px system-ui,sans-serif}}
      .layout {{display:grid;grid-template-columns:minmax(0,2.5fr) minmax(220px,1fr);gap:24px;align-items:start}}
      .plot {{grid-column:1;grid-row:1;min-width:0;overflow:hidden;border-radius:5px}}
      aside {{grid-column:2;grid-row:1;min-width:0;padding:0 2px}}
      h3 {{font-size:16px;margin:0 0 20px;font-weight:600}}
      label {{display:block;margin:16px 0 8px;font-weight:400}}
      input {{accent-color:var(--accent)}}
      select,.reset,summary {{width:100%;border:1px solid var(--border);border-radius:7px;min-height:40px;padding:8px 10px;background:var(--field);color:var(--fg);font:inherit}}
      select {{margin-bottom:12px}}
      summary {{cursor:pointer;display:flex;align-items:center;gap:6px;justify-content:space-between;list-style:none}}
      summary::-webkit-details-marker {{display:none}}
      .chips {{display:flex;gap:5px;flex-wrap:wrap;min-width:0;align-items:center}}
      .chip {{border:0;border-radius:5px;padding:5px 7px;background:var(--chip-bg);color:var(--chip-fg);font:inherit;cursor:pointer;text-align:left}}
      details {{position:relative}}
      .menu {{padding:6px;background:var(--panel);border:1px solid var(--border);border-radius:6px;margin-top:4px}}
      .option,.axis {{display:flex;gap:8px;align-items:center;margin:8px 0}}
      .option {{padding:5px;cursor:pointer}}
      .surface-swatch {{display:inline-block;width:11px;height:11px;border-radius:3px;flex:none}}
      .opacity-slider {{position:relative;padding:18px 0 6px;margin:0 6px 20px;--track:#c8c9ce}}
      :root[data-theme="dark"] .opacity-slider {{--track:#454545}}
      @media(prefers-color-scheme:dark) {{:root:not([data-theme="light"]) .opacity-slider {{--track:#454545}}}}
      .range-value {{position:absolute;top:-2px;left:clamp(10px,var(--position),calc(100% - 10px));transform:translateX(-50%);color:var(--accent);font-size:13px;line-height:17px;white-space:nowrap;pointer-events:none}}
      .opacity-slider input[type=range] {{appearance:none;-webkit-appearance:none;display:block;width:100%;height:4px;border:none;border-radius:0;margin:8px 0;background:linear-gradient(to right,var(--accent) 0%,var(--accent) var(--position),var(--track) var(--position),var(--track) 100%);cursor:pointer}}
      .opacity-slider input[type=range]::-webkit-slider-thumb {{appearance:none;-webkit-appearance:none;width:12px;height:12px;border:0;border-radius:50%;background:var(--accent);cursor:grab}}
      .opacity-slider input[type=range]::-moz-range-thumb {{width:12px;height:12px;border:0;border-radius:50%;background:var(--accent);cursor:grab}}
      .opacity-slider input[type=range]:focus-visible {{outline:2px solid var(--accent);outline-offset:6px}}
      .reset {{width:auto;background:transparent;cursor:pointer;margin-top:14px}}
      .reset:hover {{border-color:var(--accent);color:var(--accent)}}
      .muted,p {{color:var(--muted);font-size:12px;line-height:1.5}}
      @media(max-width:760px) {{.layout {{grid-template-columns:1fr}} aside {{grid-row:1;grid-column:1}} .plot {{grid-row:2;grid-column:1}}}}
    </style>
    <div class="layout">
      <aside aria-label="Display controls">
        <h3>Display controls</h3>
        <label>Visible surfaces</label>
        <details><summary><span class="chips" id="chips"></span><span aria-hidden="true">⌄</span></summary>
          <div class="menu">{role_options}</div>
        </details>
        {opacity_control}
        <label for="camera">Camera orientation</label>
        <select id="camera">{camera_options}</select>
        <label class="axis"><input type="checkbox" id="axes" checked>Show anatomical axes (mm)</label>
        <label class="axis"><input type="checkbox" id="smooth-shading" checked>Smooth shading</label>
        <button type="button" class="reset" id="reset">Reset camera</button>
        <p>Drag to rotate, scroll to zoom. All surfaces retain their original relative geometry. Smooth shading changes lighting only.</p>
      </aside>
      <div class="plot">{plot}</div>
    </div></html>"""
