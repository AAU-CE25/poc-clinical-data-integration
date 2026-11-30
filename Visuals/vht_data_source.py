"""Read-only frontend boundary. A future external provider can implement this interface."""
from dataclasses import dataclass, asdict
import json
import subprocess
import sys
from pathlib import Path
from typing import Protocol

import pandas as pd



@dataclass
class PatientView:
    patient_id: str
    cohort_id: str
    publication_id: str
    summary: dict
    studies: list
    clinical_records_html: str
    provenance: dict
    asset_checks: pd.DataFrame
    annotation_count: int
    simulated: bool
    timeline: dict


class PatientDataSource(Protocol):
    def publications(self) -> pd.DataFrame: ...
    def patient(self, patient_id: str, publication_id: str) -> PatientView: ...
    def predictions(self, patient: PatientView) -> list[dict]: ...


class LakehouseDataSource:
    def __init__(self, lakehouse_root: Path, asset_root: Path):
        self.root = Path(lakehouse_root)
        self.assets = Path(asset_root)

    def publications(self):
        from vht_lakehouse import list_publications
        return list_publications(self.root)

    def patient(self, patient_id, publication_id):
        from vht_lakehouse import (load_lakehouse_snapshot, publication_source_label,
                                   clinical_summary, clinical_facts_html)
        from vht_timeline import extract_timeline
        snap = load_lakehouse_snapshot(self.root, publication_id, self.assets)
        p = snap.participant
        if p["participant_id"] != patient_id or snap.bundle_id != publication_id:
            raise ValueError("Selected patient and publication do not match.")
        cohort = p["project_id"]
        source = publication_source_label(snap.bundle)
        return PatientView(
            patient_id, cohort, publication_id, clinical_summary(snap),
            list(snap.imaging.get((cohort, patient_id), [])),
            clinical_facts_html(snap),
            {"bundle_id": snap.bundle_id, "source": source or "GDC publication",
             "silver": snap.bundle["silver"],
             "source_references": snap.records["source_references"]},
            snap.asset_checks, len(snap.records["annotations"]), bool(source),
            extract_timeline(snap.records["clinical_facts"]),
        )

    def predictions(self, patient):
        if patient.simulated or patient.cohort_id != "TCGA-LUAD":
            return []
        from lakehouse_poc.lakehouse.predictions import read_predictions
        return read_predictions(self.root, patient.cohort_id, patient.patient_id)


class IsolatedLakehouseDataSource:
    """Run native database reads in a short-lived process, not a UI thread."""
    def __init__(self, lakehouse_root, asset_root):
        self.root = Path(lakehouse_root).resolve()
        self.assets = Path(asset_root).resolve()

    def _read(self, action, *args):
        command = [sys.executable, "-X", "faulthandler",
                   str(Path(__file__).resolve()), str(self.root), str(self.assets),
                   action, *args]
        try:
            result = subprocess.run(command, capture_output=True, encoding="utf-8",
                                    errors="replace", timeout=180)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"{action} worker exceeded 180 seconds.") from exc
        if result.returncode:
            detail = result.stderr.strip()[-3500:] or "No Python traceback was emitted."
            code = result.returncode
            raise RuntimeError(
                f"{action} worker exited with code {code} "
                f"(0x{code & 0xffffffff:08X}). {detail}"
            )
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{action} worker returned invalid JSON.") from exc

    def publications(self):
        result = self._read("publications")
        return pd.DataFrame(result["rows"], columns=result["columns"])

    def patient(self, patient_id, publication_id):
        result = self._read("patient", patient_id, publication_id)
        result["asset_checks"] = pd.DataFrame(**result["asset_checks"])
        if result["patient_id"] != patient_id or result["publication_id"] != publication_id:
            raise ValueError("Worker returned the wrong patient or publication.")
        return PatientView(**result)

    def predictions(self, patient):
        if patient.simulated or patient.cohort_id != "TCGA-LUAD":
            return []
        return self._read("predictions", patient.cohort_id, patient.patient_id)


def _worker():
    from contextlib import redirect_stdout
    root, assets, action, *args = sys.argv[1:]
    source = LakehouseDataSource(root, assets)
    # Reserve stdout for the response. Diagnostics go to stderr.
    with redirect_stdout(sys.stderr):
        if action == "publications":
            rows = source.publications()
            result = {"columns": list(rows.columns),
                      "rows": json.loads(rows.to_json(orient="records", date_format="iso"))}
        elif action == "patient":
            view = source.patient(*args)
            result = asdict(view)
            checks = view.asset_checks
            result["asset_checks"] = {"columns": list(checks.columns),
                                      "data": checks.values.tolist()}
        elif action == "predictions":
            from lakehouse_poc.lakehouse.predictions import read_predictions
            result = read_predictions(source.root, *args)
        else:
            raise ValueError(f"Unknown action: {action}")
    print(json.dumps(result, default=str, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    _worker()
