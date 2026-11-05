"""Reproducible TCGA-LUAD overall-survival research benchmark.

One row per patient; fold-local preprocessing; nested patient-level validation.
The endpoint is diagnosis-anchored all-cause mortality. Initial pathological
stage availability is not timestamped: this is a retrospective annotation
benchmark, not a validated live prediction at diagnosis.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import tarfile
import time
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sksurv.ensemble import RandomSurvivalForest
from sksurv.linear_model import CoxPHSurvivalAnalysis
from sksurv.metrics import (brier_score, concordance_index_ipcw,
                           cumulative_dynamic_auc, integrated_brier_score)
from sksurv.nonparametric import kaplan_meier_estimator
from sksurv.util import Surv

SEED = 20261029
HORIZONS = np.array([365.0, 730.0])
EVAL_TIMES = np.unique(np.r_[np.linspace(30, 730, 29), HORIZONS])
CURVE_TIMES = np.unique(np.r_[0, np.arange(15, 731, 15), HORIZONS])
FEATURES = ["age", "sex", "stage", "smoking_status", "pack_years"]
BASIC_FEATURES = ["age", "sex"]
CATEGORIES = {
    "sex": ["female", "male", "Missing"],
    "stage": ["I", "II", "III", "IV", "Missing"],
    "smoking_status": ["never", "former_15plus", "former_recent",
                       "former_unknown", "current", "Missing"],
}
SMOKING_MAP = {
    "Lifelong Non-Smoker": "never",
    "Current Smoker": "current",
    "Current Reformed Smoker for > 15 yrs": "former_15plus",
    "Current Reformed Smoker for < or = 15 yrs": "former_recent",
    "Current Reformed Smoker, Duration Not Specified": "former_unknown",
}
COX_GRID = [{"alpha": a} for a in (0.1, 1.0, 10.0)]
RSF_GRID = [{"min_samples_leaf": leaf, "max_features": mf}
            for leaf in (10, 20) for mf in ("sqrt", 1.0)]
MODEL_NAMES = ["KM", "Cox_age_sex", "Cox_clinical", "RSF_clinical"]
COLORS = {"KM": "#929ba6", "Cox_age_sex": "#b68a58",
          "Cox_clinical": "#167c80", "RSF_clinical": "#5465b3"}


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False,
                         default=lambda x: x.item() if isinstance(x, np.generic) else str(x)),
                         encoding="utf-8")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_tables(archive):
    """Read members without extracting or executing archive contents."""
    missing = {"", "'--", "--", "unknown", "not reported", "not available"}
    tables = {}
    with tarfile.open(archive, "r:gz") as handle:
        for member in handle.getmembers():
            if member.isfile() and member.name.endswith(".tsv"):
                name = Path(member.name).name
                if name in tables:
                    raise ValueError(f"Duplicate table basename: {name}")
                table = pd.read_csv(handle.extractfile(member), sep="\t",
                                    dtype="string", keep_default_na=False)
                tables[name] = table.apply(
                    lambda s: s.str.strip().mask(s.str.strip().str.lower().isin(missing)))
    for name in ["clinical.tsv", "follow_up.tsv", "exposure.tsv"]:
        if name not in tables:
            raise ValueError(f"Missing table: {name}")
    return tables


def unique_patient_table(frame, columns):
    result = frame[list(columns)].drop_duplicates().rename(columns=columns)
    if not result.patient_id.is_unique:
        raise ValueError("Conflicting patient-level values; review before fitting.")
    return result


def build_cohort(tables):
    c, f, e = (tables[n] for n in ("clinical.tsv", "follow_up.tsv", "exposure.tsv"))
    key = "cases.submitter_id"
    demo = unique_patient_table(c, {
        key: "patient_id", "cases.index_date": "index_date",
        "demographic.age_at_index": "age", "demographic.sex_at_birth": "sex",
        "demographic.vital_status": "vital_status", "demographic.days_to_death": "death_day"})
    primary_rows = c.loc[c["diagnoses.diagnosis_is_primary_disease"].eq("true").fillna(False)].copy()
    primary = unique_patient_table(primary_rows, {
        key: "patient_id", "diagnoses.diagnosis_id": "diagnosis_id",
        "diagnoses.ajcc_pathologic_stage": "stage_raw",
        "diagnoses.ajcc_staging_system_edition": "ajcc_edition",
        "diagnoses.primary_diagnosis": "histology"})
    exposure = unique_patient_table(e, {
        key: "patient_id", "exposures.tobacco_smoking_status": "smoking_raw",
        "exposures.pack_years_smoked": "pack_years"})
    follow = f[[key, "follow_ups.follow_up_id", "follow_ups.days_to_follow_up"]].drop_duplicates()
    follow["day"] = pd.to_numeric(follow["follow_ups.days_to_follow_up"], errors="coerce")
    last = follow.loc[follow.day.ge(0)].groupby(key).day.max()
    primary_rows["last_day"] = pd.to_numeric(primary_rows["diagnoses.days_to_last_follow_up"], errors="coerce")
    last_primary = primary_rows.groupby(key).last_day.max()
    s = demo.merge(primary, on="patient_id", how="left", validate="one_to_one")
    s = s.merge(exposure, on="patient_id", how="left", validate="one_to_one")
    for col in ("age", "death_day", "pack_years"):
        s[col] = pd.to_numeric(s[col], errors="coerce").astype(float)
    s["followup_table_day"] = s.patient_id.map(last).astype(float)
    s["diagnosis_followup_day"] = s.patient_id.map(last_primary).astype(float)
    s["last_followup_day"] = s[["followup_table_day", "diagnosis_followup_day"]].max(axis=1)
    s["event"] = s.vital_status.map({"Dead": 1, "Alive": 0})
    s["duration_days"] = np.where(s.event.eq(1).fillna(False), s.death_day, s.last_followup_day)
    s.loc[s.event.isna(), "duration_days"] = np.nan
    s["followup_after_death"] = (s.event.eq(1) & s.last_followup_day.gt(s.death_day)).fillna(False)
    flags = pd.DataFrame({
        "no_primary_diagnosis": s.diagnosis_id.isna(),
        "index_not_diagnosis": ~s.index_date.eq("Diagnosis").fillna(False),
        "unknown_vital_status": s.event.isna(),
        "missing_endpoint_time": s.duration_days.isna(),
        "nonpositive_endpoint_time": s.duration_days.le(0),
        "followup_after_death": s.followup_after_death,
    })
    s["exclusion_reasons"] = flags.apply(lambda row: ";".join(row.index[row.to_numpy(bool)]), axis=1)
    s["eligible"] = ~flags.any(axis=1)
    # Roman-number parsing order matters (IV must precede I).
    s["stage"] = s.stage_raw.str.extract(r"^Stage\s+(IV|III|II|I)(?:[ABC])?$", expand=False)
    unknown_stage = s.stage_raw.notna() & s.stage.isna()
    if unknown_stage.any():
        raise ValueError(f"Unmapped stages: {s.loc[unknown_stage, 'stage_raw'].tolist()}")
    unknown_smoking = s.smoking_raw.notna() & ~s.smoking_raw.isin(SMOKING_MAP)
    if unknown_smoking.any():
        raise ValueError("Unmapped smoking status; update the explicit mapping.")
    s["smoking_status"] = s.smoking_raw.map(SMOKING_MAP)
    # Preserve missing pack-years, including in never-smokers; do not invent zero.
    if s.pack_years.dropna().lt(0).any():
        raise ValueError("Negative pack-years must be reviewed.")
    cohort = s.loc[s.eligible].sort_values("patient_id").reset_index(drop=True).copy()
    cohort["event"] = cohort.event.astype(bool)
    cohort["duration_days"] = cohort.duration_days.astype(float)
    for col in ["sex", "stage", "smoking_status"]:
        cohort[col] = cohort[col].astype(object).where(cohort[col].notna(), np.nan)
    assert cohort.patient_id.is_unique and cohort.duration_days.gt(0).all()
    audit = {
        "case_ids": len(s), "primary_diagnosis_patients": int(s.diagnosis_id.notna().sum()),
        "eligible_patients": len(cohort), "deaths": int(cohort.event.sum()),
        "censored": int((~cohort.event).sum()),
        "excluded_patients": int((~s.eligible).sum()),
        "exclusion_flags_overlap": {k: int(v) for k, v in flags.sum().items()},
        "missing_predictors_in_cohort": cohort[FEATURES].isna().sum().to_dict(),
        "stage_counts": cohort.stage.fillna("Missing").value_counts().to_dict(),
        "horizon_support": [
            {"day": int(t), "observed_at_or_beyond": int(cohort.duration_days.ge(t).sum()),
             "deaths_by_horizon": int((cohort.event & cohort.duration_days.le(t)).sum()),
             "censored_before_horizon": int((~cohort.event & cohort.duration_days.lt(t)).sum())}
            for t in HORIZONS],
        "timing_limitation": "Initial pathological stage and exposure availability dates are not established. Diagnosis-anchored retrospective research benchmark only.",
    }
    return cohort, s, audit


def survival_target(df):
    return Surv.from_arrays(df.event.to_numpy(bool), df.duration_days.to_numpy(float))


def evaluation_target(y):
    """Administrative censoring AFTER the last horizon; retains day-730 deaths.

    This prevents unsupported late validation times from entering IPCW while
    preserving all event/control information needed at days 365 and 730.
    Models are still fitted to the full observed follow-up.
    """
    return Surv.from_arrays(y["event"] & (y["time"] <= 731.0), np.minimum(y["time"], 731.0))


def make_pipeline(name, parameters=None, seed=SEED, n_trees=200):
    parameters = parameters or {}
    basic = name == "Cox_age_sex"
    numeric = ["age"] if basic else ["age", "pack_years"]
    categorical = ["sex"] if basic else ["sex", "stage", "smoking_status"]
    preprocess = ColumnTransformer([
        ("numeric", Pipeline([
            ("impute", SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)),
            ("scale", StandardScaler()),
        ]), numeric),
        ("categorical", Pipeline([
            ("impute", SimpleImputer(strategy="constant", fill_value="Missing")),
            ("encode", OneHotEncoder(categories=[CATEGORIES[c] for c in categorical],
                                      drop="first", handle_unknown="error", sparse_output=False)),
        ]), categorical),
    ], remainder="drop")
    if name.startswith("Cox"):
        model = CoxPHSurvivalAnalysis(alpha=parameters.get("alpha", 1.0), ties="breslow", n_iter=200)
    elif name == "RSF_clinical":
        model = RandomSurvivalForest(n_estimators=n_trees,
                    min_samples_leaf=parameters.get("min_samples_leaf", 10),
                    min_samples_split=2 * parameters.get("min_samples_leaf", 10),
                    max_features=parameters.get("max_features", "sqrt"),
                    random_state=seed, n_jobs=2)
    else:
        raise ValueError(name)
    return Pipeline([("preprocess", preprocess), ("model", model)])


def survival_probabilities(pipeline, x, times):
    times = np.asarray(times, dtype=float)
    functions = pipeline.predict_survival_function(x)
    if any(times.max() > fn.domain[1] for fn in functions):
        raise ValueError("Prediction horizon outside fitted model support.")
    probabilities = np.vstack([fn(times) for fn in functions])
    if not np.isfinite(probabilities).all():
        raise ValueError("Non-finite probabilities.")
    assert np.all((probabilities >= 0) & (probabilities <= 1))
    assert np.all(np.diff(probabilities, axis=1) <= 1e-10)
    return probabilities


def km_at(y, times):
    t, s = kaplan_meier_estimator(y["event"], y["time"])
    pos = np.searchsorted(t, times, side="right") - 1
    return np.where(pos >= 0, s[np.maximum(pos, 0)], 1.0)


def brier_selection_score(y_train, y_val, probabilities):
    return float(brier_score(y_train, evaluation_target(y_val), probabilities, HORIZONS)[1].mean())


def tune_model(name, x, y, seed, n_trees=200):
    grid = COX_GRID if name == "Cox_clinical" else RSF_GRID
    splits = list(StratifiedKFold(3, shuffle=True, random_state=seed).split(x, y["event"]))
    rows = []
    for params in grid:
        scores = []
        for inner, (it, iv) in enumerate(splits):
            pipe = make_pipeline(name, params, seed + inner, n_trees)
            pipe.fit(x.iloc[it], y[it])
            probabilities = survival_probabilities(pipe, x.iloc[iv], HORIZONS)
            scores.append(brier_selection_score(y[it], y[iv], probabilities))
        rows.append({"model": name, "params": params, "inner_mean_brier": float(np.mean(scores)),
                     "inner_fold_scores": scores})
    best = min(rows, key=lambda row: row["inner_mean_brier"])
    return best["params"], rows


def evaluate(y_train, y_val, p_horizons, p_grid):
    y_eval = evaluation_target(y_val)
    bs = brier_score(y_train, y_eval, p_horizons, HORIZONS)[1]
    auc = cumulative_dynamic_auc(y_train, y_eval, 1.0 - p_horizons, HORIZONS)[0]
    concordance = concordance_index_ipcw(y_train, y_eval, 1.0 - p_horizons[:, 1], tau=730.0)[0]
    return {"brier_12m": float(bs[0]), "brier_24m": float(bs[1]),
            "mean_brier_12_24m": float(bs.mean()),
            "auc_12m": float(auc[0]), "auc_24m": float(auc[1]),
            "uno_c_24m": float(concordance),
            "ibs_30_730d": float(integrated_brier_score(y_train, y_eval, p_grid, EVAL_TIMES))}


def nested_benchmark(cohort, output, seed=SEED, n_trees=200):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    x, y = cohort[FEATURES].copy(), survival_target(cohort)
    folds = list(StratifiedKFold(5, shuffle=True, random_state=seed).split(x, y["event"]))
    metrics, tuning, split_rows, prediction_rows = [], [], [], []
    curves = {name: np.full((len(cohort), len(CURVE_TIMES)), np.nan) for name in MODEL_NAMES}
    for fold, (train_ix, val_ix) in enumerate(folds, start=1):
        print(f"Outer fold {fold}/5: train={len(train_ix)}, validation={len(val_ix)}", flush=True)
        assert set(cohort.iloc[train_ix].patient_id).isdisjoint(cohort.iloc[val_ix].patient_id)
        xt, xv, yt, yv = x.iloc[train_ix], x.iloc[val_ix], y[train_ix], y[val_ix]
        split_rows.extend({"patient_id": pid, "outer_validation_fold": fold} for pid in cohort.iloc[val_ix].patient_id)
        for name in MODEL_NAMES:
            if name == "KM":
                ph = np.tile(km_at(yt, HORIZONS), (len(val_ix), 1))
                pg = np.tile(km_at(yt, EVAL_TIMES), (len(val_ix), 1))
                pc = np.tile(km_at(yt, CURVE_TIMES), (len(val_ix), 1))
                params = {}
            else:
                if name == "Cox_age_sex":
                    params = {"alpha": 1.0}
                else:
                    params, rows = tune_model(name, xt, yt, seed + fold * 100, n_trees)
                    tuning.extend(dict(row, outer_fold=fold) for row in rows)
                pipe = make_pipeline(name, params, seed + fold, n_trees)
                pipe.fit(xt, yt)
                ph = survival_probabilities(pipe, xv, HORIZONS)
                pg = survival_probabilities(pipe, xv, EVAL_TIMES)
                pc = survival_probabilities(pipe, xv, CURVE_TIMES)
            scores = evaluate(yt, yv, ph, pg)
            metrics.append(dict(model=name, fold=fold, n_validation=len(val_ix),
                                validation_deaths=int(yv["event"].sum()), **scores))
            curves[name][val_ix] = pc
            for j, idx in enumerate(val_ix):
                prediction_rows.append({"patient_id": cohort.iloc[idx].patient_id,
                    "fold": fold, "model": name, "duration_days": float(yv["time"][j]),
                    "event": bool(yv["event"][j]), "survival_12m": float(ph[j, 0]),
                    "survival_24m": float(ph[j, 1])})
            print(f"  {name}: C={scores['uno_c_24m']:.3f}, mean Brier={scores['mean_brier_12_24m']:.3f}, params={params}", flush=True)
    assert all(np.isfinite(value).all() for value in curves.values())
    metrics = pd.DataFrame(metrics)
    preds = pd.DataFrame(prediction_rows)
    splits = pd.DataFrame(split_rows).sort_values("patient_id")
    assert splits.patient_id.is_unique and len(splits) == len(cohort)
    assert preds.groupby(["model", "patient_id"]).size().eq(1).all()
    metric_columns = ["uno_c_24m", "auc_12m", "auc_24m", "brier_12m", "brier_24m", "mean_brier_12_24m", "ibs_30_730d"]
    summary = metrics.groupby("model")[metric_columns].agg(["mean", "std"])
    summary.columns = ["_".join(col) for col in summary.columns]
    summary = summary.reindex(MODEL_NAMES).reset_index()
    metrics.to_csv(output / "fold_metrics.csv", index=False)
    summary.to_csv(output / "model_comparison.csv", index=False)
    preds.to_csv(output / "out_of_fold_predictions.csv", index=False)
    splits.to_csv(output / "patient_folds.csv", index=False)
    write_json(output / "inner_tuning.json", tuning)
    np.savez_compressed(output / "out_of_fold_curves.npz", patient_id=cohort.patient_id.to_numpy(str),
                        times=CURVE_TIMES, **curves)
    return summary, preds, curves


def plot_results(cohort, summary, preds, curves, output):
    output = Path(output)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
                         "axes.spines.right": False, "figure.dpi": 145})
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, metric, title in zip(axes, ["uno_c_24m", "mean_brier_12_24m"],
                               ["Risk ranking at 24 months · higher is better", "Mean Brier at 12/24 months · lower is better"]):
        v = summary.set_index("model").loc[MODEL_NAMES]
        ax.barh(np.arange(4), v[metric + "_mean"], xerr=v[metric + "_std"],
                color=[COLORS[n] for n in MODEL_NAMES], capsize=3, alpha=.92)
        ax.set_yticks(np.arange(4), ["Cohort reference (KM)", "Cox · age + sex", "Cox · clinical", "Survival forest · clinical"])
        ax.invert_yaxis(); ax.set_title(title, fontsize=10, loc="left", pad=15)
        ax.set_xlim(0, 1 if metric.startswith("uno") else max(.26, (v[metric + "_mean"] + v[metric + "_std"]).max()*1.15))
        ax.grid(axis="x", alpha=.15); ax.set_axisbelow(True)
    fig.suptitle("TCGA-LUAD · internal nested cross-validation", x=.04, ha="left", fontsize=14, fontweight="bold")
    fig.text(.04, .02, "Five outer folds; error bars are fold SD, not confidence intervals. Model selection occurs inside each training fold.", fontsize=8, color="#535d67")
    fig.tight_layout(rect=[0,.06,1,.92]); fig.savefig(output / "model_comparison.png", bbox_inches="tight"); plt.close(fig)

    calibration = []
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.8))
    for ax, horizon, column in zip(axes, HORIZONS, ["survival_12m", "survival_24m"]):
        ax.plot([0,1], [0,1], "--", color="#adb6bf", lw=1)
        for name in ["Cox_clinical", "RSF_clinical"]:
            part = preds.loc[preds.model.eq(name)].copy()
            part["bin"] = pd.qcut(part[column], q=5, duplicates="drop")
            points = []
            for group, sub in part.groupby("bin", observed=True):
                yy = survival_target(sub)
                tt, ss, ci = kaplan_meier_estimator(yy["event"], yy["time"], conf_type="log-log")
                ix = np.searchsorted(tt, horizon, side="right") - 1
                if ix < 0:
                    observed, lo, hi = 1., 1., 1.
                else:
                    observed, lo, hi = float(ss[ix]), float(ci[0, ix]), float(ci[1, ix])
                if yy["time"].max() < horizon:
                    continue
                row = {"model": name, "day": int(horizon), "bin": str(group), "n": len(sub),
                       "mean_predicted_survival": float(sub[column].mean()), "km_observed_survival": observed,
                       "km_95_low": lo, "km_95_high": hi,
                       "at_risk_at_horizon": int((yy["time"] >= horizon).sum())}
                calibration.append(row); points.append(row)
            xp = np.array([r["mean_predicted_survival"] for r in points]); yp=np.array([r["km_observed_survival"] for r in points])
            ax.errorbar(xp, yp, yerr=[yp-np.array([r["km_95_low"] for r in points]),
                         np.array([r["km_95_high"] for r in points])-yp], fmt="o-", capsize=3,
                         color=COLORS[name], label=name.replace("_clinical", ""))
        ax.set(xlim=(0,1), ylim=(0,1), xlabel="Mean out-of-fold predicted survival", ylabel="Kaplan–Meier survival within group",
               title=f"{int(horizon/365*12)} months · five risk groups")
        ax.grid(alpha=.15); ax.legend(frameon=False)
    fig.suptitle("Exploratory calibration · predictions from unseen outer-fold patients", fontsize=12)
    fig.text(.03, .01, "Bars: group Kaplan–Meier 95% intervals. These are not individual prediction intervals or proof of calibration.", fontsize=8)
    fig.tight_layout(rect=[0,.05,1,.94]); fig.savefig(output / "calibration.png", bbox_inches="tight"); plt.close(fig)
    pd.DataFrame(calibration).to_csv(output / "calibration_groups.csv", index=False)

    # Choose examples deterministically using stage and ID, never using outcome.
    examples = cohort.loc[cohort.stage.isin(["I", "II", "III"])].groupby("stage", sort=True).head(1)
    fig, ax = plt.subplots(figsize=(9,4.7))
    for k, (idx, row) in enumerate(examples.iterrows()):
        ax.step(CURVE_TIMES / (365/12), curves["Cox_clinical"][idx], where="post", lw=2,
                label=f"{row.patient_id} · stage {row.stage}")
    ax.set(xlim=(0,24), ylim=(0,1), xlabel="Months since recorded diagnosis", ylabel="Estimated overall survival",
           title="Example Cox curves · each patient excluded from their model's training")
    ax.grid(alpha=.15); ax.legend(frameon=False, loc="lower left")
    fig.text(.08,.01,"Retrospective research estimates; initial stage availability is not timestamped. Examples are selected by ID within stage.",fontsize=8)
    fig.tight_layout(rect=[0,.04,1,1]);fig.savefig(output / "example_survival_curves.png",bbox_inches="tight");plt.close(fig)


def validate_new_patients(records):
    frame = pd.DataFrame(records)
    missing = set(FEATURES) - set(frame)
    if missing:
        raise ValueError(f"Provide these keys (null is permitted): {sorted(missing)}")
    if frame.empty:
        raise ValueError("At least one patient is required.")
    for col in ["age", "pack_years"]:
        frame[col] = pd.to_numeric(frame[col], errors="raise").astype(float)
        if not np.isfinite(frame[col].dropna()).all():
            raise ValueError(f"Non-finite {col}")
    if not frame.age.dropna().between(18,100).all():
        raise ValueError("This adult research cohort does not support the supplied age.")
    if not frame.pack_years.dropna().between(0,300).all():
        raise ValueError("Pack-years must be within 0–300 or null; review extreme inputs.")
    for col in CATEGORIES:
        frame[col] = frame[col].astype(object).where(frame[col].notna(), np.nan)
        bad = frame[col].notna() & ~frame[col].isin(CATEGORIES[col][:-1])
        if bad.any():
            raise ValueError(f"Invalid {col}: use {CATEGORIES[col][:-1]} or null.")
    return frame


def predict_new_patients(model_path, records):
    """Use only trusted joblib files. Returns diagnosis-anchored research estimates."""
    bundle = joblib.load(model_path)
    frame = validate_new_patients(records)
    p = survival_probabilities(bundle["pipeline"], frame[FEATURES], HORIZONS)
    answer = pd.DataFrame({"patient_id": frame.get("patient_id", pd.Series([f"new_{i+1}" for i in range(len(frame))])),
                          "survival_12m": p[:,0], "survival_24m": p[:,1]})
    answer["model"] = bundle["model_name"]
    answer["missing_inputs"] = frame[FEATURES].apply(lambda row: ",".join(row.index[row.isna()]), axis=1)
    answer["context"] = "Retrospective initial-clinical-annotation estimate; not a validated at-diagnosis clinical prediction"
    return answer


def run_experiment(archive, project_dir, seed=SEED, n_trees=200):
    start = time.time()
    project_dir = Path(project_dir); output = project_dir / "results"; models = project_dir / "models"
    output.mkdir(parents=True, exist_ok=True); models.mkdir(parents=True, exist_ok=True)
    tables = load_tables(archive)
    cohort, screening, audit = build_cohort(tables)
    cohort.to_csv(output / "patient_cohort.csv", index=False)
    screening.to_csv(output / "patient_screening.csv", index=False)
    write_json(output / "data_audit.json", audit)
    print(f"Cohort: {len(cohort)} patients, {cohort.event.sum()} deaths, {(~cohort.event).sum()} censored", flush=True)
    protocol = {"seed": seed, "outer_folds": 5, "inner_folds": 3, "horizons_days": HORIZONS.tolist(),
        "n_trees": n_trees, "cox_grid": COX_GRID, "rsf_grid": RSF_GRID, "predictors": FEATURES,
        "selection_metric": "mean IPCW Brier score at days 365 and 730 (lower is better)",
        "default_demo_model": "Cox_clinical (chosen for interpretability before evaluating results)",
        "source_archive_sha256": sha256(archive), "source_archive_name": Path(archive).name,
        "limitations": ["Internal validation on an already explored historical cohort, not a fresh independent test",
            "Initial stage/exposure availability timestamps absent; diagnosis anchor is retrospective",
            "All-cause mortality, not lung-cancer-specific mortality or tumour geometry",
            "IPCW assumes an adequate censoring model; marginal censoring distribution estimated on training patients",
            "Five fold SD is not a confidence interval; exploratory calibration is not external validation",
            "Mixed historical AJCC editions; broad stage groups used without claiming current-edition equivalence",
            "No causal treatment effects, progression model, or individual prediction intervals in this version"]}
    write_json(output / "protocol.json", protocol)
    summary, preds, curves = nested_benchmark(cohort, output, seed, n_trees)
    plot_results(cohort, summary, preds, curves, output)
    versions = {p: importlib.metadata.version(p) for p in ["numpy", "pandas", "scipy", "scikit-learn", "scikit-survival", "joblib", "matplotlib"]}
    final_params = {}
    x, y = cohort[FEATURES], survival_target(cohort)
    for name in ["Cox_clinical", "RSF_clinical"]:
        params, tuning = tune_model(name, x, y, seed + 900, n_trees)
        pipe = make_pipeline(name, params, seed + 999, n_trees).fit(x,y)
        final_params[name] = {"params": params, "cv_tuning": tuning}
        joblib.dump({"pipeline": pipe, "model_name": name, "features": FEATURES,
                     "horizons_days": HORIZONS.tolist(), "training_patient_ids": cohort.patient_id.tolist(),
                     "versions": versions, "protocol": protocol}, models / f"{name}.joblib", compress=3)
    write_json(output / "final_refit_parameters.json", final_params)
    coefficients = pd.DataFrame({"feature": joblib.load(models/"Cox_clinical.joblib")["pipeline"].named_steps["preprocess"].get_feature_names_out(),
        "coefficient": joblib.load(models/"Cox_clinical.joblib")["pipeline"].named_steps["model"].coef_})
    coefficients["hazard_ratio"] = np.exp(coefficients.coefficient)
    coefficients.to_csv(output / "cox_coefficients.csv", index=False)
    manifest = {"python": platform.python_version(), "versions": versions,
                "elapsed_seconds": round(time.time()-start, 2), "source_sha256": sha256(archive),
                "module_sha256": sha256(__file__), "cohort_patients": len(cohort)}
    write_json(output / "run_manifest.json", manifest)
    print("Finished. Metrics describe outer-fold predictions; final saved models are refitted for new research inputs.", flush=True)
    print(summary.to_string(index=False), flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    train = subs.add_parser("train")
    train.add_argument("--archive", type=Path, default=Path("data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz"))
    train.add_argument("--project-dir", type=Path, default=Path("."))
    train.add_argument("--seed", type=int, default=SEED)
    train.add_argument("--trees", type=int, default=200)
    pred = subs.add_parser("predict")
    pred.add_argument("--model", type=Path, default=Path("models/Cox_clinical.joblib"))
    pred.add_argument("--input", type=Path, required=True)
    pred.add_argument("--output", type=Path, default=Path("new_predictions.csv"))
    args = parser.parse_args()
    if args.command == "train":
        run_experiment(args.archive, args.project_dir, args.seed, args.trees)
    else:
        records = json.loads(args.input.read_text(encoding="utf-8"))
        if isinstance(records, dict): records = [records]
        result = predict_new_patients(args.model, records)
        result.to_csv(args.output, index=False)
        print(result.to_string(index=False))


if __name__ == "__main__":
    main()
