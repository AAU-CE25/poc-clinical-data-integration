"""Selectable model library and input planning, independent of the patient database.

External models are registered integration candidates. This screen never claims
that a prepared request is an executed prediction, and never opens input paths.
"""
from __future__ import annotations

import hashlib
import json

import streamlit as st

from vht_model_catalog import check_inputs, filter_models, get_model, load_catalog
from vht_model_requests import build_request, input_template, parse_inputs


def _label(value):
    return str(value).replace("_", " ")


def _context_key(scope, patient):
    context = [scope, getattr(patient, "patient_id", None),
               getattr(patient, "publication_id", None), getattr(patient, "cohort_id", None),
               getattr(patient, "simulated", False)]
    return "model-library-" + hashlib.sha256(json.dumps(context).encode()).hexdigest()[:16]


def _requirements(model):
    rows = []
    for field in model["input_requirements"]:
        details = field.get("description", "")
        if field.get("options"):
            details += " Allowed values: " + ", ".join(map(str, field["options"])) + "."
        if field.get("must_be_true"):
            details += " Must be confirmed true for the intended population."
        bounds = [f"minimum {field['min']}" if "min" in field else "",
                  f"maximum {field['max']}" if "max" in field else ""]
        bounds = "; ".join(part for part in bounds if part)
        if bounds:
            details += " " + bounds.capitalize() + "."
        rows.append({"Input": field["label"], "Field": field["id"],
                     "Required": "Yes" if field.get("required", True) else "Optional",
                     "Type": field["type"], "Unit": field.get("unit") or "—",
                     "Details": details.strip()})
    return rows


def _render_published_survival(patient, scope, published_loader):
    st.markdown("**Archived diagnosis-origin Cox output**")
    if patient is None:
        st.info("Choose a real LUAD patient in Patient workspace → TCGA publications → Models and outputs to inspect an archived curve.")
        return
    if getattr(patient, "simulated", False):
        st.info("Published survival outputs are withheld for simulated clinic publications.")
        return
    if patient.cohort_id != "TCGA-LUAD":
        st.info("The existing survival model covers TCGA-LUAD. No output is assigned to this cohort.")
        return
    if published_loader is None:
        st.info("A published-output connection is not available in this workspace.")
        return
    try:
        records = published_loader(patient)
    except Exception as exc:
        st.error(f"Published survival output unavailable: {exc}")
        return
    if not records:
        st.info("No published survival output is available for this patient.")
        return
    versions = {row["model"]["version"]: row for row in records}
    version = st.selectbox("Published model output", list(versions),
                           index=0 if len(versions) == 1 else None,
                           placeholder="Choose a published version", key=f"{scope}-published-version")
    if version is None:
        st.caption("Select a version to inspect its curve and input provenance.")
        return
    from vht_prediction_views import render_prediction_output
    render_prediction_output(versions[version], patient, patient.publication_id, version)


def _render_input_planning(model, patient, scope):
    st.markdown("**Input requirements**")
    st.dataframe(_requirements(model), hide_index=True, width="stretch")
    template = json.dumps(input_template(model["id"]), indent=2, allow_nan=False)
    st.download_button("Download blank input template", template,
                       file_name=f"{model['id']}_inputs.json", mime="application/json",
                       key=f"{scope}-template")
    st.caption("Units in the table are the canonical units. Numeric fields also accept an object with value and unit. "
               "Image entries are references for planning; this screen does not open or verify their files.")
    st.markdown("**Prepare an input request**")
    st.caption("Start with blank inputs or enter your own observations. Preparing a request records the intended "
               "model and checked draft inputs; it does not calculate a prediction or schedule a job.")
    if patient is not None:
        st.caption("The selected patient is request context only. Draft values are not copied from the clinical "
                   "publication and are not written back to it.")
    text = st.text_area("Input draft (JSON)", value=template, height=260,
                        key=f"{scope}-inputs")
    fingerprint = hashlib.sha256(text.encode()).hexdigest()
    saved_key = f"{scope}-prepared"
    saved = st.session_state.get(saved_key)
    if saved and saved["fingerprint"] != fingerprint:
        st.session_state.pop(saved_key, None)
        saved = None
    ready = False
    inputs = None
    try:
        inputs = parse_inputs(text)
        checked = check_inputs(model, inputs)
    except (ValueError, TypeError) as exc:
        st.error(str(exc))
        st.session_state.pop(saved_key, None)
    else:
        labels = {field["id"]: field["label"] for field in model["input_requirements"]}
        missing = checked.get("missing", [])
        invalid = checked.get("invalid", [])
        if missing:
            st.info("Required inputs still missing: " + ", ".join(labels.get(name, str(name)) for name in missing))
        if invalid:
            st.warning("Input checks: " + "; ".join(map(str, invalid)))
        ready = checked["complete"]
        if ready:
            st.success("The entered fields pass the draft checks. Runtime setup and model-specific verification are still required.")
        elif not missing and not invalid:
            st.info("Input compatibility still needs verification.")
    if st.button("Prepare request", key=f"{scope}-prepare", disabled=not ready,
                 help="Create a downloadable planning record. All draft input checks must pass."):
        try:
            request = build_request(model["id"], inputs,
                                    patient=getattr(patient, "patient_id", None),
                                    publication_id=getattr(patient, "publication_id", None))
            st.session_state[saved_key] = {"fingerprint": fingerprint, "request": request}
        except (ValueError, TypeError) as exc:
            st.session_state.pop(saved_key, None)
            st.error(f"Request could not be prepared: {exc}")
    saved = st.session_state.get(saved_key)
    if saved and saved["fingerprint"] == fingerprint:
        request = saved["request"]
        st.success("Request prepared for download. No model was executed.")
        blockers = request.get("execution", {}).get("blockers", [])
        if blockers:
            st.write("Before this request can run:")
            for blocker in blockers:
                st.write(f"• {blocker}")
        payload = json.dumps(request, indent=2, ensure_ascii=False, allow_nan=False)
        st.download_button("Download prepared request", payload,
                           file_name=f"{model['id']}_request.json", mime="application/json",
                           key=f"{scope}-request-download")
        with st.expander("Prepared request details"):
            st.json(request)
    st.button("Run model", disabled=True, key=f"{scope}-run",
              help="Interactive inference is not enabled. The existing survival output remains available separately.")
    st.caption("Execution is not enabled for these draft inputs. No result or confidence interval is generated.")


