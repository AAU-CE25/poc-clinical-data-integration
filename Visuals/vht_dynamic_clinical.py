"""Fictional clinical records and versioned example model output for the demo."""
from dataclasses import dataclass
import plotly.graph_objects as go

PROFILE = {
    "Patient ID": "VHT-DEMO-001",
    "Age at baseline": "64 years",
    "Recorded sex": "Female",
    "Histology": "Lung adenocarcinoma",
    "Baseline stage": "IIIA (illustrative)",
    "Smoking history": "Former smoker",
    "Molecular profile": "Not supplied",
    "Data source": "Synthetic demonstration",
}

@dataclass(frozen=True)
class ClinicalObservation:
    day: int
    weight: float
    performance: int
    symptoms: str
    event: str
    center: str

CLINICAL = (
    ClinicalObservation(0, 72.0, 1, "Cough", "Initial diagnosis and baseline assessment", "Demo hospital A"),
    ClinicalObservation(30, 71.0, 1, "Persistent cough", "Follow-up imaging and clinical assessment", "Demo hospital A"),
    ClinicalObservation(60, 69.5, 1, "Cough and fatigue", "Treatment A recorded as initiated", "Demo hospital B"),
    ClinicalObservation(90, 69.0, 1, "Fatigue", "Treatment follow-up", "Demo hospital B"),
    ClinicalObservation(120, 70.0, 1, "Mild fatigue", "Follow-up imaging and assessment", "Demo hospital A"),
    ClinicalObservation(150, 71.0, 0, "No symptoms recorded", "Follow-up assessment", "Demo hospital B"),
)

SURVIVAL_DAYS = (0, 90, 180, 365, 730)
# Invented conditional survival examples anchored at each snapshot, not fitted.
SURVIVAL = (
    (100,96,90,78,59),
    (100,94,87,74,55),
    (100,93,85,70,50),
    (100,95,89,76,57),
    (100,96,91,80,62),
    (100,97,93,83,66),
)

SITES = ("Additional lung lesions", "Liver", "Brain")
SCENARIOS = ("Natural progression", "Treatment A", "Treatment B")
COLORS = ("#c85b64", "#2ca7a0", "#e6a14a")
RISK_DAYS = (0,30,60,90)
# Fixture endpoints at 90 days; each version has all three scenario/site outputs.
RISK_ENDPOINTS = (
    ((26,14,9),(11,6,4),(18,10,6)),
    ((29,16,10),(12,7,5),(20,11,7)),
    ((33,18,12),(14,8,5),(23,13,8)),
    ((28,15,10),(12,6,4),(19,10,7)),
    ((23,12,8),(9,5,3),(16,8,5)),
    ((19,10,7),(8,4,3),(13,7,4)),
)


def clinical_history(version):
    if not 0 <= version < len(CLINICAL):
        raise ValueError("Invalid version")
    return CLINICAL[:version+1]


def survival_samples(version):
    return tuple(zip(SURVIVAL_DAYS,SURVIVAL[version]))


def risk_samples(version,scenario,site):
    endpoint=RISK_ENDPOINTS[version][SCENARIOS.index(scenario)][SITES.index(site)]
    return tuple(zip(RISK_DAYS,[0,round(endpoint*.25,1),round(endpoint*.60,1),endpoint]))


def render_profile(version):
    import streamlit as st
    row=clinical_history(version)[-1]
    sections=(
        ("Patient and diagnosis",(
            ("Cohort","Synthetic LUAD"),("Age at initial pathological diagnosis (years)","64"),
            ("Recorded gender","Female"),("Recorded histology","Lung adenocarcinoma"),
            ("Smoking history",PROFILE["Smoking history"]),("Molecular profile",PROFILE["Molecular profile"]))),
        ("Recorded staging",(("Pathological stage","IIIA (illustrative)"),
                            ("Clinical stage","Not supplied"),("Staging edition","Not supplied"))),
        ("Recorded follow-up",(("Follow-up source records",str(version)),
                               ("Recorded last-follow-up offset (days)",str(row.day)),
                               ("Weight",f"{row.weight:g} kg"),("Performance status",str(row.performance)),
                               ("Recorded symptoms",row.symptoms),("Latest source",row.center))),
    )
    from vht_workspace import clinical_summary_panel
    clinical_summary_panel([(heading,[{"label":label,"value":value} for label,value in items])
                            for heading,items in sections],
                           f"All values are invented · day {row.day} · {row.event}.")


def render_clinical_records(version):
    import streamlit as st
    history=clinical_history(version)
    render_profile(version)
    with st.container(border=True):
        st.markdown("**Received clinical records**")
        st.dataframe([{"Day":r.day,"Source":r.center,"Event":r.event,"Weight (kg)":r.weight,
                       "Performance status":r.performance,"Symptoms":r.symptoms} for r in history],
                     width="stretch",hide_index=True)
        a,b=st.columns(2)
        with a:
            fig=go.Figure(go.Scatter(x=[r.day for r in history],y=[r.weight for r in history],mode="lines+markers"))
            fig.update_layout(height=250,margin=dict(l=5,r=5,t=30,b=20),title="Example weight history",xaxis_title="Day",yaxis_title="kg")
            st.plotly_chart(fig,width="stretch",key="demo-weight-history")
        with b:
            fig=go.Figure(go.Scatter(x=[r.day for r in history],y=[r.performance for r in history],mode="lines+markers",line_shape="hv"))
            fig.update_layout(height=250,margin=dict(l=5,r=5,t=30,b=20),title="Example performance status",xaxis_title="Day",yaxis=dict(range=[0,4],dtick=1))
            st.plotly_chart(fig,width="stretch",key="demo-performance-history")


def render_survival(version):
    import streamlit as st
    with st.container(border=True):
        a,b,c=st.columns(3)
        a.caption("Example model output")
        a.markdown("**Synthetic survival**")
        b.caption("Output version")
        b.write(f"DEMO-FORECAST-v{version+1}")
        c.caption("Prediction context")
        c.write("Illustrative conditional survival")
    from vht_prediction_views import render_survival_samples
    samples=survival_samples(version)
    days=[d for d,_ in samples]
    probabilities=[p/100 for _,p in samples]
    horizons=[{"day":h,"probability":dict(samples)[h]/100} for h in (180,365,730)]
    render_survival_samples(days,probabilities,horizons,"demo-survival",synthetic=True)
    with st.expander("Input data and prediction provenance"):
        st.json({"source":"Fixed synthetic fixture","version":version+1,"origin_day":clinical_history(version)[-1].day,
                 "clinical_model":None,"statistical_coverage":None,"samples":samples})


def render_site_risk(version):
    import streamlit as st
    from vht_progression_views import render_metastatic_risk_controls
    st.caption("Fixed invented cumulative probabilities for new lesions; no estimated clinical risk or treatment effect.")
    st.caption(f"Frozen example output · v{version+1} · day {clinical_history(version)[-1].day}.")
    labels={"Lungs":"Additional lung lesions (intrapulmonary)","Liver":"Liver (distant spread)","Brain":"Brain (distant spread)"}
    examples={name:tuple(tuple(v for _,v in risk_samples(version,name,site)) for site in SITES)
              for name in SCENARIOS}
    render_metastatic_risk_controls("demo-risk",True,labels,days=RISK_DAYS,examples=examples,
                                    origin_label="Days after selected observation",synthetic_context=True)
