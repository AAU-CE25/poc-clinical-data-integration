"""Versioned survival outputs linked by patient identity, without changing bundles.

The model inputs came from a separate clinical TSV snapshot. A selected XML
publication is display context, never falsely reported as the model input.
No ML runtime or pickle loading is needed to publish or view the JSON outputs.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from .pilot_inputs import canonical, checksum, identity, require

FEATURES = ("age", "sex", "stage", "smoking_status", "pack_years")
CONTEXT = "retrospective_initial_clinical_annotation"
TABLE = "gold/survival_predictions"


def prediction_identity(record):
    return identity({k: v for k, v in record.items() if k != "prediction_id"})


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def validate_prediction(record):
    require(isinstance(record, dict), "Prediction must be an object")
    for field in ("patient_id", "cohort_id", "prediction_id"):
        require(isinstance(record.get(field), str) and bool(record[field].strip()), f"Missing {field}")
    require(record.get("schema_version") == 1, "Unsupported prediction schema")
    for key, expected in {
        "endpoint": "overall_survival", "time_origin": "recorded_diagnosis",
        "time_unit": "days", "horizon_reference": "time_origin",
        "prediction_context": CONTEXT, "input_bundle_id": None,
        "prediction_day": None, "input_cutoff_day": None,
        "view_binding": "patient_identity_only",
    }.items():
        require(key in record and record[key] == expected, f"Unsupported or falsely asserted timing/provenance: {key}")
    model = record.get("model", {})
    require(model.get("name") == "Cox_clinical" and model.get("training_cohort") == "TCGA-LUAD",
            "This interface supports the LUAD clinical Cox only")
    require(isinstance(model.get("version"), str) and bool(model["version"]), "Missing model version")
    checksum(model.get("artifact_sha256"), "model artifact")
    source = record.get("input_snapshot", {})
    require(source.get("kind") == "clinical_tsv_model_snapshot", "Unknown input source")
    checksum(source.get("archive_sha256"), "clinical source archive")
    checksum(source.get("feature_pipeline_sha256"), "feature pipeline")
    checksum(source.get("snapshot_id"), "patient input snapshot")
    features = record.get("features")
    require(isinstance(features, dict) and set(features) == set(FEATURES), "Incorrect feature set")
    for field, low, high in [("age",18,100), ("pack_years",0,300)]:
        value = features[field]
        require(value is None or (_number(value) and low <= value <= high), f"Invalid {field}")
    for field, allowed in {
        "sex": ("female", "male"), "stage": ("I", "II", "III", "IV"),
        "smoking_status": ("never", "current", "former_recent", "former_15plus", "former_unknown"),
    }.items():
        require(features[field] is None or features[field] in allowed, f"Invalid {field}")
    require(source["snapshot_id"] == identity(record["cohort_id"], record["patient_id"],
        source["archive_sha256"], source["feature_pipeline_sha256"], features), "Input snapshot identity mismatch")
    require(record.get("missing_inputs") == [k for k in FEATURES if features[k] is None], "Missing-input list mismatch")
    status = record.get("status")
    require(status in ("available", "unavailable"), "Invalid prediction status")
    if status == "unavailable":
        require(record.get("mode") == "unavailable" and bool(record.get("reason")), "Missing unavailable reason")
        require(record.get("survival_curve") is None and record.get("horizons") == [],
                "Unavailable prediction must not contain probability values")
        require(record.get("outer_fold") is None, "Unavailable output has a validation fold")
        require(record.get("generation_source") is None and record.get("evaluation_eligible") is False,
                "Unavailable output cannot claim a generated or evaluated prediction")
    else:
        require(record["cohort_id"] == "TCGA-LUAD", "LUAD model cannot produce a LUSC prediction")
        require(record.get("reason") is None, "Available prediction cannot have an unavailability reason")
        require(any(features[k] is not None for k in ("age", "sex", "stage")), "No clinical inputs")
        require(record.get("mode") in ("out_of_fold", "refit_unseen_patient"), "Unsupported prediction mode")
        if record["mode"] == "out_of_fold":
            require(type(record.get("outer_fold")) is int and 1 <= record["outer_fold"] <= 5,
                    "OOF prediction requires its held-out fold")
            require(record.get("evaluation_eligible") is True, "OOF eligibility mismatch")
        else:
            require(record.get("outer_fold") is None and record.get("evaluation_eligible") is False,
                    "Refit inference is not an evaluated OOF result")
        require(record.get("patient_excluded_from_model_fit") is True, "Training exclusion not established")
        generation = record.get("generation_source", {})
        checksum(generation.get("artifact_sha256"), "prediction generation source")
        if record["mode"] == "out_of_fold":
            require(generation.get("kind") == "stored_out_of_fold_curves", "OOF source mismatch")
            checksum(generation.get("fold_map_sha256"), "OOF fold map")
        else:
            require(generation.get("kind") == "refit_model" and
                    generation["artifact_sha256"] == model["artifact_sha256"], "Refit source mismatch")
        curve = record.get("survival_curve", {})
        require(curve.get("sampling") == "15_day_grid_plus_horizons" and
                curve.get("day_zero_anchor") == "one_before_positive_followup", "Unknown curve sampling")
        t, p = curve.get("days", []), curve.get("probabilities", [])
        require(isinstance(t, list) and isinstance(p, list) and len(t) == len(p) and len(t) >= 3,
                "Invalid survival curve shape")
        require(all(_number(x) for x in t+p), "Non-finite curve values")
        require(t[0] == 0 and t[-1] == 730 and all(b>a for a,b in zip(t,t[1:])), "Invalid time grid")
        require(p[0] == 1 and all(0 <= q <= 1 for q in p) and
                all(b <= a+1e-12 for a,b in zip(p,p[1:])), "Invalid survival probabilities")
        horizons = record.get("horizons", [])
        require(len(horizons) == 2 and [h.get("day") for h in horizons] == [365,730], "Invalid horizons")
        for h in horizons:
            require(h["day"] in t and _number(h.get("probability")) and
                    abs(p[t.index(h["day"])]-h["probability"]) < 1e-10, "Curve/horizon mismatch")
    require(record["prediction_id"] == prediction_identity(record), "Prediction checksum/identity mismatch")
    return record


def load_export(path):
    path = Path(path)
    require(path.stat().st_size <= 32_000_000, "Prediction export exceeds size limit")
    envelope = json.loads(path.read_text(encoding="utf-8"))
    require(envelope.get("schema_version") == 1 and isinstance(envelope.get("predictions"), list),
            "Unsupported prediction export")
    rows = envelope["predictions"]
    require(bool(rows), "Empty prediction export")
    keys = set()
    for row in rows:
        validate_prediction(row)
        key = (row["cohort_id"], row["patient_id"], row["model"]["version"])
        require(key not in keys, "Duplicate patient/model version in export")
        keys.add(key)
    return rows


def _schema():
    import pyarrow as pa
    return pa.schema([pa.field(k,pa.string(),nullable=False) for k in
        ("prediction_id", "participant_id", "project_id", "model_version", "status", "prediction_json", "published_at")])


def publish_export(path, lakehouse_root):
    """Append immutable predictions; replaying the same outputs is idempotent."""
    from deltalake import DeltaTable
    from .prototype import append_revisions, bronze, writer_lock
    root = Path(lakehouse_root).resolve()
    predictions = load_export(path)
    now = datetime.now(timezone.utc).isoformat()
    with writer_lock(root):
        publications = DeltaTable(str(root/"gold/patient_bundles")).to_pyarrow_table().to_pylist()
        patients = set()
        for row in publications:
            bundle = json.loads(row["bundle_json"])
            require(identity(bundle) == row["bundle_id"], "Clinical publication checksum mismatch")
            people = bundle["records"]["participants"]
            require(len(people)==1 and people[0]["participant_id"]==bundle["participant_id"]==row["participant_id"],
                    "Clinical publication patient mismatch")
            patients.add((people[0]["project_id"], row["participant_id"]))
        require(all((p["cohort_id"],p["patient_id"]) in patients for p in predictions),
                "Prediction export contains a patient/cohort not published in this lakehouse")
        target = root/TABLE
        previous = [] if not DeltaTable.is_deltatable(str(target)) else DeltaTable(str(target)).to_pyarrow_table().to_pylist()
        versions = {(r["project_id"],r["participant_id"],r["model_version"]):r["prediction_id"] for r in previous}
        for p in predictions:
            key=(p["cohort_id"],p["patient_id"],p["model"]["version"])
            require(key not in versions or versions[key]==p["prediction_id"],
                    "Different output under the same patient/model version; publish a new model version")
        source = bronze(root, {"survival_predictions.json": Path(path).read_bytes()})
        rows = [{"prediction_id":p["prediction_id"], "participant_id":p["patient_id"],
            "project_id":p["cohort_id"], "model_version":p["model"]["version"], "status":p["status"],
            "prediction_json":canonical(p), "published_at":now} for p in predictions]
        version = append_revisions(target,rows,_schema(),"prediction_id")
    return {"table":TABLE,"delta_version":version,"predictions_in_export":len(rows),
        "available":sum(p["status"]=="available" for p in predictions),
        "unavailable":sum(p["status"]=="unavailable" for p in predictions),
        "new_predictions":len({r["prediction_id"] for r in rows}-{r["prediction_id"] for r in previous}),
        "source":source,"patient_bundles_modified":False}


def read_predictions(lakehouse_root, cohort_id, patient_id):
    from deltalake import DeltaTable
    path=Path(lakehouse_root)/TABLE
    if not DeltaTable.is_deltatable(str(path)):
        return []
    table=DeltaTable(str(path)).to_pyarrow_table(filters=[("participant_id","=",patient_id),("project_id","=",cohort_id)])
    result=[];seen=set()
    for row in table.to_pylist():
        p=validate_prediction(json.loads(row["prediction_json"]))
        require(p["patient_id"]==patient_id==row["participant_id"] and p["cohort_id"]==cohort_id==row["project_id"],
                "Prediction patient/cohort mismatch")
        require(p["prediction_id"]==row["prediction_id"] and p["model"]["version"]==row["model_version"]
                and p["status"]==row["status"], "Prediction row/payload mismatch")
        require(p["model"]["version"] not in seen,"Duplicate stored prediction version")
        seen.add(p["model"]["version"]);result.append(p)
    return sorted(result,key=lambda p:p["model"]["version"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export",type=Path)
    parser.add_argument("--lakehouse-root",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(publish_export(args.export,args.lakehouse_root),indent=2))


if __name__=="__main__": main()
