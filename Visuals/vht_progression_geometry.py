"""Pure geometry and fixed demonstration outputs for longitudinal visualization."""
from datetime import datetime
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

DAYS = (0, 14, 28, 42, 56, 70, 84)
SCENARIOS = {
    "Natural progression": ("#c85b64", (100, 110, 125, 140, 155, 175, 195)),
    "Treatment A": ("#2ca7a0", (100, 92, 83, 75, 70, 66, 64)),
    "Treatment B": ("#e6a14a", (100, 96, 91, 87, 85, 86, 89)),
}
ROLE_FIELDS = {"Tumor": "tumour_mesh", "Nodules": "nodule_mesh", "Lungs": "lung_mesh"}


def study_date(study):
    """Only explicit valid acquisition dates; publication timestamps are not substitutes."""
    try:
        return datetime.strptime(str(study.get("study_date", "")), "%Y%m%d").date()
    except (ValueError, TypeError):
        return None


def comparison_pairs(studies, role):
    """Same patient, role, algorithm and different dated examinations."""
    field = ROLE_FIELDS[role]
    groups = sorted((s for s in studies if s.get(field) and study_date(s)),
                    key=study_date)
    return [(a,b) for i,a in enumerate(groups) for b in groups[i+1:]
            if study_date(a) < study_date(b)
            and a.get("patient_id") == b.get("patient_id")
            and a.get("study_uid") != b.get("study_uid")
            and a.get("algorithm") and a.get("algorithm") == b.get("algorithm")]


def percent_change(baseline, comparison):
    """Signed relative change; undefined for missing or zero baseline."""
    if baseline is None or comparison is None or not np.isfinite(baseline) or not np.isfinite(comparison) or baseline <= 0:
        return None
    return 100 * (comparison / baseline - 1)


def centered(vertices):
    v = np.asarray(vertices, dtype=float)
    return v - (v.min(axis=0)+v.max(axis=0))/2


def transformed_vertices(vertices, ratio, shape_change=False, day=0):
    """Geometric encoding of an invented relative volume, not a growth model."""
    v = np.asarray(vertices, dtype=float)
    if not np.isfinite(ratio) or ratio <= 0:
        raise ValueError("Positive finite relative volume required")
    center = (v.min(axis=0)+v.max(axis=0))/2
    # A volume-preserving example change in aspect ratio, separate from volume.
    stretch = 1 + .25 * (day / DAYS[-1]) if shape_change else 1.
    factors = np.cbrt(ratio) * np.array([stretch, 1/stretch, 1.])
    return center + (v-center)*factors


def mesh_trace(vertices, faces, color, name, opacity=1.):
    v, f = np.asarray(vertices), np.asarray(faces)
    return go.Mesh3d(x=v[:,0],y=v[:,1],z=v[:,2],i=f[:,0],j=f[:,1],k=f[:,2],
                    color=color,opacity=opacity,name=name,showlegend=False,
                    lighting=dict(ambient=.75,diffuse=.6,specular=.1),
                    hovertemplate=name+"<extra></extra>")


def mesh_comparison(items, baseline=None, fixed_extent=None, units="mm"):
    """Separate, centered RAS scenes with identical millimetre axes and cameras."""
    fig = make_subplots(rows=1,cols=len(items),specs=[[{"type":"scene"}]*len(items)],
                        subplot_titles=[item[0] for item in items])
    extent = max(float(np.max(np.abs(v))) for _,v,_,_ in items)
    if baseline is not None:
        extent=max(extent,float(np.max(np.abs(baseline[0]))))
    extent = max(1.,extent*1.12, float(fixed_extent or 0))
    for col,(name,v,f,color) in enumerate(items,1):
        fig.add_trace(mesh_trace(v,f,color,name),row=1,col=col)
        if baseline is not None:
            fig.add_trace(mesh_trace(*baseline,"#adb6bf","Baseline reference",.18),row=1,col=col)
        axes = [dict(title=label,range=[-extent,extent],showbackground=False)
                for label in (("R (mm)","A (mm)","S (mm)") if units=="mm" else ("X","Y","Z"))]
        fig.update_scenes(xaxis=axes[0],yaxis=axes[1],zaxis=axes[2],
                          aspectmode="cube",camera=dict(eye=dict(x=1.4,y=1.4,z=.85)),
                          row=1,col=col)
    fig.update_layout(height=390,margin=dict(l=0,r=0,t=35,b=0),uirevision="progression-comparison")
    return fig


# Fixed fabricated cumulative-risk samples, for visualization testing alone.
# No clinical model, patient linkage, or treatment efficacy is represented.
SITES = ("Lungs", "Liver", "Brain")
SITE_EXAMPLES = {
    "Natural progression": ((0,3,7,12,19,27,36),(0,1,3,6,10,15,21),(0,1,2,4,7,10,14)),
    "Treatment A": ((0,1,2,4,6,8,11),(0,0,1,2,3,5,7),(0,0,1,1,2,3,4)),
    "Treatment B": ((0,2,4,8,12,17,23),(0,1,2,4,7,10,14),(0,0,1,3,5,7,10)),
}


def risk_change_rates(values, days=DAYS):
    """Average change in cumulative example risk, in pp per 14 days.

    This is not a hazard or a biological rate. The first point has no preceding
    interval and deliberately receives None.
    """
    values = np.asarray(values, dtype=float)
    days = np.asarray(days, dtype=float)
    if (values.ndim != 1 or days.shape != values.shape or len(days) < 2
            or not np.isfinite(values).all() or not np.isfinite(days).all()
            or np.any(np.diff(days) <= 0) or np.any(np.diff(values) < 0)
            or np.any((values < 0) | (values > 100))):
        raise ValueError("Invalid cumulative risk samples or time grid")
    return [None, *(np.diff(values) / np.diff(days) * 14).tolist()]
