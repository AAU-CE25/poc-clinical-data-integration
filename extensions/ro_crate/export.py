"""Export one immutable VHT persistence run without loading or replaying a history."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "database/src"))

from lakehouse_poc.vht_replay.execution import ENDPOINT, MODEL_ID, MODEL_VERSION
from lakehouse_poc.vht_replay.identity import SCHEMA_VERSION, canonical_json, digest
from lakehouse_poc.vht_replay.observations import FIXTURE_COHORT, LUAD, Clock, PatientKey
from lakehouse_poc.vht_replay.records import AnalysisStore, RecordError
from lakehouse_poc.vht_replay.state import StateSelector


BASE = "https://w3id.org/ro/crate/1.1"
PROFILE = "https://w3id.org/ro/wfrun/process/0.5"
PROJECT = "https://github.com/AAU-CE25/poc-clinical-data-integration"
METADATA = "ro-crate-metadata.json"


def _support(run):
    """Check links across stored objects without issuing a new request."""
    state, request, decision = run["issued_state"], run["request"], run["eligibility"]
    inputs, selector = request["inputs"], state["selector"]
    scope = StateSelector(**{**selector, "patient_key": PatientKey(**selector["patient_key"])})
    clocks = {FIXTURE_COHORT: Clock.SIMULATED, LUAD: Clock.RECORDED}
    model = (request["model_id"], request["model_version"])
    if (model != (MODEL_ID, MODEL_VERSION) or run["endpoint"] != ENDPOINT
            or scope.clock_mode != clocks[scope.patient_key.cohort_id]
            or decision["eligible"] is not True or decision["primary_reason"] != "eligible"
            or (decision["adapter_id"], decision["adapter_version"]) != model):
        raise RecordError("Expected a successful single-patient persistence run.")

    state_key = {k: state[k] for k in ("selector", "projector_version", "observation_ids", "status_evidence")}
    state_id = digest({"schema_version": SCHEMA_VERSION, **state_key})
    if (not state_id == state["state_id"] == request["state_id"] == decision["state_id"]
            or state["source_digest"] != request["source_digest"]
            or not digest(run["policy"]) == request["policy_key"] == decision["policy_key"]
            or request["request_id"] != digest({k: v for k, v in request.items() if k != "request_id"})
            or request["input_fingerprint"] != digest(inputs)):
        raise RecordError("Inconsistent state, source, policy or request identity.")

    rows = {row["observation_id"]: row for row in state["observations"]}
    ids = request["input_observation_ids"]
    if (len(rows) != len(state["observations"]) or sorted(rows) != state["observation_ids"]
            or any(row["patient_key"] != request["patient_key"] or not 0 <= row["day"] <= scope.event_cutoff_day
                   for row in rows.values())):
        raise RecordError("Observations do not match the issued patient state.")
    if (not ids or not ids == inputs["observation_ids"] == state["status_evidence"]["contributing_ids"]
            or decision["resolved_inputs"] != inputs or run["output"] != inputs["label"]
            or any(rows[key]["normalized_value"] != inputs["label"] or rows[key]["day"] != inputs["observed_day"]
                   for key in ids)):
        raise RecordError("Inconsistent supporting observations, input or output.")
    return [rows[key] for key in ids]


def _check_evaluation(item, run):
    selector = item["evaluation_selector"]["state"]
    issued = run["issued_state"]["selector"]
    scope = {k: item[k] for k in ("schema_version", "run_id", "comparison_rule_version",
                                   "evaluation_patient_revision", "evaluation_selector", "source_digest")}
    targets = item["target_observations"]
    StateSelector(**{**selector, "patient_key": PatientKey(**selector["patient_key"])})
    if (item["evaluation_id"] != digest(scope) or selector["patient_key"] != issued["patient_key"]
            or selector["clock_mode"] != issued["clock_mode"]
            or selector["event_cutoff_day"] < issued["event_cutoff_day"]
            or (issued["clock_mode"] == Clock.SIMULATED and selector["arrival_cutoff"] < issued["arrival_cutoff"])
            or selector["patient_revision"] != item["evaluation_patient_revision"]
            or sorted(row["observation_id"] for row in targets) != item["target_observation_ids"]
            or any(row["patient_key"] != issued["patient_key"] or row["day"] != item["target_day"]
                   or not issued["event_cutoff_day"] < row["day"] <= selector["event_cutoff_day"]
                   for row in targets)):
        raise RecordError("Inconsistent evaluation for this issuance.")


def _read(store, patient, run_id):
    run = store.get_run(patient, run_id)
    support = _support(run)
    # get_run returns the payload. Pin the original envelope bytes to that
    # verified read before including them, even if the source changed meanwhile.
    kind = f"runs/{digest(asdict(patient))}"
    original = (store.root / kind / f"{run_id}.json").read_bytes()
    expected = {"schema_version": SCHEMA_VERSION, "kind": kind, "key": run_id,
                "digest": digest(run), "payload": run}
    if original != canonical_json(expected).encode():
        raise RecordError("Issued envelope changed or is not in canonical store format.")
    evaluations = store.list_evaluations(patient, run_id)
    for item in evaluations:
        _check_evaluation(item, run)
    return run, original, support, evaluations


def _ref(identity):
    return {"@id": identity}


def _json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _package(run, original, support, evaluations):
    request = run["request"]
    action = _ref("#run-" + run["run_id"])
    tool = _ref(PROJECT + "#" + request["model_id"])
    synthetic = request["patient_key"]["cohort_id"] == FIXTURE_COHORT
    case = "Synthetic fixture" if synthetic else "TCGA-LUAD recorded evidence"
    files, entities = {}, []

    def add(name, title, content, **properties):
        files[name] = content
        entities.append({"@id": name, "@type": "File", "name": title,
                         "encodingFormat": "application/json" if name.endswith(".json") else "text/markdown",
                         "sha256": hashlib.sha256(content).hexdigest(), **properties})
        return _ref(name)

    add("issued-run.json", "Original AnalysisStore envelope", original, about=action, dateCreated=run["created_at"])
    inputs = [
        add("request.json", "Execution request and resolved input", _json(request), identifier=run["request_id"]),
        add("policy.json", "Evidence policy", _json(run["policy"]), identifier=request["policy_key"]),
        add("support.json", "Supporting observations in input ID order", _json(support)),
    ]
    result = {"endpoint": run["endpoint"], "output": run["output"]}
    output = add("output.json", "Issued endpoint and label", _json(result))
    for item in evaluations:
        key = item["evaluation_id"]
        add(f"evaluation-{key}.json", "Retrospective comparison", _json(item), identifier=key, about=action)
    add("README.md", "Reading this export", f"""# {case}

