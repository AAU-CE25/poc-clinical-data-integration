"""Follow-up experiment: calibration and three bounded feature comparisons.

The original experiment is preserved. All comparisons reuse its patient folds.
This is exploratory internal validation on an already examined cohort.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from scipy.special import expit, logit
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sksurv.linear_model import CoxPHSurvivalAnalysis
from sksurv.nonparametric import CensoringDistributionEstimator, kaplan_meier_estimator

import vht_survival as v

VARIANTS = {
    "Cox_clinical": v.FEATURES,
    "Cox_substage": ["age", "sex", "stage_detail", "smoking_status", "pack_years"],
    "Cox_TNM": ["age", "sex", "path_t", "path_n", "path_m", "smoking_status", "pack_years"],
    "Cox_history": v.FEATURES + ["prior_malignancy"],
}
EXTRA_CATEGORIES = {
    "stage_detail": ["IA", "IB", "I", "IIA", "IIB", "II", "IIIA", "IIIB", "IV", "Missing"],
    "path_t": ["T1", "T2", "T3", "T4", "Missing"],
    "path_n": ["N0", "N1", "N2", "N3", "Missing"],
    "path_m": ["M0", "M1", "Missing"],
    "prior_malignancy": ["no", "yes", "Missing"],
}
CATEGORIES = {**v.CATEGORIES, **EXTRA_CATEGORIES}
CALIBRATED = "Cox_clinical_recalibrated"
ORDER = v.MODEL_NAMES + ["Cox_substage", "Cox_TNM", "Cox_history", CALIBRATED]
LABELS = {"KM": "Cohort reference", "Cox_age_sex": "Cox: age + sex",
          "Cox_clinical": "Original clinical Cox", "RSF_clinical": "Original survival forest",
          "Cox_substage": "Cox: detailed stage", "Cox_TNM": "Cox: T / N / M",
          "Cox_history": "Cox: + prior malignancy", CALIBRATED: "Cox: recalibrated"}
SOURCE_COLUMNS = {
    "cases.submitter_id": "patient_id",
    "diagnoses.ajcc_pathologic_t": "path_t_raw",
    "diagnoses.ajcc_pathologic_n": "path_n_raw",
    "diagnoses.ajcc_pathologic_m": "path_m_raw",
    "diagnoses.prior_malignancy": "prior_malignancy",
}


def build_extended_cohort(tables):
    cohort, _, _ = v.build_cohort(tables)
    raw = tables["clinical.tsv"]
    primary = raw.loc[raw["diagnoses.diagnosis_is_primary_disease"].eq("true").fillna(False)]
    extra = v.unique_patient_table(primary, SOURCE_COLUMNS)
    cohort = cohort.merge(extra, on="patient_id", how="left", validate="one_to_one")
    cohort["stage_detail"] = cohort.stage_raw.str.replace("Stage ", "", regex=False)
    for col, pattern in [("path_t", r"^(T[1-4])(?:[ab])?$"),
                         ("path_n", r"^(N[0-3])$"), ("path_m", r"^(M[01])(?:[ab])?$")]:
        source = cohort[col + "_raw"]
        cohort[col] = source.str.extract(pattern, expand=False)
        unknown = source.notna() & ~source.str.endswith("X").fillna(False) & cohort[col].isna()
        if unknown.any():
            raise ValueError(f"Unmapped {col}: {source[unknown].unique().tolist()}")
    for col, levels in EXTRA_CATEGORIES.items():
        cohort[col] = cohort[col].astype(object).where(cohort[col].notna(), np.nan)
        if (cohort[col].notna() & ~cohort[col].isin(levels[:-1])).any():
            raise ValueError(f"Unmapped values in {col}")
    return cohort


def feature_audit(tables, cohort):
    primary = tables["clinical.tsv"].loc[
        tables["clinical.tsv"]["diagnoses.diagnosis_is_primary_disease"].eq("true").fillna(False)]
    primary = primary.drop_duplicates("cases.submitter_id").set_index("cases.submitter_id")
    primary = primary.loc[cohort.patient_id]
    rows = []
    for col, reason in {
        "stage_detail": "Tested instead of broad stage; mixed historical AJCC editions, availability undated",
        "path_t": "Tested as broad T category; TX remains missing; availability undated",
        "path_n": "Tested as broad N category; NX remains missing; availability undated",
        "path_m": "Tested as broad M category; MX remains missing, never recoded M0",
        "prior_malignancy": "Tested as a history indicator; not the future recurrence of this cancer",
    }.items():
        s = cohort[col]
        rows.append({"field": col, "usable_patients": int(s.notna().sum()),
                     "missing_patients": int(s.isna().sum()), "levels": int(s.nunique()),
                     "decision": "tested", "reason": reason})
    exclusions = {
        "diagnoses.primary_diagnosis": "Deferred: historical heterogeneous labels; several very small subtypes",
        "diagnoses.laterality": "Deferred: low-priority anatomical candidate; bounded experiment avoids broad feature fishing",
        "diagnoses.tissue_or_organ_of_origin": "Deferred: uneven anatomical groups; can be prespecified in future validation",
        "diagnoses.residual_disease": "Excluded: postoperative information without a verified prediction landmark",
        "diagnoses.year_of_diagnosis": "Audit only: calendar/care/censoring drift, not a biological predictor",
        "diagnoses.ajcc_staging_system_edition": "Audit only: mixed editions not harmonized to a modern TNM edition",
        "demographic.race": "Not used: sparse groups and no prespecified justification for this benchmark",
        "demographic.country_of_residence_at_enrollment": "Audit only: collection-site proxy; transportability requires a separate design",
    }
    for col, reason in exclusions.items():
        s = primary[col]
        rows.append({"field": col, "usable_patients": int(s.notna().sum()),
                     "missing_patients": int(s.isna().sum()), "levels": int(s.nunique()),
                     "decision": "not used", "reason": reason})
    return pd.DataFrame(rows)


def make_pipeline(name, params=None):
    if name == "Cox_clinical":
        return v.make_pipeline(name, params)
    features = VARIANTS[name]
    numeric = [c for c in features if c in ("age", "pack_years")]
    categorical = [c for c in features if c not in numeric]
    prep = ColumnTransformer([
        ("numeric", Pipeline([
            ("impute", SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)),
            ("scale", StandardScaler())]), numeric),
        ("categorical", Pipeline([
            ("impute", SimpleImputer(strategy="constant", fill_value="Missing")),
            ("encode", OneHotEncoder(categories=[CATEGORIES[c] for c in categorical],
                                      drop="first", handle_unknown="error", sparse_output=False))]), categorical),
    ], remainder="drop")
    return Pipeline([("preprocess", prep), ("model", CoxPHSurvivalAnalysis(
        alpha=(params or {}).get("alpha", 1.), ties="breslow", n_iter=200))])


def tune_model(name, x, y, seed):
    splits = list(StratifiedKFold(3, shuffle=True, random_state=seed).split(x, y["event"]))
    rows = []
    for params in v.COX_GRID:
        values = []
        for it, iv in splits:
            pipe = make_pipeline(name, params).fit(x.iloc[it], y[it])
            ph = v.survival_probabilities(pipe, x.iloc[iv], v.HORIZONS)
            values.append(v.brier_selection_score(y[it], y[iv], ph))
        rows.append({"params": params, "inner_mean_brier": float(np.mean(values)),
                     "inner_fold_scores": values})
    return min(rows, key=lambda r: r["inner_mean_brier"])["params"], rows


def ipcw_targets(y_train, y_valid, horizons=v.HORIZONS):
    """Horizon labels and fold-local weights consistent with sksurv Brier.

    Early censoring has zero weight, not an invented survival/death label.
    The placeholder zero label for zero-weight records is never interpreted.
    """
    censor = CensoringDistributionEstimator().fit(y_train)
    truth = np.zeros((len(y_valid), len(horizons)))
    weights = np.zeros_like(truth)
    for k, horizon in enumerate(horizons):
        events = y_valid["event"] & (y_valid["time"] <= horizon)
        controls = y_valid["time"] > horizon
        g_event = censor.predict_proba(y_valid["time"][events])
        g_horizon = float(censor.predict_proba(np.array([horizon]))[0])
        if g_horizon <= 0 or (g_event <= 0).any():
            raise ValueError("IPCW horizon lacks censoring support")
        truth[controls, k] = 1.
        weights[events, k] = 1. / g_event
        weights[controls, k] = 1. / g_horizon
    return truth, weights


def recalibrate(probability, factor):
    """A positive cumulative-hazard multiplier preserves ordering and time monotonicity."""
    if not np.isfinite(factor) or factor <= 0:
        raise ValueError("Hazard multiplier must be positive and finite")
    p = np.asarray(probability, dtype=float)
    if not np.isfinite(p).all() or ((p < 0) | (p > 1)).any():
        raise ValueError("Invalid input probabilities")
    return np.power(p, factor)


def fit_hazard_multiplier(probability, truth, weights):
    # One parameter shared across horizons; stable and time-coherent by construction.
    def objective(log_factor):
        q = np.clip(recalibrate(probability, np.exp(log_factor)), 1e-9, 1 - 1e-9)
        return float(-np.sum(weights * (truth*np.log(q) + (1-truth)*np.log1p(-q))) / weights.sum())
    opt = minimize_scalar(objective, bounds=(-np.log(4), np.log(4)), method="bounded",
                          options={"xatol": 1e-8})
    if not opt.success:
        raise RuntimeError("Recalibration optimizer failed")
    return {"factor": float(np.exp(opt.x)), "weighted_logloss_before": objective(0.),
            "weighted_logloss_after": float(opt.fun),
            "at_bound": bool(abs(opt.x) > np.log(4) - 1e-4)}


def crossfit_calibrator(x, y, patient_ids, seed):
    """All base fitting AND alpha selection exclude each calibration patient.

    Called only on an outer training set. Its outer validation set never enters
    model tuning, cross-fitting, censoring estimation, or calibration fitting.
    """
    ph = np.full((len(x), 2), np.nan)
    truth, weights = np.zeros_like(ph), np.zeros_like(ph)
    provenance = []
    for fold, (it, iv) in enumerate(StratifiedKFold(3, shuffle=True, random_state=seed).split(x, y["event"]), 1):
        params, _ = tune_model("Cox_clinical", x.iloc[it], y[it], seed + 100*fold)
        pipe = make_pipeline("Cox_clinical", params).fit(x.iloc[it], y[it])
        ph[iv] = v.survival_probabilities(pipe, x.iloc[iv], v.HORIZONS)
        truth[iv], weights[iv] = ipcw_targets(y[it], y[iv])
        provenance.append({"fold": fold, "params": params,
            "training_ids": np.asarray(patient_ids)[it].tolist(),
            "calibration_ids": np.asarray(patient_ids)[iv].tolist()})
    if not np.isfinite(ph).all():
        raise AssertionError("Incomplete calibration cross-fit")
    return fit_hazard_multiplier(ph, truth, weights), provenance


def calibration_diagnostics(predictions):
    """Descriptive IPCW logistic diagnostics, not fitted deployment corrections.

    Intercept in the large fixes slope=1; joint intercept/slope are also saved.
    Ideal values are 0 and 1. Pooled cross-validation predictions are exploratory.
    """
    rows = []
    for name, part in predictions.groupby("model", sort=False):
        y = v.survival_target(part)
        tt, ss, ci = kaplan_meier_estimator(y["event"], y["time"], conf_type="log-log")
        for k, (horizon, col) in enumerate(zip(v.HORIZONS, ["survival_12m", "survival_24m"])):
            p = part[col].to_numpy()
            w = part[f"ipcw_{int(horizon)}"].to_numpy()
            z = part[f"known_survival_{int(horizon)}"].to_numpy()
            lp = logit(np.clip(p, 1e-6, 1-1e-6))
            def loss(par):
                eta = par[0] + par[1]*lp
                q = expit(eta)
                value = np.sum(w*(np.logaddexp(0, eta)-z*eta))/w.sum()
                grad = np.array([np.sum(w*(q-z)), np.sum(w*(q-z)*lp)])/w.sum()
                return value, grad
            opt = minimize(loss, [0., 1.], jac=True, method="BFGS", options={"gtol": 1e-8})
            if not opt.success and np.linalg.norm(opt.jac) > 1e-6:
                raise RuntimeError(f"Calibration diagnostic optimization failed: {name}")
            offset = minimize_scalar(lambda a: loss([a, 1.])[0], bounds=(-5, 5), method="bounded")
            ix = np.searchsorted(tt, horizon, side="right") - 1
            observed = float(ss[ix])
            rows.append({"model": name, "day": int(horizon), "n": len(part),
                "mean_predicted_survival": float(p.mean()), "km_observed_survival": observed,
                "km_95_low": float(ci[0, ix]), "km_95_high": float(ci[1, ix]),
                "predicted_minus_km": float(p.mean()-observed),
                "ipcw_observed_survival": float(np.sum(w*z)/w.sum()),
                "ipcw_intercept_slope_fixed_1": float(offset.x),
                "ipcw_joint_intercept": float(opt.x[0]), "ipcw_calibration_slope": float(opt.x[1]),
                "n_informative_at_horizon": int((w>0).sum()),
                "effective_weighted_sample_size": float(w.sum()**2/np.sum(w**2)),
                "max_ipcw": float(w.max())})
    return pd.DataFrame(rows)


def paired_brier_uncertainty(predictions, repetitions=2000, seed=v.SEED + 42):
    """Patient bootstrap within fixed folds; same draws for every comparison.

    Intervals CONDITION on fitted models, censoring weights, and split assignments.
    They omit training/model-selection uncertainty and are not confirmatory CIs.
    """
    baseline = predictions.loc[predictions.model.eq("Cox_clinical")].sort_values("patient_id")
    ids = baseline.patient_id.tolist()
    fold = baseline.fold.to_numpy()
    pcols = ["survival_12m", "survival_24m"]
    w = baseline[["ipcw_365", "ipcw_730"]].to_numpy()
    z = baseline[["known_survival_365", "known_survival_730"]].to_numpy()
    loss0 = w*(baseline[pcols].to_numpy()-z)**2
    names = [n for n in ORDER if n != "Cox_clinical"]
    losses = []
    for name in names:
        sub = predictions.loc[predictions.model.eq(name)].set_index("patient_id").loc[ids]
        diff = w*(sub[pcols].to_numpy()-z)**2-loss0
        losses.append(np.column_stack([diff, diff.mean(axis=1)]))
    losses = np.stack(losses)  # model x patient x metric
    groups = [np.flatnonzero(fold == f) for f in sorted(np.unique(fold))]
    fold_diffs = np.stack([losses[:, ix].mean(axis=1) for ix in groups])
    estimate = fold_diffs.mean(axis=0)
    rng = np.random.default_rng(seed)
    draws = np.zeros((repetitions, len(names), 3))
    for k in range(repetitions):
        draws[k] = np.mean([losses[:, rng.choice(ix, size=len(ix), replace=True)].mean(axis=1)
                            for ix in groups], axis=0)
    rows = []
    for j, name in enumerate(names):
        for k, metric in enumerate(["brier_12m", "brier_24m", "mean_brier_12_24m"]):
            lo, hi = np.quantile(draws[:, j, k], [.025, .975])
            rows.append({"model": name, "reference": "Cox_clinical", "metric": metric,
                "difference_candidate_minus_reference": float(estimate[j,k]),
                "conditional_bootstrap_95_low": float(lo), "conditional_bootstrap_95_high": float(hi),
                "folds_with_lower_error": int((fold_diffs[:,j,k] < 0).sum()),
                "bootstrap_repetitions": repetitions})
    return pd.DataFrame(rows)


def grouped_calibration(predictions, models):
    rows = []
    for name in models:
        for horizon, col in zip(v.HORIZONS, ["survival_12m", "survival_24m"]):
            part = predictions.loc[predictions.model.eq(name)].copy()
            part["bin"] = pd.qcut(part[col], q=5, duplicates="drop")
            for group, sub in part.groupby("bin", observed=True):
                y = v.survival_target(sub)
                t, s, ci = kaplan_meier_estimator(y["event"], y["time"], conf_type="log-log")
                if y["time"].max() < horizon:
                    continue
                ix = np.searchsorted(t, horizon, side="right") - 1
                rows.append({"model": name, "day": int(horizon), "group": str(group), "n": len(sub),
                    "mean_predicted_survival": float(sub[col].mean()),
                    "km_observed_survival": float(s[ix]) if ix >= 0 else 1.,
                    "km_95_low": float(ci[0,ix]) if ix >= 0 else 1.,
                    "km_95_high": float(ci[1,ix]) if ix >= 0 else 1.,
                    "observed_beyond_horizon": int((y["time"] > horizon).sum())})
    return pd.DataFrame(rows)


def plot_followup(summary, groups, paired, output):
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False})
    shown = ["Cox_clinical", "Cox_substage", "Cox_TNM", "Cox_history", CALIBRATED]
    colors = ["#167c80", "#8973ac", "#d08034", "#426c9c", "#729b55"]
    fig, axes = plt.subplots(1,2,figsize=(12,5))
    for ax, metric, title in zip(axes, ["uno_c_24m", "brier_24m"],
                               ["Risk ranking: higher is better", "Probability error: lower is better"]):
        s = summary.set_index("model").loc[shown]
        ax.barh(range(len(shown)), s[metric+"_mean"], xerr=s[metric+"_std"], color=colors, capsize=3)
        ax.set_yticks(range(len(shown)), [LABELS[n] for n in shown]); ax.invert_yaxis()
        ax.set_xlim(0, 1 if metric.startswith("uno") else .25)
        ax.set_title(title, loc="left", fontsize=11); ax.grid(axis="x", alpha=.15); ax.set_axisbelow(True)
    fig.suptitle("Follow-up experiment: same 509 patients and outer folds", x=.03, ha="left", fontweight="bold")
    fig.text(.03,.02,"Five-fold mean ± fold SD; SD is not a confidence interval. Exploratory comparisons on a previously examined cohort.",fontsize=8)
    fig.tight_layout(rect=[0,.06,1,.93]); fig.savefig(output/"comparison.png",dpi=150,bbox_inches="tight"); plt.close(fig)

    fig, axes = plt.subplots(2,3,figsize=(12,8),sharex=True,sharey=True)
    for col, name in enumerate(["Cox_clinical", "Cox_TNM", CALIBRATED]):
        for row, day in enumerate([365,730]):
            ax=axes[row,col]; sub=groups.loc[groups.model.eq(name)&groups.day.eq(day)]
            xp=sub.mean_predicted_survival.to_numpy(); yp=sub.km_observed_survival.to_numpy()
            ax.plot([.25,1],[.25,1],"--",color="#9aabb7",lw=1)
            ax.errorbar(xp,yp,yerr=[yp-sub.km_95_low.to_numpy(),sub.km_95_high.to_numpy()-yp],
                        fmt="o-",capsize=3,color=colors[[0,2,4][col]])
            ax.set(xlim=(.25,1),ylim=(.25,1)); ax.grid(alpha=.15)
            if row == 0: ax.set_title(LABELS[name],fontsize=11)
            if col == 0: ax.set_ylabel(f"{12 if day == 365 else 24} months\nObserved group survival")
            if row == 1: ax.set_xlabel("Mean predicted survival")
    fig.suptitle("Calibration on held-out patients: five probability groups",fontweight="bold")
    fig.text(.03,.015,"Bars: group Kaplan–Meier 95% intervals, not individual uncertainty. Bins differ by model; a diagonal average does not prove calibration.",fontsize=8)
    fig.tight_layout(rect=[0,.05,1,.95]);fig.savefig(output/"calibration_detail.png",dpi=150,bbox_inches="tight");plt.close(fig)

    subset=paired.loc[paired.model.isin(shown[1:])&paired.metric.eq("brier_24m")].set_index("model").loc[shown[1:]]
    val=subset.difference_candidate_minus_reference.to_numpy()
    fig,ax=plt.subplots(figsize=(9,4.5))
    ax.axvline(0,color="#9aabb7",ls="--")
    ax.errorbar(val,range(len(val)),xerr=[val-subset.conditional_bootstrap_95_low.to_numpy(),
                  subset.conditional_bootstrap_95_high.to_numpy()-val],fmt="o",capsize=4,color="#167c80")
    ax.set_yticks(range(len(val)),[LABELS[n] for n in subset.index]);ax.invert_yaxis()
    ax.set_xlabel("Brier difference versus original Cox at 24 months (negative = improvement)")
    ax.set_title("Paired patient bootstrap: conditional uncertainty",loc="left",fontweight="bold")
    ax.grid(axis="x",alpha=.15)
    fig.text(.03,.02,"2,000 resamples within fixed folds. Models and censoring weights stay fixed; training uncertainty is omitted.",fontsize=8)
    fig.tight_layout(rect=[0,.06,1,1]);fig.savefig(output/"paired_comparison.png",dpi=150,bbox_inches="tight");plt.close(fig)


def validate_inputs(records, name):
    if name == CALIBRATED:
        name = "Cox_clinical"
    frame = pd.DataFrame(records)
    features = VARIANTS[name]
    if frame.empty or not set(features).issubset(frame):
        raise ValueError(f"Provide at least one patient and all keys (null permitted): {features}")
    # Reuse adult/exposure/sex validation; broad stage is unused for replacement models.
    basic = frame.to_dict("records")
    for row in basic:
        row.setdefault("stage", None)
    checked = v.validate_new_patients(basic)
    frame[["age", "pack_years", "sex", "smoking_status"]] = checked[["age", "pack_years", "sex", "smoking_status"]]
    for col in [f for f in features if f in CATEGORIES]:
        frame[col] = frame[col].astype(object).where(frame[col].notna(), np.nan)
        if (frame[col].notna() & ~frame[col].isin(CATEGORIES[col][:-1])).any():
            raise ValueError(f"Invalid {col}; use {CATEGORIES[col][:-1]} or null")
    return frame


def predict(model_path, records):
    bundle=joblib.load(model_path)
    frame=validate_inputs(records,bundle["model_name"])
    p=v.survival_probabilities(bundle["pipeline"],frame[bundle["features"]],v.HORIZONS)
    p=recalibrate(p,bundle.get("hazard_multiplier",1.))
    return pd.DataFrame({"patient_id":frame.get("patient_id",pd.Series([f"new_{i+1}" for i in range(len(frame))])),
        "model":bundle["model_name"],"survival_12m":p[:,0],"survival_24m":p[:,1],
        "missing_inputs":frame[bundle["features"]].apply(lambda r:",".join(r.index[r.isna()]),axis=1),
        "context":"Exploratory retrospective research estimate; not clinically validated"})


def run(project_dir):
    root=Path(project_dir).resolve(); output=root/"results_followup"; output.mkdir(exist_ok=True)
    models=root/"models_followup";models.mkdir(exist_ok=True)
    archive=root/"data/raw/clinical.project-tcga-luad.2026-10-02.tar.gz"
    original_manifest=json.loads((root/"results/run_manifest.json").read_text())
    if v.sha256(archive)!=original_manifest["source_sha256"] or v.sha256(v.__file__)!=original_manifest["module_sha256"]:
        raise ValueError("Original source/implementation changed; re-establish the baseline before this comparison")
    start=time.time(); tables=v.load_tables(archive); cohort=build_extended_cohort(tables)
    cohort.to_csv(output/"patient_cohort.csv",index=False)
    feature_audit(tables,cohort).to_csv(output/"feature_audit.csv",index=False)
    splits=pd.read_csv(root/"results/patient_folds.csv").set_index("patient_id")
    if set(splits.index)!=set(cohort.patient_id) or not splits.index.is_unique:
        raise ValueError("Original patient split is incompatible")
    fold_ids=splits.loc[cohort.patient_id,"outer_validation_fold"].to_numpy()
    original=pd.read_csv(root/"results/out_of_fold_predictions.csv")
    y=v.survival_target(cohort)
    protocol={"design":"Prespecified follow-up after inspecting the first benchmark; exploratory, not an untouched test",
        "source_sha256":v.sha256(archive),"base_module_sha256":v.sha256(v.__file__),
        "outer_folds":"Reuse the original five patient-level folds exactly",
        "candidate_features":VARIANTS,"alpha_grid":v.COX_GRID,"selection":"inner 3-fold mean IPCW Brier at 365/730 days",
        "calibration":"Original Cox only: S_cal(t)=S(t)^c, one positive c in [0.25,4], minimizing IPCW binary log loss at both horizons",
        "calibration_crossfit":"3 folds within outer training; each base alpha is itself tuned inside its crossfit training partition",
        "bootstrap":"2000 paired patient resamples within fixed outer folds; fitted models and IPCW weights fixed; conditional intervals only",
        "default_model":"Keep original Cox pending independent evidence; no automatic replacement based on explored validation",
        "limitations":["Historical pathological features are not timestamped; retrospective annotation benchmark only",
            "Mixed AJCC editions; not re-staged into a modern system", "Marginal censoring weights assume adequate independent censoring",
            "Small late-stage groups and sparse deaths at the prediction horizons", "Multiple exploratory comparisons; no confirmatory significance claim",
            "Recalibration is not personalized uncertainty or external validation"]}
    # Freeze the design before fitting candidate models.
    v.write_json(output/"protocol.json",protocol)
    metrics=pd.read_csv(root/"results/fold_metrics.csv").to_dict("records")
    predictions=original.to_dict("records"); tuning=[]; cal_records=[]
    for fold in sorted(np.unique(fold_ids)):
        it=np.flatnonzero(fold_ids!=fold); iv=np.flatnonzero(fold_ids==fold)
        print(f"Follow-up outer fold {fold}/5",flush=True)
        yt,yv=y[it],y[iv]
        for name in VARIANTS:
            features=VARIANTS[name]; x=cohort[features]
            params,rows=tune_model(name,x.iloc[it],yt,v.SEED+int(fold)*100)
            tuning.append({"model":name,"outer_fold":int(fold),"selected_params":params,"search":rows})
            pipe=make_pipeline(name,params).fit(x.iloc[it],yt)
            ph=v.survival_probabilities(pipe,x.iloc[iv],v.HORIZONS)
            pg=v.survival_probabilities(pipe,x.iloc[iv],v.EVAL_TIMES)
            if name=="Cox_clinical":
                reference=original.loc[original.model.eq(name)].set_index("patient_id").loc[cohort.iloc[iv].patient_id]
                np.testing.assert_allclose(ph,reference[["survival_12m","survival_24m"]].to_numpy(),rtol=1e-10,atol=1e-10)
                cal,provenance=crossfit_calibrator(x.iloc[it],yt,cohort.iloc[it].patient_id.to_numpy(),v.SEED+int(fold)*1000)
                cal_records.append({"outer_fold":int(fold),"outer_validation_ids":cohort.iloc[iv].patient_id.tolist(),
                    **cal,"crossfit":provenance})
                name_to_save=CALIBRATED
                ph=recalibrate(ph,cal["factor"]);pg=recalibrate(pg,cal["factor"])
            else:
                name_to_save=name
            scores=v.evaluate(yt,yv,ph,pg)
            metrics.append(dict(model=name_to_save,fold=int(fold),n_validation=len(iv),validation_deaths=int(yv["event"].sum()),**scores))
            for j,idx in enumerate(iv):
                predictions.append({"patient_id":cohort.iloc[idx].patient_id,"fold":int(fold),"model":name_to_save,
                    "duration_days":float(yv["time"][j]),"event":bool(yv["event"][j]),
                    "survival_12m":float(ph[j,0]),"survival_24m":float(ph[j,1])})
            print(f"  {name_to_save}: C={scores['uno_c_24m']:.3f}; Brier24={scores['brier_24m']:.4f}",flush=True)
    metrics=pd.DataFrame(metrics);predictions=pd.DataFrame(predictions)
    weight_rows=[]
    for fold in sorted(np.unique(fold_ids)):
        it=np.flatnonzero(fold_ids!=fold);iv=np.flatnonzero(fold_ids==fold)
        z,w=ipcw_targets(y[it],y[iv])
        for j,idx in enumerate(iv):
            weight_rows.append({"patient_id":cohort.iloc[idx].patient_id,"ipcw_365":w[j,0],"ipcw_730":w[j,1],
                                "known_survival_365":z[j,0],"known_survival_730":z[j,1]})
    predictions=predictions.merge(pd.DataFrame(weight_rows),on="patient_id",validate="many_to_one")
    assert len(predictions)==len(cohort)*len(ORDER) and predictions.groupby(["model","patient_id"]).size().eq(1).all()
    columns=["uno_c_24m","auc_12m","auc_24m","brier_12m","brier_24m","mean_brier_12_24m","ibs_30_730d"]
    summary=metrics.groupby("model")[columns].agg(["mean","std"])
    summary.columns=["_".join(c) for c in summary.columns];summary=summary.reindex(ORDER).reset_index()
    metrics.to_csv(output/"fold_metrics.csv",index=False);summary.to_csv(output/"model_comparison.csv",index=False)
    predictions.to_csv(output/"out_of_fold_predictions.csv",index=False)
    v.write_json(output/"inner_tuning.json",tuning);v.write_json(output/"calibration_fits.json",cal_records)
    diagnostics=calibration_diagnostics(predictions);diagnostics.to_csv(output/"calibration_diagnostics.csv",index=False)
    groups=grouped_calibration(predictions,list(VARIANTS)+[CALIBRATED]);groups.to_csv(output/"calibration_groups.csv",index=False)
    paired=paired_brier_uncertainty(predictions);paired.to_csv(output/"paired_brier_comparisons.csv",index=False)
    plot_followup(summary,groups,paired,output)
    print("Refitting the bounded candidates for optional research inference",flush=True)
    final=[]
    for name,features in VARIANTS.items():
        if name=="Cox_clinical":
            original_bundle=joblib.load(root/"models/Cox_clinical.joblib")
            pipe=original_bundle["pipeline"]
            cal,prov=crossfit_calibrator(cohort[features],y,cohort.patient_id.to_numpy(),v.SEED+9000)
            target_name=CALIBRATED;factor=cal["factor"]
            final.append({"model":target_name,**cal,"crossfit":prov})
        else:
            params,rows=tune_model(name,cohort[features],y,v.SEED+900)
            pipe=make_pipeline(name,params).fit(cohort[features],y)
            target_name=name;factor=1.
            final.append({"model":target_name,"selected_params":params,"search":rows})
        joblib.dump({"pipeline":pipe,"model_name":target_name,"features":features,"hazard_multiplier":factor,
            "training_patient_ids":cohort.patient_id.tolist(),"protocol":protocol,
            "versions":original_manifest["versions"]},models/f"{target_name}.joblib",compress=3)
    v.write_json(output/"final_refit_parameters.json",final)
    v.write_json(output/"run_manifest.json",{"elapsed_seconds":round(time.time()-start,2),
        "source_sha256":v.sha256(archive),"module_sha256":v.sha256(__file__),
        "base_module_sha256":v.sha256(v.__file__),"original_predictions_sha256":v.sha256(root/"results/out_of_fold_predictions.csv"),
        "versions":original_manifest["versions"],"patients":len(cohort),"deaths":int(cohort.event.sum())})
    print(summary[["model","uno_c_24m_mean","brier_12m_mean","brier_24m_mean"]].to_string(index=False),flush=True)
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir",type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args();run(args.project_dir)
