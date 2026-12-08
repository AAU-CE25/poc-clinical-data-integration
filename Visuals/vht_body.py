"""Illustrative anterior body map for anatomical navigation, not patient geometry."""
import plotly.graph_objects as go

REGIONS = {
    "Brain": (0, 8.57),
    "Thyroid": (0, 7.55),
    "Lungs": (-0.57, 6.56),
    "Breast": (-0.70, 6.30),
    "Heart": (0.34, 6.25),
    "Liver": (-0.60, 5.48),
    "Stomach": (0.47, 5.58),
    "Kidneys": (0.65, 5.07),
    "Intestines": (-0.50, 4.25),
    "Bladder": (0, 3.60),
    "Prostate": (0, 3.22),
}

# Generic vector illustration in arbitrary coordinates. No patient-derived anatomy.
BODY = (
    "M -0.35,7.91 Q -0.80,8.20 -0.76,8.70 "
    "Q -0.70,9.25 0,9.29 Q 0.70,9.25 0.76,8.70 "
    "Q 0.80,8.20 0.35,7.91 L 0.35,7.52 "
    "Q 0.53,7.30 1.03,7.24 Q 1.48,7.17 1.65,6.71 "
    "Q 1.84,6.12 1.95,5.57 L 2.30,4.33 "
    "Q 2.43,3.97 2.21,3.84 Q 1.99,3.75 1.86,4.08 "
    "L 1.33,5.48 Q 1.15,5.97 1.04,6.23 "
    "Q 1.00,5.35 0.91,4.80 Q 0.90,4.45 1.01,3.91 "
    "Q 1.12,3.31 0.94,2.54 L 0.75,0.68 "
    "Q 0.72,0.46 0.89,0.25 Q 1.09,0.01 0.68,0.04 "
    "L 0.28,0.04 Q 0.13,0.09 0.18,0.33 L 0.27,0.72 "
    "L 0.16,2.13 Q 0.10,2.82 0,3.12 "
    "Q -0.10,2.82 -0.16,2.13 L -0.27,0.72 L -0.18,0.33 "
    "Q -0.13,0.09 -0.28,0.04 L -0.68,0.04 "
    "Q -1.09,0.01 -0.89,0.25 Q -0.72,0.46 -0.75,0.68 "
    "L -0.94,2.54 Q -1.12,3.31 -1.01,3.91 "
    "Q -0.90,4.45 -0.91,4.80 Q -1.00,5.35 -1.04,6.23 "
    "Q -1.15,5.97 -1.33,5.48 L -1.86,4.08 "
    "Q -1.99,3.75 -2.21,3.84 Q -2.43,3.97 -2.30,4.33 "
    "L -1.95,5.57 Q -1.84,6.12 -1.65,6.71 "
    "Q -1.48,7.17 -1.03,7.24 Q -0.53,7.30 -0.35,7.52 Z"
)
ORGANS = {
    "Brain": [
        "M 0,8.94 Q -0.28,9.05 -0.43,8.84 Q -0.66,8.70 -0.48,8.47 "
        "Q -0.44,8.22 -0.16,8.25 Q 0,8.18 0,8.38 Z",
        "M 0,8.94 Q 0.28,9.05 0.43,8.84 Q 0.66,8.70 0.48,8.47 "
        "Q 0.44,8.22 0.16,8.25 Q 0,8.18 0,8.38 Z",
    ],
    "Thyroid": [
        "M -0.08,7.59 Q -0.38,7.83 -0.35,7.49 Q -0.32,7.30 -0.12,7.42 "
        "L 0.12,7.42 Q 0.32,7.30 0.35,7.49 Q 0.38,7.83 0.08,7.59 Z",
    ],
    "Lungs": [
        "M -0.15,6.92 Q -0.29,7.26 -0.51,7.14 Q -0.79,6.96 -0.91,6.49 "
        "Q -1.02,5.97 -0.83,5.78 Q -0.66,5.63 -0.38,5.75 "
        "Q -0.23,5.84 -0.22,6.15 L -0.15,6.92 Z",
        "M 0.15,6.92 Q 0.29,7.26 0.51,7.14 Q 0.79,6.96 0.91,6.49 "
        "Q 1.02,5.97 0.83,5.78 Q 0.64,5.63 0.48,5.84 "
        "Q 0.38,6.02 0.25,6.18 L 0.15,6.92 Z",
    ],
    "Breast": [
        "M -0.91,6.45 Q -1.02,6.15 -0.71,6.10 Q -0.42,6.15 -0.49,6.45 Q -0.70,6.60 -0.91,6.45 Z",
        "M 0.91,6.45 Q 1.02,6.15 0.71,6.10 Q 0.42,6.15 0.49,6.45 Q 0.70,6.60 0.91,6.45 Z",
    ],
    "Heart": [
        "M 0.27,6.65 Q 0.06,6.75 -0.02,6.51 Q -0.07,6.25 0.14,6.08 "
        "L 0.44,5.85 Q 0.66,6.17 0.62,6.45 Q 0.55,6.69 0.27,6.65 Z"
    ],
    "Liver": [
        "M -0.91,5.74 Q -0.56,5.83 -0.18,5.72 Q 0.10,5.67 0.34,5.60 "
        "Q 0.16,5.40 -0.20,5.33 L -0.79,5.27 Q -0.96,5.41 -0.91,5.74 Z"
    ],
    "Stomach": [
        "M 0.22,5.93 Q 0.12,5.77 0.30,5.66 Q 0.46,5.57 0.42,5.43 "
        "Q 0.36,5.28 0.20,5.27 Q 0.08,5.23 0.18,5.13 "
        "Q 0.59,5.12 0.77,5.43 Q 0.91,5.78 0.63,5.88 "
        "Q 0.39,5.81 0.34,5.96 Z",
    ],
    "Kidneys": [
        "M -0.56,5.38 Q -0.81,5.46 -0.83,5.11 Q -0.81,4.76 -0.57,4.75 "
        "Q -0.37,4.81 -0.45,5.00 Q -0.57,5.07 -0.42,5.18 Q -0.38,5.32 -0.56,5.38 Z",
        "M 0.56,5.60 Q 0.81,5.68 0.83,5.33 Q 0.81,4.98 0.57,4.97 "
        "Q 0.37,5.03 0.45,5.22 Q 0.57,5.29 0.42,5.40 Q 0.38,5.54 0.56,5.60 Z",
    ],
    "Intestines": [
        "M -0.65,4.94 Q -0.83,4.94 -0.82,4.69 L -0.82,4.20 "
        "Q -0.82,3.96 -0.58,3.96 L 0.55,3.96 Q 0.82,3.96 0.82,4.23 "
        "L 0.82,4.69 Q 0.82,4.94 0.59,4.94 Z",
    ],
    "Bladder": [
        "M -0.32,3.75 Q -0.43,3.95 0,3.96 Q 0.43,3.95 0.32,3.75 "
        "Q 0.30,3.49 0.09,3.43 L 0.06,3.31 L -0.06,3.31 "
        "L -0.09,3.43 Q -0.30,3.49 -0.32,3.75 Z",
    ],
    "Prostate": [
        "M -0.18,3.35 Q -0.29,3.17 0,3.10 Q 0.29,3.17 0.18,3.35 Z",
    ],
}
LABELS = {
    "Brain": (2.0, 8.72),
    "Thyroid": (-2.0, 7.75),
    "Lungs": (-2.0, 6.75),
    "Breast": (-2.0, 6.05),
    "Heart": (2.0, 6.65),
    "Liver": (-2.0, 5.48),
    "Stomach": (2.0, 5.85),
    "Kidneys": (2.0, 4.95),
    "Intestines": (-2.0, 4.25),
    "Bladder": (2.0, 3.65),
    "Prostate": (-2.0, 3.20),
}

