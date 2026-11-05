"""Build real research outputs from the preserved model and held-out predictions.

509 evaluation patients use their existing out-of-fold curves, never the final
all-patient refit. Other clinically documented LUAD patients can use the final
model only after checking they were absent from its training patient IDs.
"""
from pathlib import Path
import argparse
import json
import sys
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"ML/survival_demo"
sys.path.insert(0,str(SOURCE))
sys.path.insert(0,str(ROOT/"database/src"))
import vht_survival as model
from lakehouse_poc.lakehouse.predictions import FEATURES, CONTEXT, prediction_identity, validate_prediction
from lakehouse_poc.lakehouse.pilot_inputs import identity


def build(source=SOURCE, output=None):
    source=Path(source);output=Path(output or ROOT/"ML/exports/survival_predictions.json")
    manifest=json.loads((source/"results/run_manifest.json").read_text())
    archive=source/"data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz"
    if model.sha256(archive)!=manifest["source_sha256"] or model.sha256(source/"vht_survival.py")!=manifest["module_sha256"]:
        raise ValueError("Training source or feature pipeline changed")
    # Rebuild feature rows from source bytes; compare them to the archived cohort.
    cohort,screening,_=model.build_cohort(model.load_tables(archive))
    saved=pd.read_csv(source/"results/patient_cohort.csv").set_index("patient_id")
    actual=cohort.set_index("patient_id")
    pd.testing.assert_frame_equal(actual[list(FEATURES)],saved.loc[actual.index,list(FEATURES)],
                                 check_dtype=False,check_index_type=False)
    model_path=source/"models/Cox_clinical.joblib"
    bundle=joblib.load(model_path)  # only the packaged, trusted project artifact
    trained=set(bundle["training_patient_ids"])
    if trained!=set(cohort.patient_id):raise ValueError("Training identity mismatch")
    if not cohort.duration_days.gt(0).all():raise ValueError("Day-zero anchor requires positive training follow-up")
    curves=np.load(source/"results/out_of_fold_curves.npz",allow_pickle=False)
    times=curves["times"].astype(float).tolist()
    ids=curves["patient_id"].tolist();idx={pid:i for i,pid in enumerate(ids)}
    if len(idx)!=len(ids) or set(idx)!=trained:raise ValueError("OOF curve identity mismatch")
    pred=pd.read_csv(source/"results/out_of_fold_predictions.csv")
    pred=pred.loc[pred.model.eq("Cox_clinical")].set_index("patient_id")
    folds=pd.read_csv(source/"results/patient_folds.csv").set_index("patient_id")
    if not pred.index.is_unique or set(pred.index)!=trained:raise ValueError("OOF prediction identity mismatch")
    artifact=model.sha256(model_path)
    curve_sha=model.sha256(source/"results/out_of_fold_curves.npz")
    fold_sha=model.sha256(source/"results/patient_folds.csv")
    model_version="luad-os-cox-20261029-"+identity(artifact,model.sha256(Path(__file__)),
        curve_sha,fold_sha)[:12]
    records=[]
    for _,row in screening.sort_values("patient_id").iterrows():
        pid=row.patient_id
        features={k:None if pd.isna(row[k]) else (float(row[k]) if k in ("age","pack_years") else row[k]) for k in FEATURES}
        source_info={"kind":"clinical_tsv_model_snapshot","archive_name":archive.name,
            "archive_sha256":manifest["source_sha256"],"feature_pipeline_sha256":manifest["module_sha256"],
            "snapshot_id":identity("TCGA-LUAD",pid,manifest["source_sha256"],manifest["module_sha256"],features)}
        r={"schema_version":1,"patient_id":pid,"cohort_id":"TCGA-LUAD",
           "model":{"name":"Cox_clinical","version":model_version,"training_cohort":"TCGA-LUAD",
                    "artifact_sha256":artifact},
           "endpoint":"overall_survival","time_origin":"recorded_diagnosis","time_unit":"days",
           "horizon_reference":"time_origin","prediction_context":CONTEXT,
           "prediction_day":None,"input_cutoff_day":None,"input_bundle_id":None,
           "view_binding":"patient_identity_only","input_snapshot":source_info,
           "features":features,"missing_inputs":[k for k in FEATURES if features[k] is None],
           "status":"unavailable","mode":"unavailable","reason":"No primary clinical diagnosis in the model input archive",
           "evaluation_eligible":False,"patient_excluded_from_model_fit":False,"outer_fold":None,
           "generation_source":None,
           "survival_curve":None,"horizons":[]}
        probabilities=None
        if pid in trained:
            probabilities=curves["Cox_clinical"][idx[pid]].astype(float).tolist()
            if int(pred.loc[pid,"fold"])!=int(folds.loc[pid,"outer_validation_fold"]):raise ValueError("OOF fold mismatch")
            np.testing.assert_allclose([probabilities[times.index(t)] for t in [365.,730.]],
                pred.loc[pid,["survival_12m","survival_24m"]].to_numpy(float),rtol=1e-10,atol=1e-10)
            r.update(mode="out_of_fold",outer_fold=int(pred.loc[pid,"fold"]),evaluation_eligible=True,
                generation_source={"kind":"stored_out_of_fold_curves","artifact_sha256":curve_sha,
                                   "fold_map_sha256":fold_sha})
        elif pd.notna(row.diagnosis_id):
            # Missing outcome does not prevent inference, but prevents validation.
            x=model.validate_new_patients([features])
            probabilities=model.survival_probabilities(bundle["pipeline"],x[list(FEATURES)],times)[0].tolist()
            r.update(mode="refit_unseen_patient",
                generation_source={"kind":"refit_model","artifact_sha256":artifact})
        if probabilities is not None:
            # StepFunction extends its first observed value leftwards. Survival
            # before any positive follow-up is 1; preserve every positive-day
            # probability (including the validated 365/730-day estimates).
            probabilities[0]=1.0
            r.update(status="available",reason=None,patient_excluded_from_model_fit=True,
                survival_curve={"days":times,"probabilities":probabilities,
                    "sampling":"15_day_grid_plus_horizons","day_zero_anchor":"one_before_positive_followup"},
                horizons=[{"day":day,"probability":probabilities[times.index(float(day))]} for day in [365,730]])
        r["prediction_id"]=prediction_identity(r)
        validate_prediction(r);records.append(r)
    output.parent.mkdir(parents=True,exist_ok=True)
    model.write_json(output,{"schema_version":1,"created_at":datetime.now(timezone.utc).isoformat(),
                            "predictions":records})
    counts=pd.Series([r["mode"] for r in records]).value_counts().to_dict()
    print(json.dumps({"output":str(output),"model_version":model_version,"patients":len(records),"modes":counts},indent=2))
    return records


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path)
    args=p.parse_args();build(output=args.output)
