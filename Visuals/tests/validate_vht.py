"""Read-only VHT functional smoke check; run from the Visuals directory."""
import argparse
import os
from pathlib import Path
import math
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_predictions(records):
    versions = set()
    for record in records:
        version = record["model"]["version"]
        require(version not in versions, f"Duplicate model version: {version}")
        versions.add(version)
        if record["status"] == "unavailable":
            require(record.get("survival_curve") is None, "Unavailable output has a curve")
            continue
        curve = record["survival_curve"]
        days, probs = curve["days"], curve["probabilities"]
        require(len(days) == len(probs) and len(days) > 1, "Invalid curve lengths")
        require(all(math.isfinite(x) for x in days + probs), "Nonfinite curve sample")
        require(all(a < b for a,b in zip(days,days[1:])), "Unsorted days")
        require(all(0 <= p <= 1 for p in probs), "Probability outside [0,1]")
        require(all(b <= a + 1e-12 for a,b in zip(probs,probs[1:])), "Increasing survival curve")
        for horizon in record["horizons"]:
            require(horizon["day"] in days, "Missing published horizon")
            require(abs(probs[days.index(horizon["day"])] - horizon["probability"]) < 1e-10,
                    "Horizon disagrees with curve")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    assets = Path(__file__).resolve().parent.parent
    parser.add_argument("--root", type=Path, default=Path(os.environ.get(
        "VHT_LAKEHOUSE_ROOT", assets.parent / "database/data/lakehouse_pilot")))
    parser.add_argument("--patients", nargs="+", default=["TCGA-50-5072", "TCGA-50-6590"])
    args = parser.parse_args()
    from vht_data_source import IsolatedLakehouseDataSource
    from vht_imaging import read_surface
    from vht_anatomy_viewer import available_roles
    source = IsolatedLakehouseDataSource(args.root, assets)
    results = []

    def report(label, status, detail=""):
        results.append((label, status))
        print(f"{status:4} | {label} | {detail}", flush=True)

    def run(label, action):
        try:
            detail = action()
            report(label, "PASS", detail or "")
            return True
        except Exception as exc:
            report(label, "FAIL", f"{type(exc).__name__}: {exc}")
            return False

    try:
        index = source.publications()
        require(not index.empty, "No publications")
        require(not index.bundle_id.duplicated().any(), "Duplicate publication identifiers")
        report("Publication index", "PASS", f"{index.participant_id.nunique()} patients, {len(index)} publications")
    except Exception as exc:
        report("Publication index", "FAIL", str(exc))
        return 1

    # Cover the selected patients plus representative availability/cohort cases.
    cases = {}
    def add(rows, label, all_rows=False):
        if rows.empty:
            report(label, "SKIP", "No matching publication")
            return
        chosen = rows if all_rows else rows.iloc[:1]
        for row in chosen.itertuples(index=False):
            cases.setdefault((row.participant_id,row.bundle_id), set()).add(label)

    for pid in args.patients:
        add(index[index.participant_id.eq(pid.upper())], pid.upper(), True)
    originals = index[index.source_label.fillna("").eq("")]
    simulated = index[~index.source_label.fillna("").eq("")]
    add(originals[originals.project_id.eq("TCGA-LUAD") & ~originals.has_declared_model],
        "LUAD without declared 3D assets")
    add(originals[originals.project_id.eq("TCGA-LUSC")], "LUSC original")
    add(simulated, "Simulated publication")

    for (pid,bid), tags in cases.items():
        name = f"{pid} / {bid[:12]}"
        print(f"\n{name}: {', '.join(sorted(tags))}", flush=True)
        try:
            patient = source.patient(pid,bid)
            row = index[index.bundle_id.eq(bid)].iloc[0]
            require(patient.patient_id == pid and patient.publication_id == bid, "Identity mismatch")
            require(patient.cohort_id == row.project_id, "Cohort mismatch")
            require(patient.simulated == bool(row.source_label), "Publication context mismatch")
            report(name + " identity", "PASS", patient.cohort_id)
        except Exception as exc:
            report(name + " identity", "FAIL", str(exc))
            continue

        def clinical():
            for key in ("cards","followup","clinical_record_count"):
                require(key in patient.summary, f"Missing summary: {key}")
            require(isinstance(patient.clinical_records,list), "Missing structured records")
            for record in patient.clinical_records:
                require(isinstance(record["cells"],list), "Invalid record cells")
            return f"{len(patient.clinical_records)} structured records"

        def timeline():
            events = patient.timeline["events"]
            undated = patient.timeline["undated_records"]
            for event in events:
                require(math.isfinite(event["day"]), "Invalid event day")
                require(bool(event["time_origin"]), "Missing time origin")
            return f"{len(events)} dated, {len(undated)} undated"

        def imaging():
            require(0 <= len(patient.studies) <= patient.annotation_count, "Invalid annotation counts")
            for study in patient.studies:
                roles = available_roles(study)
                require(bool(roles), "Verified study has no surface")
                for role in roles:
                    read_surface(study[role + "_mesh"])
            return f"{len(patient.studies)}/{patient.annotation_count} verified annotation sets"

        def predictions():
            records = source.predictions(patient)
            if patient.simulated or patient.cohort_id != "TCGA-LUAD":
                require(not records,"Unexpected published prediction")
                return "Correctly withheld"
            check_predictions(records)
            return f"{len(records)} published outputs; {sum(r['status'] != 'unavailable' for r in records)} available"

        run(name + " clinical",clinical)
        run(name + " timeline",timeline)
        run(name + " asset verification",imaging)
        run(name + " published predictions",predictions)

    counts = {status: sum(s == status for _,s in results) for status in ("PASS","FAIL","SKIP")}
    print("\n" + " | ".join(f"{key}: {value}" for key,value in counts.items()))
    print("Data and asset smoke check only. Browser interaction and geometric alignment require separate validation.")
    return int(counts["FAIL"] > 0)


if __name__ == "__main__":
    sys.exit(main())