One recorded-status persistence run. The endpoint is the next usable dated
recorded tumor status. This research baseline has no clinical validation.

issued-run.json is the original store envelope. Its payload contains the
issued_state (selector, source, revision, observations and status evidence),
eligibility, request, policy, output and record creation time. Clinical days
are relative to recorded diagnosis. Only the synthetic fixture has an arrival
sequence. Real event order does not establish historical availability.

The other files were created for export. request.json, policy.json and
support.json represent the request, policy and contributing rows. output.json
represents the original result. Their filenames are export conventions.
The artifact digest identifies adapter source only.
Any evaluation-*.json files are separate saved comparisons, never inputs.
The root datePublished is export time. No execution boundaries or agent
were recorded. This package grants no rights to redistribute source data.
""".encode())

    graph = [
        {"@id": METADATA, "@type": "CreativeWork", "conformsTo": _ref(BASE), "about": _ref("./")},
        {"@id": BASE, "@type": "CreativeWork", "name": "RO-Crate 1.1"},
        {"@id": PROFILE, "@type": "CreativeWork", "name": "Process Run Crate", "version": "0.5"},
        {"@id": "./", "@type": "Dataset", "name": f"VHT persistence run - {case}",
         "description": "One issued next-record status computation with its evidence and saved comparisons.",
         "datePublished": datetime.now(timezone.utc).isoformat(), "license": _ref("#rights"),
         "conformsTo": _ref(PROFILE), "mentions": action, "hasPart": [_ref(name) for name in files]},
        {"@id": "#rights", "@type": "CreativeWork", "name": "No licence supplied by the source record",
         "description": "This export grants no additional permissions."},
        {**tool, "@type": "SoftwareApplication", "name": "Recorded status persistence", "url": PROJECT,
         "identifier": request["model_id"], "softwareVersion": str(request["model_version"])},
        {**action, "@type": "CreateAction", "identifier": run["run_id"], "instrument": tool,
         "name": "Issue a next-record status label", "description": f"{case}. Persist the resolved status label.",
         "object": inputs, "result": output},
        *entities,
    ]
    files[METADATA] = _json({"@context": [BASE + "/context", {"sha256": "http://schema.org/sha256"}],
                             "@graph": graph})
    return files


def export_run(root, patient, run_id, destination):
    """Write a new directory outside the source store. Never replace an export."""
    store = AnalysisStore(Path(root).resolve())
    destination = Path(destination).absolute()
    if destination.resolve().is_relative_to(store.root):
        raise ValueError("Choose an export directory outside the analysis store.")
    try:
        files = _package(*_read(store, patient, run_id))
    except (KeyError, TypeError, AttributeError) as exc:
        raise RecordError("Incomplete or malformed issued run or evaluation.") from exc
    destination.mkdir()
    for name, content in files.items():
        with (destination / name).open("xb") as handle:
            handle.write(content)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("cohort", choices=[LUAD, FIXTURE_COHORT])
    parser.add_argument("patient")
    parser.add_argument("run_id")
    parser.add_argument("destination", type=Path, help="New directory under an existing parent outside the store")
    args = parser.parse_args()
    try:
        print(export_run(args.store, PatientKey(args.cohort, args.patient), args.run_id, args.destination))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
