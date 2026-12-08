"""Read-only prediction navigation timing and longitudinal coverage audit.

Place in Visuals/tests and run from Visuals:
  python -m tests.benchmark_prediction_views
  python -m tests.benchmark_prediction_views --mode coverage
"""
import argparse
import os
from pathlib import Path
import statistics
import time

ASSETS = Path(__file__).resolve().parent.parent
OUTPUTS = ("Published survival", "Illustrative lesion & treatment progression",
           "Illustrative spatial field", "Illustrative metastatic progression")
ILLUSTRATIVE_OUTPUTS = {
    "Illustrative lesion & treatment progression": "Lesion & treatment progression",
    "Illustrative spatial field": "Spatial field",
    "Illustrative metastatic progression": "Metastatic progression",
}


def coverage(root):
    from vht_data_source import IsolatedLakehouseDataSource
    from vht_progression_geometry import ROLE_FIELDS, comparison_pairs, study_date

    source = IsolatedLakehouseDataSource(root, ASSETS)
    index = source.publications()
    originals = index[index.source_label.fillna("").eq("")]
    candidates = originals[originals.has_declared_model]
    print(f"Original patients: {originals.participant_id.nunique()}")
    print(f"Patients declaring imaging: {candidates.participant_id.nunique()}")
    print(f"Original publications to verify: {len(candidates)}", flush=True)
    by_role = {role: set() for role in ROLE_FIELDS}
    verified, failed = set(), []
    # Keep comparisons inside a publication; never combine two publication
    # revisions as if they were separate examinations.
    for row in candidates.itertuples(index=False):
        pid, bid = row.participant_id, row.bundle_id
        try:
            patient = source.patient(pid, bid)
            if patient.studies:
                verified.add(pid)
            for role in ROLE_FIELDS:
                pairs = comparison_pairs(patient.studies, role)
                if not pairs:
                    continue
                by_role[role].add(pid)
                algorithms = sorted({a["algorithm"] for a, _ in pairs})
                for algorithm in algorithms:
                    dates = sorted({study_date(s) for pair in pairs
                                    if pair[0]["algorithm"] == algorithm for s in pair})
                    print(f"{pid} / {bid[:12]} | {role} | {algorithm} | "
                          f"{len(dates)} dates: {', '.join(map(str, dates))}", flush=True)
        except Exception as exc:
            failed.append((pid, bid))
            print(f"FAIL | {pid} / {bid[:12]} | {exc}", flush=True)
    print(f"Patients with verified local imaging: {len(verified)}")
    for role, patients in by_role.items():
        print(f"Comparable {role}: {len(patients)} unique patients")
    print(f"Comparable lesion annotations: {len(by_role['Tumor'] | by_role['Nodules'])}")
    print(f"Any comparable anatomy: {len(set.union(*by_role.values()))}")
    print(f"Failed publication reads: {len(failed)}")
    print("Eligibility for recorded comparison only; native source volume availability,"
          " lesion correspondence and clinical alignment are not established.")
    return int(bool(failed))


def benchmark(root, patient_id, repeats, timeout):
    from streamlit.testing.v1 import AppTest
    from vht_data_source import IsolatedLakehouseDataSource

    index = IsolatedLakehouseDataSource(root, ASSETS).publications()
    rows = index[index.participant_id.eq(patient_id) & index.source_label.fillna("").eq("")]
    if rows.empty:
        raise ValueError(f"No original publication for {patient_id}")
    bid = rows.iloc[0].bundle_id
    os.environ["VHT_LAKEHOUSE_ROOT"] = str(root.resolve())
    app = AppTest.from_file(str(ASSETS / "vht_app.py"), default_timeout=timeout)
    app.session_state["vht-workspace"] = "Patient browser"

    def checked_run():
        start = time.perf_counter()
        app.run(timeout=timeout)
        elapsed = time.perf_counter() - start
        if len(app.exception):
            raise RuntimeError("; ".join(str(ex.message) for ex in app.exception))
        if len(app.error):
            raise RuntimeError("; ".join(str(ex.value) for ex in app.error))
        return elapsed

    def widget(elements, label):
        matches = [element for element in elements if element.label == label]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one widget labelled {label!r}, found {len(matches)}")
        return matches[0]

    print(f"Patient: {patient_id} / {bid[:12]}", flush=True)
    checked_run()
    widget(app.selectbox, "Patient").set_value(patient_id)
    checked_run()
    pub = widget(app.selectbox, "Publication")
    pub.set_value(bid)
    checked_run()
    print("Times include Streamlit server execution and chart serialization, "
          "not browser rendering/network time. First pass is first visit in this session.", flush=True)
    times = {name: [] for name in OUTPUTS}
    for round_index in range(repeats + 1):
        # Enter from Overview so all four timings represent navigation.
        for name in OUTPUTS:
            app.radio(key="patient_view_page").set_value("Overview")
            checked_run()
            # Set both levels of prediction navigation before entering the page,
            # so this measures exactly one render of the requested view.
            section = "Model library" if name == "Published survival" else "Illustrative views"
            app.session_state[f"prediction-workspace-{bid}"] = section
            if name in ILLUSTRATIVE_OUTPUTS:
                app.session_state[f"illustrative-type-{bid}"] = ILLUSTRATIVE_OUTPUTS[name]
            app.radio(key="patient_view_page").set_value("Predictions")
            elapsed = checked_run()
            current = widget(app.radio, "Prediction workspace")
            if current.value != section:
                raise RuntimeError(f"Expected workspace {section!r}, rendered {current.value!r}")
            if name == "Published survival":
                selected_model = widget(app.selectbox, "Model").value
                if selected_model != "survival_cox":
                    raise RuntimeError(f"Expected 'survival_cox', rendered {selected_model!r}")
                if not any(item.label == "Estimated survival" for item in app.metric):
                    raise RuntimeError("No published survival curve was rendered. Use a patient with "
                                       "one available published TCGA-LUAD survival output.")
            else:
                current = widget(app.radio, "Illustrative output")
                expected = ILLUSTRATIVE_OUTPUTS[name]
                if current.value != expected:
                    raise RuntimeError(f"Expected {expected!r}, rendered {current.value!r}")
            times[name].append(elapsed)
            print(f"Round {round_index + 1} | {name:44} | {elapsed:.3f} s", flush=True)
    print("\nSummary")
    for name, durations in times.items():
        print(f"{name:44} | first {durations[0]:.3f}s | "
              f"repeat median {statistics.median(durations[1:]):.3f}s")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("benchmark", "coverage", "both"), default="benchmark")
    parser.add_argument("--root", type=Path, default=Path(os.environ.get(
        "VHT_LAKEHOUSE_ROOT", ASSETS.parent / "database/data/lakehouse_pilot")))
    parser.add_argument("--patient", default="TCGA-50-5072")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least one")
    status = 0
    if args.mode in ("benchmark", "both"):
        status |= benchmark(args.root, args.patient.upper(), args.repeats, args.timeout)
    if args.mode in ("coverage", "both"):
        status |= coverage(args.root)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
