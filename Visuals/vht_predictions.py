"""Read-only survival panel. No training library or executable model is loaded."""
from html import escape
import json

import ipywidgets as widgets
import plotly.graph_objects as go

from lakehouse_poc.lakehouse.predictions import FEATURES, read_predictions


class PredictionPanel:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.record = None
        self.last_error = None
        self.figure_widget = None
        self._content = []
        self._closed = False
        self.version = widgets.Dropdown(description="Output:", options=[("No output selected", None)],
                                        layout=widgets.Layout(width="100%"))
        self.status = widgets.HTML()
        self.body = widgets.VBox()
        self.widget = widgets.VBox([self.version, self.status, self.body])
        self.records = {}
        patient = snapshot.participant
        profile = getattr(snapshot, "bundle", {}).get("execution", {}).get("clinic_profile")
        if profile is not None:
            from lakehouse_poc.lakehouse.clinical_harmonization import validate_profile
            validate_profile(profile)
            self.status.value = ("<p><b>Simulated clinical export.</b> Cached patient predictions are not "
                "loaded for this snapshot; it is not a model-input publication.</p>")
        elif patient["project_id"] != "TCGA-LUAD":
            self.status.value = ("<p><b>No prediction for this cohort.</b> "
                "This model has not been validated for " + escape(patient["project_id"]) + ".</p>")
        else:
            try:
                rows = read_predictions(snapshot.root, patient["project_id"], patient["participant_id"])
                self.records = {r["model"]["version"]: r for r in rows}
                self.version.options = [("Select an output version…", None)] + [(v, v) for v in self.records]
                if not rows:
                    self.status.value = "<p>No published survival output for this patient. Run notebook 09 to publish the packaged outputs.</p>"
                elif len(rows) > 1:
                    self.status.value = "<p>Select an output version explicitly; no latest version is assumed.</p>"
            except Exception as exc:
                self.last_error = str(exc)
                self.status.value = "<p><b>Prediction unavailable:</b> " + escape(str(exc)) + "</p>"
        self.version.disabled = not self.records
        self.version.observe(self._changed, names="value")
        if len(self.records) == 1:
            self.version.value = next(iter(self.records))

    def _clear(self):
        self.body.children = ()
        for child in reversed(self._content):
            child.close()
        self._content = []
        self.figure_widget = None
        self.record = None

    def _html(self, value):
        w = widgets.HTML(value)
        self._content.append(w)
        return w

    def _changed(self, change):
        if self._closed:
            return
        self._clear()
        self.last_error = None
        if self.version.value is None:
            self.status.value = "<p>Select an output version explicitly.</p>"
            return
        r = self.records[self.version.value]
        self.record = r
        if r["status"] == "unavailable":
            self.status.value = "<p><b>Insufficient model inputs.</b> " + escape(r["reason"]) + ".</p>"
            return
        try:
            mode = (f"Held-out prediction · outer fold {r['outer_fold']} of 5"
                    if r["mode"] == "out_of_fold" else "Inference for a patient excluded from training · not an evaluated result")
            self.status.value = ("<p><b>" + escape(mode) + "</b></p>"
                "<p>Research output for <b>" + escape(r["patient_id"]) + "</b>. "
                "Probabilities refer to survival from the recorded diagnosis, not survival from today or from the selected scan.</p>")
            cards = "<div style='display:flex;gap:14px;flex-wrap:wrap'>"
            for horizon, label in zip(r["horizons"], ("12 months · 365 days", "24 months · 730 days")):
                cards += ("<div style='padding:14px;border:1px solid #dbe3ec;border-radius:8px;min-width:180px'>"
                    "<div>" + label + "</div><div style='font-size:26px;font-weight:600'>"
                    + f"{100*horizon['probability']:.1f}%</div><div>Estimated overall survival</div></div>")
            cards += "</div>"
            self.figure_widget = go.FigureWidget(data=[go.Scatter(
                x=r["survival_curve"]["days"], y=r["survival_curve"]["probabilities"],
                mode="lines", line={"color":"#167d8d", "shape":"hv"},
                hovertemplate="%{x} days<br>Survival: %{y:.1%}<extra></extra>", name="Estimated survival")])
            self._content.append(self.figure_widget)
            self.figure_widget.update_layout(template="plotly_white", height=300,
                margin={"l":60,"r":20,"t":40,"b":50}, title="Sampled survival curve · research model",
                xaxis={"title":"Days from recorded diagnosis", "range":[0,730],"tickvals":[0,365,730]},
                yaxis={"title":"Estimated survival", "range":[0,1],"tickformat":".0%"}, showlegend=False)
            features = "<table><tr><th>Model input</th><th>Value in model snapshot</th></tr>"
            for key in FEATURES:
                value = r["features"][key]
                features += "<tr><td>" + escape(key) + "</td><td>" + escape(
                    "Missing; handled by the trained pipeline" if value is None else str(value)) + "</td></tr>"
            features += "</table>"
            note = self._html("<p><b>Input source:</b> linked by patient ID. Uses the model's clinical TSV snapshot; "
                "not recalculated from the selected XML publication. Availability dates for the input variables "
                "are unknown, so this is a retrospective initial-clinical annotation, not a validated prediction made at diagnosis.</p>"
                "<p>Internally evaluated on LUAD only; external clinical validation is pending. "
                "No individual confidence interval is available. The 3D surfaces are shown as separate context; "
                "they are not model inputs and do not change this curve.</p>")
            provenance = {k:r[k] for k in ("prediction_id","model","mode","outer_fold","evaluation_eligible",
                "generation_source","input_snapshot","view_binding","input_bundle_id",
                "prediction_context","prediction_day","input_cutoff_day")}
            provenance["viewed_publication_id"] = self.snapshot.bundle_id
            detail = self._html(features + "<pre style='white-space:pre-wrap;overflow-wrap:anywhere'>"
                                + escape(json.dumps(provenance, indent=2)) + "</pre>")
            accordion = widgets.Accordion(children=[detail], selected_index=None)
            accordion.set_title(0,"Inputs and prediction provenance")
            self._content.append(accordion)
            self.body.children = (self._html(cards), self.figure_widget, note, accordion)
        except Exception as exc:
            self._clear()
            self.last_error = str(exc)
            self.status.value = "<p><b>Prediction could not be displayed:</b> " + escape(str(exc)) + "</p>"

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.version.unobserve(self._changed, names="value")
        self._clear()
        for widget in (self.version, self.status, self.body, self.widget):
            widget.close()
