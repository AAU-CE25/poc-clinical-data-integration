"""Read the released cohort and optional paired MLEF C2 prediction exports."""
import csv
from io import TextIOWrapper
from zipfile import ZipFile

ENDPOINTS = {"DCR": "Disease control", "OS_6": "6-month survival", "OS_24": "24-month survival"}
VARIANTS = {"cb-only/": "Clinical + blood", "": "Clinical + blood + pathology + radiomics"}
FEATURES = {"pyradiomics": "Radiomics", "fmrad": "Imaging embeddings",
            "digital_pathology": "Pathology embeddings", "digital_pathology_titan": "Pathology embeddings (TITAN)"}


def records(archive, name):
    with archive.open(name) as raw, TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def load_cohort(data_zip, results_zip=None):
    with ZipFile(data_zip) as archive:
        def table(name):
            result = {}
            for row in records(archive, f"I3LUNG_DATA/{name}.csv"):
                subject = row["Subject"]
                if not subject or subject in result:
                    raise ValueError(f"Missing or duplicate subject in {name}")
                result[subject] = row
            return result
        clinical, outcomes, genomics = (table(n) for n in ("cb", "outcomes", "genomics"))
        available = {label: {r["Subject"] for r in records(archive, f"I3LUNG_DATA/{name}.csv")}
                     for name, label in FEATURES.items()}
    predictions = {}
    if results_zip:
        with ZipFile(results_zip) as archive:
            for endpoint in ENDPOINTS:
                for variant in VARIANTS:
                    for split in ("TEST", "EXVAL"):
                        path = f"mlef_pipeline/results/{endpoint}/C2/CB_DP_PYRAD/{variant}prediction_{split}.csv"
                        for r in records(archive, path):
                            subject = r["Subject"]
                            if clinical[subject]["SET"] != split or float(outcomes[subject][endpoint]) != float(r["y_true"]):
                                raise ValueError(f"Split or outcome mismatch for subject {subject}: {path}")
                            value = float(r["y_proba"])
                            pair = predictions.setdefault(subject, {}).setdefault(endpoint, {})
                            if not 0 <= value <= 1 or variant in pair:
                                raise ValueError(f"Invalid or duplicate score for subject {subject}: {path}")
                            pair[variant] = value
        if any(set(pair) != set(VARIANTS) for ep in predictions.values() for pair in ep.values()):
            raise ValueError("The two model exports contain different subjects.")
    return clinical, outcomes, genomics, available, predictions
