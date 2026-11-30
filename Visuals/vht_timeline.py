"""Display explicit source time offsets, not inferred patient-state transitions."""
from numbers import Integral

import plotly.graph_objects as go

# Only fields whose own value represents an event time. Never assign a record's
# follow-up offset to other values in that record.
EVENT_FIELDS = {
    "days_to_initial_pathologic_diagnosis": ("Diagnosis", "Initial pathological diagnosis"),
    "days_to_drug_therapy_start": ("Treatment", "Drug therapy start"),
    "days_to_drug_therapy_end": ("Treatment", "Drug therapy end"),
    "days_to_radiation_therapy_start": ("Treatment", "Radiation therapy start"),
    "days_to_radiation_therapy_end": ("Treatment", "Radiation therapy end"),
    "days_to_last_followup": ("Follow-up", "Last follow-up"),
    "days_to_last_known_alive": ("Follow-up", "Last known alive"),
    "days_to_death": ("Outcome", "Recorded death"),
}
COLORS = {"Diagnosis": "#6366f1", "Treatment": "#0d9488",
          "Follow-up": "#0284c7", "Outcome": "#64748b"}


def extract_timeline(facts):
    """Preserve every source observation, including repeated and negative offsets."""
    events, undated = [], []
    for record in facts:
        count = 0
        for field, (category, label) in EVENT_FIELDS.items():
            day = record.get(field)
            if (not isinstance(day, Integral) or isinstance(day, bool)
                    or record.get("time_units") != "days"
                    or not record.get("time_origin")):
                continue
            events.append({
                "day": int(day), "category": category, "label": label,
                "field": field, "kind": record.get("kind"),
                "context": record.get("record_context"),
                "source_record_id": record.get("source_record_id"),
                "source_row_id": record.get("row_id"),
                "time_origin": record["time_origin"],
                "drug_name": record.get("drug_name") if category == "Treatment" else None,
                "radiation_type": record.get("radiation_type") if category == "Treatment" else None,
                "adjudication_status": record.get("adjudication_status"),
            })
            count += 1
        if not count:
            undated.append({"kind": record.get("kind"), "context": record.get("record_context"),
                            "source_record_id": record.get("source_record_id")})
    events.sort(key=lambda e: (e["time_origin"], e["day"], e["field"],
                              str(e["source_record_id"]), str(e["source_row_id"])))
    return {"events": events, "undated_records": undated}


def timeline_figure(events):
    """Plot distinct rows so duplicate dates and categories remain inspectable."""
    fig = go.Figure()
    for cat, color in COLORS.items():
        items = [(i, e) for i, e in enumerate(events) if e["category"] == cat]
        if not items:
            continue
        fig.add_trace(go.Scatter(
            x=[e["day"] for _, e in items], y=[i for i, _ in items],
            mode="markers", name=cat, marker=dict(size=13, color=color),
            customdata=[i for i, _ in items],
            text=[e["label"] for _, e in items],
            hovertemplate="%{text}<br>Source offset: %{x} days<extra></extra>",
        ))
    fig.update_layout(
        height=max(300, min(1000, 100 + 34 * len(events))),
        margin=dict(l=12, r=24, t=20, b=35),
        xaxis=dict(title="Recorded source offset (days)", zeroline=True),
        yaxis=dict(tickmode="array", tickvals=list(range(len(events))),
                   ticktext=[e["label"] for e in events], autorange="reversed"),
        legend=dict(orientation="h", y=1.12, x=0),
        clickmode="event+select",
    )
    return fig
