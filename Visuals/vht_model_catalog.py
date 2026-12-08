"""Dependency-free model catalogue and conservative input preflight checks.

This module describes integrations; it does not load model weights or execute a
clinical equation. Passing preflight is not a clinical eligibility assessment.
Image references are deliberately left unverified until a model-specific image
adapter can inspect actual pixels, acquisition metadata and geometry.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


CATALOG_PATH = Path(__file__).resolve().parents[1] / "ML" / "model_catalog.json"
INPUT_TYPES = {"number", "boolean", "enum", "image", "text"}


def load_catalog() -> list[dict]:
    """Return a fresh catalogue; callers may safely modify their own copy."""
    envelope = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    if envelope.get("schema_version") != 1 or not isinstance(envelope.get("models"), list):
        raise ValueError("Unsupported model catalogue schema")
    models = envelope["models"]
    seen = set()
    required = {"id", "name", "organs", "task", "summary", "endpoint", "output_kind",
                "horizons", "population", "input_requirements", "readiness", "runtime",
                "access", "source_url", "limitations", "next_steps"}
    for model in models:
        if not required <= model.keys() or model["id"] in seen:
            raise ValueError("Incomplete or duplicate model catalogue entry")
        seen.add(model["id"])
        fields = set()
        for field in model["input_requirements"]:
            if not {"id", "label", "type", "required", "description"} <= field.keys():
                raise ValueError(f"Incomplete input definition for {model['id']}")
            if field["id"] in fields or field["type"] not in INPUT_TYPES:
                raise ValueError(f"Duplicate or unsupported input for {model['id']}")
            if field["type"] == "enum" and not field.get("options"):
                raise ValueError(f"Missing options for {model['id']}/{field['id']}")
            fields.add(field["id"])
    return models


def get_model(model_id: str) -> dict:
    for model in load_catalog():
        if model["id"] == model_id:
            return model
    raise KeyError(f"Unknown model: {model_id}")


def filter_models(organ: str = "All organs", task: str = "All tasks", query: str = "") -> list[dict]:
    """Filter without conflating anatomical segmentation with prediction."""
    query = query.strip().casefold()
    return [model for model in load_catalog()
            if (organ == "All organs" or organ in model["organs"])
            and (task == "All tasks" or model["task"] == task)
            and (not query or query in " ".join([
                model["id"], model["name"], model["summary"], model["endpoint"],
                model["task"], *model["organs"]]).casefold())]


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def check_inputs(model: dict | str, inputs: dict) -> dict:
    """Check a proposed input payload, without inventing or coercing values.

    Numbers may be given directly in the catalogue's canonical unit, or as
    ``{"value": 47, "unit": "mL/min/1.73m2"}``. No unit conversion is implied.
    Optional absent inputs are not errors. Unknown keys are rejected so a typo
    cannot silently discard a clinical value. A false boolean is a supplied
    value, but an explicit population confirmation must be true.
    """
    if isinstance(model, str):
        model = get_model(model)
    result = {"missing": [], "invalid": [], "supplied": [], "complete": False}
    if not isinstance(inputs, dict):
        result["invalid"].append("Inputs must be a JSON object.")
        return result
    fields = {field["id"]: field for field in model["input_requirements"]}
    for unknown in sorted(set(inputs) - set(fields), key=str):
        result["invalid"].append(f"Unknown input: {unknown}.")
    values = {}
    for field_id, field in fields.items():
        value = inputs.get(field_id)
        explicit_unit = None
        if isinstance(value, dict) and field["type"] == "number":
            if set(value) - {"value", "unit"}:
                result["invalid"].append(f"{field['label']}: unsupported numeric metadata.")
            explicit_unit = value.get("unit")
            value = value.get("value")
        if _empty(value):
            if field["required"]:
                result["missing"].append(field_id)
            continue
        result["supplied"].append(field_id)
        values[field_id] = value
        label = field["label"]
        kind = field["type"]
        if kind == "number":
            if not _finite_number(value):
                result["invalid"].append(f"{label}: enter a finite number, not text or a boolean.")
                continue
            if explicit_unit is not None and explicit_unit != field.get("unit"):
                result["invalid"].append(f"{label}: expected unit {field.get('unit', 'none')}; no conversion was applied.")
            if field.get("integer") and int(value) != value:
                result["invalid"].append(f"{label}: enter a whole number.")
            if "min" in field and value < field["min"]:
                result["invalid"].append(f"{label}: must be at least {field['min']}.")
            if "max" in field and value > field["max"]:
                result["invalid"].append(f"{label}: must be at most {field['max']}.")
            if "min_exclusive" in field and value <= field["min_exclusive"]:
                result["invalid"].append(f"{label}: must be greater than {field['min_exclusive']}.")
            if "max_exclusive" in field and value >= field["max_exclusive"]:
                result["invalid"].append(f"{label}: must be below {field['max_exclusive']}.")
        elif kind == "boolean":
            if type(value) is not bool:
                result["invalid"].append(f"{label}: enter true or false.")
            elif field.get("must_be_true") and value is not True:
                result["invalid"].append(f"{label}: the intended population has not been confirmed.")
        elif kind == "enum":
            if not isinstance(value, str) or value not in field["options"]:
                result["invalid"].append(f"{label}: choose one of {', '.join(field['options'])}.")
        elif kind == "image":
            if not isinstance(value, str) or not value.strip():
                result["invalid"].append(f"{label}: supply an asset reference as text.")
            else:
                result["invalid"].append(
                    f"{label}: reference supplied; actual image compatibility is not verified. "
                    "A model-specific imaging adapter is required.")
        elif kind == "text" and not isinstance(value, str):
            result["invalid"].append(f"{label}: enter text.")
    if model["id"] == "prevent" and values.get("risk_horizon") == "30 years":
        age = values.get("age")
        if _finite_number(age) and age > 59:
            result["invalid"].append("Age: PREVENT 30-year estimates apply only to ages 30–59.")
    result["complete"] = not result["missing"] and not result["invalid"]
    return result
