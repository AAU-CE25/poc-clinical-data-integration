"""Generic anatomical navigation map; never a patient-specific reconstruction."""
import plotly.graph_objects as go

# Schematic front view in arbitrary display coordinates.
REGIONS = {
    "Brain": (0, 8.55),
    "Lungs": (0, 6.45),
    "Heart": (0.48, 5.55),
    "Liver": (-0.55, 4.65),
    "Kidneys": (0.62, 3.85),
}


def body_figure(verified_studies: int):
    """Return a navigation figure. The only linked imaging region is the thorax."""
    available = verified_studies > 0
    fig = go.Figure()
    # The outline is a simplified human silhouette, independent of all patient data.
    fig.add_shape(type="circle", x0=-0.67, x1=0.67, y0=7.8, y1=9.15,
                  fillcolor="#e2e8f0", line=dict(color="#94a3b8"))
    outline = (
        "M -0.38,7.85 L -0.38,7.45 L -1.25,7.15 L -1.72,6.65 "
        "L -2.2,4.25 L -1.75,4.12 L -1.15,6.05 L -0.95,4.7 "
        "L -1.0,3.28 L -0.8,0.45 L -0.22,0.45 L 0,2.95 "
        "L 0.22,0.45 L 0.8,0.45 L 1.0,3.28 L 0.95,4.7 "
        "L 1.15,6.05 L 1.75,4.12 L 2.2,4.25 L 1.72,6.65 "
        "L 1.25,7.15 L 0.38,7.45 L 0.38,7.85 Z"
    )
    fig.add_shape(type="path", path=outline, fillcolor="#e2e8f0",
                  line=dict(color="#94a3b8", width=1.5))
    lung_color = "#8bd5cf" if available else "#cbd5e1"
    for x0, x1 in [(-0.83, -0.10), (0.10, 0.83)]:
        fig.add_shape(type="circle", x0=x0, x1=x1, y0=5.65, y1=7.05,
                      fillcolor=lung_color, line=dict(color="#0f766e" if available else "#94a3b8"))
    names = list(REGIONS)
    status = [
        "Verified local thoracic annotations" if name == "Lungs" and available
        else "No verified local thoracic annotations" if name == "Lungs"
        else "Region outside current prototype scope"
        for name in names
    ]
    fig.add_trace(go.Scatter(
        x=[REGIONS[n][0] for n in names], y=[REGIONS[n][1] for n in names],
        customdata=names, text=status, mode="markers",
        marker=dict(size=[23 if n == "Lungs" else 14 for n in names],
                    color=["#0f766e" if n == "Lungs" and available else "#64748b" for n in names],
                    line=dict(color="white", width=2)),
        hovertemplate="%{customdata}<br>%{text}<extra></extra>",
        selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=1)),
        showlegend=False,
    ))
    for name, (x, y) in REGIONS.items():
        fig.add_annotation(x=x, y=y, text=name, showarrow=False,
                           xshift=22 if name in ("Brain", "Lungs", "Heart", "Kidneys") else -22,
                           xanchor="left" if name != "Liver" else "right",
                           font=dict(size=12, color="#334155"), bgcolor="rgba(255,255,255,0.8)")
    fig.update_layout(
        height=460, margin=dict(l=8, r=8, t=8, b=8),
        paper_bgcolor="white", plot_bgcolor="white", hovermode="closest",
        clickmode="event+select", dragmode=False,
        xaxis=dict(visible=False, range=[-2.65, 2.65], fixedrange=True),
        yaxis=dict(visible=False, range=[0.1, 9.5], fixedrange=True,
                   scaleanchor="x", scaleratio=1),
    )
    return fig
