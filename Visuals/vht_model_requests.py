"""Portable input plans for the model library; never execute or queue inference.

A plan records user-entered draft inputs and optional patient display context.
It is not a clinical observation, a verified input bundle, or a model result.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from vht_model_catalog import check_inputs, get_model

REQUEST_SCHEMA_VERSION = 1
MAX_INPUT_BYTES = 100_000


def parse_inputs(text: str) -> dict:
    """Parse an editable JSON draft without accepting duplicate keys or NaN."""
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError("Input draft must be JSON text smaller than 100 KB.")

    def reject_constant(value):
        raise ValueError(f"Non-finite JSON value is not supported: {value}")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate input key: {key}")
            result[key] = value
        return result

    try:
        value = json.loads(text, parse_constant=reject_constant,
                           object_pairs_hook=unique_object)
        # Also rejects overflowing numeric literals, e.g. 1e999.
        json.dumps(value, allow_nan=False)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid input JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("Inputs must be a JSON object with named fields.")
    return value


def input_template(model_id: str) -> dict:
    """Nulls deliberately avoid pre-populating invented clinical measurements."""
    model = get_model(model_id)
    return {field["id"]: None for field in model["input_requirements"]}


def build_request(model_id: str, inputs: dict, patient: str | None = None,
                  publication_id: str | None = None) -> dict:
    """Prepare a missing-data-aware request for future adapter implementation.

    Invalid/missing clinical fields remain explicit blockers; a plan can be
    prepared before datasets exist. Structural JSON errors are rejected.
    """
    model = get_model(model_id)
    try:
        text = json.dumps(inputs, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Inputs must contain finite, JSON-serializable values.") from exc
    draft = parse_inputs(text)
    for label, value in (("patient", patient), ("publication_id", publication_id)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{label} must be a non-empty identifier or null.")
    if publication_id is not None and patient is None:
        raise ValueError("A publication context requires a patient identifier.")
    check = check_inputs(model, draft)
    blockers = [f"Missing input: {key}" for key in check["missing"]]
    blockers.extend(check["invalid"])
    if model_id == "survival_cox":
        blockers.append("This module displays published survival outputs; new inference is not connected to the library.")
    else:
        blockers.append("The model runtime and execution adapter are not connected in this release.")
    blockers.append("Pin and verify the exact model/equation version and preprocessing before execution.")
    fingerprint = hashlib.sha256(json.dumps(
        {"model_id": model_id, "inputs": draft, "patient_id": patient,
         "publication_id": publication_id}, sort_keys=True, ensure_ascii=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return {
        "schema_version": REQUEST_SCHEMA_VERSION,
        "request_id": str(uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "planned",
        "model_id": model_id,
        "model_name": model["name"],
        "catalog_entry_sha256": hashlib.sha256(json.dumps(
            model, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest(),
        "model_version": None,
        "artifact_sha256": None,
        "preprocessing_version": None,
        "patient_context": {"patient_id": patient, "publication_id": publication_id,
                            "binding": "display_context_only"},
        "inputs": draft,
        "input_provenance": "user_entered_unverified_draft",
        "input_check": check,
        "input_fingerprint": fingerprint,
        "task": model["task"],
        "endpoint": model["endpoint"],
        "expected_output_kind": model["output_kind"],
        "execution": {"submitted": False, "executed": False,
                      "runtime": model["runtime"], "blockers": blockers},
        "access_requirements": model["access"],
        "result": None,
    }


def request_json(request: dict) -> str:
    return json.dumps(request, indent=2, ensure_ascii=False, allow_nan=False)