def render_model_library(patient=None, scope="global", initial_organ=None, published_loader=None):
    """Render a working catalog even when no lakehouse or image dataset exists."""
    catalog = load_catalog()
    key = _context_key(scope, patient)
    st.subheader("Model library")
    st.caption("Explore models by organ, inspect their inputs and prepare requests for future execution.")
    if patient is not None:
        publication = getattr(patient, "publication_id", None)
        publication_label = f"publication {publication[:12]}" if publication else "no lakehouse publication linked"
        st.caption(f"Patient context: {patient.patient_id} · {patient.cohort_id} · {publication_label}")
    else:
        st.info("Catalog mode · no patient selected. Model selection and request preparation work without a dataset.")
    a, b, c = st.columns(3)
    a.metric("Selectable models", len(catalog))
    b.metric("Published-output integration", sum(model["id"] == "survival_cox" for model in catalog))
    c.metric("New runtimes pending", sum(model["id"] != "survival_cox" for model in catalog))
    organs = ["All organs", *sorted({organ for model in catalog for organ in model["organs"]})]
    tasks = ["All tasks", *sorted({model["task"] for model in catalog})]
    organ_key = f"{key}-organ"
    if organ_key not in st.session_state:
        st.session_state[organ_key] = initial_organ if initial_organ in organs else "All organs"
    col1, col2, col3 = st.columns([1, 1, 1.4])
    with col1:
        organ = st.selectbox("Organ / system", organs, key=organ_key)
    with col2:
        task = st.selectbox("Task", tasks, format_func=_label, key=f"{key}-task")
    with col3:
        query = st.text_input("Search models", placeholder="Name, organ or endpoint", key=f"{key}-search")
    filtered = filter_models(organ=organ, task=task, query=query)
    st.caption(f"{len(filtered)} of {len(catalog)} models match the filters.")
    if not filtered:
        st.info("No models match these filters. Choose All organs or All tasks, or clear the search.")
        return
    lookup = {model["id"]: model for model in filtered}
    model_key = f"{key}-model"
    if st.session_state.get(model_key) not in lookup:
        st.session_state[model_key] = next(iter(lookup))
    model_id = st.selectbox("Model", list(lookup), format_func=lambda value: lookup[value]["name"], key=model_key)
    model = get_model(model_id)
    selected_scope = f"{key}-{model_id}"
    with st.container(border=True):
        st.markdown(f"### {model['name']}")
        st.write(model["summary"])
        st.caption(" · ".join(model["organs"]) + " · " + _label(model["task"]))
        x, y = st.columns(2)
        x.markdown("**Integration status**")
        x.write(model["readiness"])
        y.markdown("**Output**")
        y.write(_label(model["output_kind"]))
        st.write(f"Endpoint: {model['endpoint']}")
        if model.get("horizons"):
            st.write("Horizons: " + ", ".join(map(str, model["horizons"])))
        st.write(f"Intended population: {model['population']}")
        st.link_button("Model documentation / source", model["source_url"])
    if model_id == "survival_cox":
        _render_published_survival(patient, selected_scope, published_loader)
    else:
        st.info("This model is selectable and has an input contract. Its inference runtime is not connected yet.")
    with st.expander("Scope, access and remaining setup"):
        st.markdown("**Runtime**")
        st.write(model["runtime"])
        st.markdown("**Access / license**")
        st.write(model["access"])
        st.markdown("**Interpretation**")
        for item in model.get("limitations", []):
            st.write(f"• {item}")
        st.markdown("**Before execution**")
        for item in model.get("next_steps", []):
            st.write(f"• {item}")
    _render_input_planning(model, patient, selected_scope)