def body_figure(verified_studies: int, theme=None):
    """Display a generic map with clickable region markers and data-availability cues."""
    dark = theme == "dark"
    available = verified_studies > 0
    body = "#26333e" if dark else "#e8edf2"
    outline = "#657786" if dark else "#9aaab8"
    organ = "#536473" if dark else "#c3cdd7"
    organ_line = "#8395a5" if dark else "#8b9dab"
    text = "#e8eef4" if dark else "#253746"
    muted = "#a6b4c1" if dark else "#566a7a"
    active = "#51cdbc" if dark else "#087f77"
    active_fill = "#1f786f" if dark else "#a1ddd5"
    fig = go.Figure()
    fig.add_shape(type="path", path=BODY, fillcolor=body,
                  line=dict(color=outline, width=1.4), layer="below")
    # Trachea and branching bronchi are only illustrative landmarks.
    fig.add_shape(type="path", path="M 0,7.65 L 0,6.76 L -0.36,6.45 M 0,6.76 L 0.36,6.45",
                  line=dict(color=organ_line, width=3), layer="below")
    # Kidneys are posterior; draw them before the anterior organs.
    for name in ("Brain", "Kidneys", "Lungs", "Thyroid", "Heart", "Breast", "Stomach", "Liver", "Intestines", "Bladder", "Prostate"):
        paths = ORGANS[name]
        highlighted = name == "Lungs" and available
        for path in paths:
            fig.add_shape(type="path", path=path, fillcolor=active_fill if highlighted else organ,
                          line=dict(color=active if highlighted else organ_line, width=1.4),
                          layer="below")
    # Illustrative bowel loops; their geometry is not patient-specific.
    fig.add_shape(type="path", path="M -0.58,4.72 Q -0.25,4.93 -0.06,4.69 Q 0.10,4.51 0.33,4.68 Q 0.65,4.81 0.60,4.48 Q 0.55,4.27 0.26,4.41 Q 0.02,4.59 -0.21,4.35 Q -0.51,4.08 -0.60,4.38 Q -0.64,4.56 -0.37,4.56",
                  line=dict(color=organ_line, width=2.4), layer="below")
    names = list(REGIONS)
    status = [
        "Verified local thoracic annotations" if n == "Lungs" and available
        else "No verified local thoracic annotations" if n == "Lungs"
        else "No patient imaging connected; explore model requirements" for n in names
    ]
    colors = [active if n == "Lungs" and available else muted for n in names]
    for n, color in zip(names, colors):
        x, y = REGIONS[n]; lx, ly = LABELS[n]
        fig.add_shape(type="line", x0=x, y0=y, x1=lx, y1=ly,
                      line=dict(color=color, width=1), layer="below")
    # Both the anatomical indicator and the label are selectable scatter points.
    for locations, mode in [(REGIONS, "markers"), (LABELS, "markers+text")]:
        fig.add_trace(go.Scatter(
            x=[locations[n][0] for n in names], y=[locations[n][1] for n in names],
            customdata=names, text=names if mode == "markers+text" else status,
            hovertext=status, mode=mode,
            textposition=["middle right" if LABELS[n][0] > 0 else "middle left" for n in names],
            textfont=dict(color=text, size=12),
            marker=dict(size=[16 if n == "Lungs" else 11 for n in names], color=colors,
                        line=dict(color=body, width=1.5)),
            selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=1)),
            hovertemplate="%{customdata}<br>%{hovertext}<extra></extra>", showlegend=False,
        ))
    fig.update_layout(
        height=500, margin=dict(l=4, r=4, t=6, b=6),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", hovermode="closest",
        clickmode="event+select", dragmode=False,
        xaxis=dict(visible=False, range=[-3.55, 3.55], fixedrange=True),
        yaxis=dict(visible=False, range=[2.5, 9.6], fixedrange=True,
                   scaleanchor="x", scaleratio=1),
    )
    return fig
