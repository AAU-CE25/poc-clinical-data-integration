"""Manual, source-specific clinical clinic batches in the existing shared lakehouse."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
from uuid import uuid4
import xml.etree.ElementTree as ET

from ..extractors import clinic_feeds as transport
from ..extractors.landing import target_path
from . import prototype
from .full_cohort import atomic_json
from .pilot_inputs import canonical, checksum, clinical_projection, digest, identity, integer, require, unique

PROFILE = "clinical-demographics-diagnosis-1"
PATIENTS = {"TCGA-50-6590", "TCGA-50-5941", "TCGA-50-5072", "TCGA-J2-A4AD", "TCGA-J2-A4AG"}
FIELDS = {
    "participant": ("gender", "age_at_initial_pathologic_diagnosis"),
    "diagnosis": ("histological_type", "anatomic_neoplasm_subdivision", "stage_event/clinical_stage",
                  "stage_event/pathologic_stage", "stage_event/system_version"),
}
PROFILE_KEYS = {
    "format", "is_synthetic", "clinic_id", "local_patient_id", "local_diagnosis_id", "revision",
    "previous_export_sha256", "export_sha256", "manifest_sha256", "mapping_version", "mapping_sha256",
    "identity_mapping_id", "validation_id", "seed_sha256", "generator_sha256", "adapter_sha256",
}
MANIFEST_KEYS = {
    "format", "is_synthetic", "clinic_id", "local_patient_id", "local_diagnosis_id", "revision",
    "previous_export_sha256", "filename", "export_sha256", "mapping_version", "mapping_sha256",
    "participant_id", "case_id", "file_id", "seed_sha256", "generator_sha256", "upstream_cells", "omissions",
}
AUDIT_TABLES = ("clinic_identity_mappings", "clinic_validation_results")


class InvalidCell(ValueError):
    def __init__(self, field, value, reason):
        super().__init__(f"{field}: {reason} ({value!r})")
        self.issue = {"field": field, "raw_value": value, "reason": reason}


class BatchRejected(ValueError):
    def __init__(self, report):
        super().__init__("Clinic batch rejected; no clinical rows or Gold publications written. See validation report.")
        self.report = report


def mapping_config(payload: bytes) -> dict:
    config = transport.loads(payload)
    require(isinstance(config, dict) and set(config) ==
            {"format", "mapping_version", "patients", "identities", "clinics", "omission"},
            "Unsupported mapping configuration structure")
    require(config["format"] == PROFILE and isinstance(config["mapping_version"], str)
            and bool(config["mapping_version"]), "Unsupported mapping profile/version")
    patients = unique(config["patients"], ("participant_id",), "clinic seed patient")
    require({key[0] for key in patients} == PATIENTS, "Clinic mapping must contain exactly the five approved patients")
    for patient in patients.values():
        require(set(patient) == {"participant_id", "project_id", "case_id", "file_id", "xml_sha256"}
                and patient["project_id"] == "TCGA-LUAD", "Invalid clinic seed identity")
        checksum(patient["xml_sha256"], "clinic seed")
    require(set(config["clinics"]) == {"A", "B", "C"}, "Exactly simulated clinics A/B/C are supported")
    identities = unique(config["identities"], ("clinic_id", "local_patient_id"), "clinic patient mapping")
    unique(config["identities"], ("clinic_id", "local_diagnosis_id"), "clinic diagnosis mapping")
    require(len(identities) == 15, "Exactly fifteen explicit clinic identity mappings are required")
    for clinic_id, clinic in config["clinics"].items():
        require(clinic["encoding"] == {"A": "ndjson", "B": "csv", "C": "xml"}[clinic_id],
                "Unsupported clinic encoding")
        require(set(clinic) == {"encoding", "fields", "codes", "missing_codes"}
                and set(clinic["fields"].values()) == set(FIELDS["participant"] + FIELDS["diagnosis"])
                and len(clinic["fields"]) == 7, "Incomplete/duplicate clinic field mapping")
        require(set(clinic["codes"]) <= set(clinic["fields"].values()), "Unmapped codebook field")
        for codes in [*clinic["codes"].values(), clinic["missing_codes"]]:
            require(isinstance(codes, dict) and bool(codes)
                    and all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in codes.items())
                    and len(set(codes.values())) == len(codes), "Ambiguous/invalid clinic codebook")
        members = [r for r in identities.values() if r["clinic_id"] == clinic_id]
        require({r["participant_id"] for r in members} == PATIENTS and len(members) == 5,
                "Each clinic must map explicitly to the same five patients")
        for row in members:
            require(set(row) == {"clinic_id", "local_patient_id", "local_diagnosis_id", "participant_id"}
                    and re.fullmatch(rf"{clinic_id}-\d{{3}}", row["local_patient_id"]) is not None
                    and re.fullmatch(r"[A-C]-\d{3}-diagnosis", row["local_diagnosis_id"]) is not None,
                    "Invalid synthetic local alias")
    require(config["omission"] == {"clinic_id": "B", "local_patient_id": "B-001", "revision": 1,
                                  "field": "age_at_initial_pathologic_diagnosis",
                                  "reason": "synthetic_export_omission"},
            "Unsupported synthetic omission policy")
    require(identities[("B", "B-001")]["participant_id"] == "TCGA-50-6590",
            "The approved correction belongs only to TCGA-50-6590")
    return config


def load_seeds(plan_payload: bytes, raw_root: Path, config: dict) -> dict:
    plan = transport.loads(plan_payload)
    require(plan["format"] == "vht-full-clinical-1"
            and {c["submitter_id"] for c in plan["cases"]} == PATIENTS
            and len(plan["cases"]) == 5 and len(plan["files"]) == 5, "Use only the existing five-patient plan")
    cases = unique(plan["cases"], ("submitter_id",), "seed case")
    seeds = {}
    for patient in config["patients"]:
        pid = patient["participant_id"]
        case = cases[(pid,)]
        require(case["case_id"] == patient["case_id"]
                and case["project"]["project_id"] == patient["project_id"], "Seed case mapping contradicts pinned plan")
        files = [f for f in plan["files"] if f["file_id"] == patient["file_id"]]
        require(len(files) == 1, "Missing/ambiguous pinned seed file")
        file = files[0]
        require(file["access"] == "open" and file["data_type"] == "Clinical Supplement"
                and file["data_format"] == "BCR XML" and len(file["cases"]) == 1
                and file["cases"][0]["case_id"] == case["case_id"]
                and file["cases"][0]["submitter_id"] == pid
                and file["cases"][0]["project"]["project_id"] == patient["project_id"], "Contradictory seed file identity")
        require(isinstance(file["file_name"], str) and file["file_name"] not in ("", ".", "..")
                and not any(c in file["file_name"] for c in "/\\:"), "Unsafe seed filename")
        path = target_path(raw_root, dict(file, project_id=patient["project_id"]))
        require(path.resolve().is_relative_to(raw_root.resolve()), "Seed file leaves raw root")
        payload = transport.read_bytes(path)
        require(len(payload) == file["file_size"] and hashlib.md5(payload).hexdigest() == file["md5sum"]
                and digest(payload) == patient["xml_sha256"], f"Missing/corrupt pinned clinical seed: {pid}")
        seeds[pid] = seed_projection(patient, payload)
    return seeds


def seed_projection(patient: dict, payload: bytes) -> dict:
    person, facts = clinical_projection(payload, patient["case_id"], patient["participant_id"], patient["project_id"])
    diagnoses = [f for f in facts if f["kind"] == "diagnosis" and f["record_context"] == "patient"]
    require(len(diagnoses) == 1, "Exactly one source diagnosis context is required")
    source_cells = {
        "participant": transport.loads(person["source_values_json"].encode()),
        "diagnosis": transport.loads(diagnoses[0]["source_values_json"].encode()),
    }
    cells = {kind: {field: source_cells[kind][field] for field in fields} for kind, fields in FIELDS.items()}
    return {"payload": payload, "patient": patient, "cells": cells}


def fingerprint(module) -> str:
    require(module.__file__ is not None, f"Missing clinic fingerprint source: {module.__name__}")
    return digest(Path(module.__file__).read_bytes())


def adapter_fingerprint() -> str:
    return identity(("clinical_harmonization", digest(Path(__file__).read_bytes())),
                    ("clinic_feeds", fingerprint(transport)))


def omission_fields(config: dict, alias: dict, revision: int) -> list[str]:
    policy = config["omission"]
    return [policy["field"]] if all(alias[k] == policy[k] for k in ("clinic_id", "local_patient_id")) \
        and revision == policy["revision"] else []


def export_records(config: dict, alias: dict, seed: dict, revision: int) -> list[dict]:
    clinic = config["clinics"][alias["clinic_id"]]
    fields = {target: source for source, target in clinic["fields"].items()}
    omitted = omission_fields(config, alias, revision)
    records = []
    for kind, cells in seed["cells"].items():
        encoded = {}
        for field, cell in cells.items():
            if field in omitted:
                require(cell["value"] is not None, "The omission demo requires an existing recorded value")
                continue
            value, reason = cell["value"], cell["missing_reason"]
            codebook = clinic["codes"].get(field)
            lookup = clinic["missing_codes"] if value is None else codebook
            original = reason if value is None else value
            if lookup is not None:
                matches = [code for code, canonical_value in lookup.items() if canonical_value == original]
                require(len(matches) == 1, f"No unambiguous export code for {field}: {original!r}")
                original = matches[0]
            encoded[fields[field]] = {"value": None if value is None else original,
                                     "missing_code": original if value is None else None}
        records.append({"record_type": kind, "local_patient_id": alias["local_patient_id"],
                        "local_record_id": alias["local_patient_id"] if kind == "participant"
                        else alias["local_diagnosis_id"], "fields": encoded})
    return records


def immutable_file(path: Path, payload: bytes) -> None:
    if path.exists():
        require(path.read_bytes() == payload, f"Immutable clinic export differs: {path}; use a new revision directory")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(payload)
    require(path.read_bytes() == payload, f"Clinic export write integrity failure: {path}")


def export_batch(mapping_path: Path, plan_path: Path, raw_root: Path, exports_root: Path,
                 correction: bool = False) -> list[Path]:
    mapping_payload = transport.read_bytes(mapping_path)
    config = mapping_config(mapping_payload)
    seeds = load_seeds(transport.read_bytes(plan_path), raw_root, config)
    exports_root = exports_root.resolve()
    require(not exports_root.is_relative_to(raw_root.resolve())
            and not raw_root.resolve().is_relative_to(exports_root)
            and not plan_path.resolve().is_relative_to(exports_root)
            and not mapping_path.resolve().is_relative_to(exports_root), "Exports must be isolated from source inputs")
    revision = 2 if correction else 1
    aliases = [a for a in config["identities"] if not correction
               or (a["clinic_id"], a["local_patient_id"]) == ("B", "B-001")]
    paths = []
    with prototype.writer_lock(exports_root):
        for alias in sorted(aliases, key=lambda a: (a["clinic_id"], a["local_patient_id"])):
            seed = seeds[alias["participant_id"]]
            encoding = config["clinics"][alias["clinic_id"]]["encoding"]
            directory = exports_root / alias["clinic_id"] / alias["local_patient_id"] / f"r{revision:04d}"
            require(directory.resolve().is_relative_to(exports_root), "Export path leaves isolated root")
            predecessor = None
            if correction:
                previous = transport.loads(transport.read_bytes(directory.parent / "r0001" / "manifest.json"))
                previous_payload = transport.read_bytes(directory.parent / "r0001" / f"feed.{encoding}")
                require(previous["revision"] == 1 and previous["local_patient_id"] == alias["local_patient_id"]
                        and previous["clinic_id"] == alias["clinic_id"]
                        and digest(previous_payload) == previous["export_sha256"], "Invalid correction predecessor export")
                predecessor = digest(previous_payload)
            payload = transport.encode(export_records(config, alias, seed, revision), encoding)
            manifest = {
                "format": PROFILE, "is_synthetic": True, **alias, "revision": revision,
                "previous_export_sha256": predecessor, "filename": f"feed.{encoding}",
                "export_sha256": digest(payload), "mapping_version": config["mapping_version"],
                "mapping_sha256": digest(mapping_payload), "case_id": seed["patient"]["case_id"],
                "file_id": seed["patient"]["file_id"], "seed_sha256": digest(seed["payload"]),
                "generator_sha256": adapter_fingerprint(), "upstream_cells": seed["cells"],
                "omissions": omission_fields(config, alias, revision),
            }
            immutable_file(directory / manifest["filename"], payload)
            path = directory / "manifest.json"
            immutable_file(path, (canonical(manifest) + "\n").encode())
            paths.append(path)
    return paths


def normalize(records: list[dict], manifest: dict, config: dict, seed: dict) -> tuple[dict, list[dict]]:
    alias = next((a for a in config["identities"] if
                  (a["clinic_id"], a["local_patient_id"]) == (manifest["clinic_id"], manifest["local_patient_id"])), None)
    require(alias is not None, "Unmapped clinic/local patient identity")
    require(all(manifest[k] == alias[k] for k in alias), "Contradictory canonical/local identity")
    clinic = config["clinics"][alias["clinic_id"]]
    expected_omissions = omission_fields(config, alias, manifest["revision"])
    require(manifest["omissions"] == expected_omissions, "Unsupported/contradictory synthetic omission")
    require(manifest["upstream_cells"] == seed["cells"], "Original GDC cell provenance contradicts pinned XML")
    mapped = {}
    for record in transport.validate_records(records):
        kind = record["record_type"]
        expected_id = alias["local_patient_id"] if kind == "participant" else alias["local_diagnosis_id"]
        require(record["local_patient_id"] == alias["local_patient_id"] and record["local_record_id"] == expected_id,
                "Contradictory source record identity")
        cells = {}
        for raw_field, raw in record["fields"].items():
            field = clinic["fields"].get(raw_field)
            if field not in FIELDS[kind]:
                raise InvalidCell(raw_field, raw, "unmapped or wrong-context field")
            if field in cells:
                raise InvalidCell(raw_field, raw, "duplicate canonical field")
            value, reason = raw["value"], None
            if value is None:
                if raw["missing_code"] not in clinic["missing_codes"]:
                    raise InvalidCell(raw_field, raw["missing_code"], "unmapped missing code")
                reason = clinic["missing_codes"][raw["missing_code"]]
            elif field in clinic["codes"]:
                if value not in clinic["codes"][field]:
                    raise InvalidCell(raw_field, value, "unmapped value code")
                value = clinic["codes"][field][value]
            elif field == "age_at_initial_pathologic_diagnosis":
                try:
                    value = integer(value, raw_field, 0)
                except ValueError as exc:
                    raise InvalidCell(raw_field, value, str(exc)) from exc
            original = seed["cells"][kind][field]
            original_value = original["value"]
            if field == "age_at_initial_pathologic_diagnosis" and original_value is not None:
                original_value = integer(original_value, "original age", 0)
            if value != original_value or reason != original["missing_reason"]:
                raise InvalidCell(raw_field, raw, "value/missingness contradicts original observed GDC source")
            cells[field] = {"value": value, "missing_reason": reason, "source_text": raw["value"],
                            "attributes": {}, "clinic_raw": {"field": raw_field, **raw}, "upstream_gdc": original}
        for field in FIELDS[kind]:
            if field in expected_omissions:
                require(field not in cells and seed["cells"][kind][field]["value"] is not None,
                        "Declared omission contradicts feed/source")
                cells[field] = {"value": None, "missing_reason": "synthetic_export_omission", "source_text": None,
                                "attributes": {}, "clinic_raw": {"field": None, "omitted": True},
                                "upstream_gdc": seed["cells"][kind][field]}
            else:
                require(field in cells, f"Missing required source field: {field}")
        mapped[kind] = cells
    participant = {"project_id": seed["patient"]["project_id"], "case_id": seed["patient"]["case_id"],
                   "source_values_json": canonical(mapped["participant"])}
    participant.update({f: c["value"] for f, c in mapped["participant"].items()})
    diagnosis = {"kind": "diagnosis", "record_context": "patient", "source_record_id": alias["local_diagnosis_id"],
                 "source_values_json": canonical(mapped["diagnosis"]), "clinical_date": None, "time_origin": None,
                 "time_units": None, "adjudication_status": "unreconciled"}
    diagnosis.update({f.rsplit("/", 1)[-1]: c["value"] for f, c in mapped["diagnosis"].items()})
    return participant, [diagnosis]


def audit_schemas():
    import pyarrow as pa

    def schema(required, optional=()):
        return pa.schema([pa.field(name, pa.string(), nullable=False) for name in required]
                         + [pa.field(name, pa.int64() if name == "revision" else pa.string()) for name in optional]
                         + [pa.field("batch_id", pa.string(), nullable=False),
                            pa.field("ingested_at", pa.string(), nullable=False)])

    return {
        "clinic_identity_mappings": schema(("mapping_id", "mapping_version", "mapping_sha256", "clinic_id",
            "local_patient_id", "local_diagnosis_id", "participant_id", "project_id", "case_id",
            "upstream_diagnosis_id", "evidence_json")),
        "clinic_validation_results": schema(("validation_id", "mapping_sha256", "adapter_sha256", "status", "issues_json"),
            ("mapping_version", "clinic_id", "local_patient_id", "participant_id", "revision",
             "manifest_sha256", "export_sha256", "identity_mapping_id")),
    }


def revision_row(values: dict, key: str, batch_id: str, now: str) -> dict:
    return dict(values, **{key: identity(values)}, batch_id=batch_id, ingested_at=now)


def content(row: dict, key: str) -> dict:
    return {k: v for k, v in row.items() if k not in {key, "batch_id", "ingested_at"}}


def identity_rows(config: dict, mapping_hash: str, batch_id: str, now: str) -> list[dict]:
    patients = {p["participant_id"]: p for p in config["patients"]}
    return [revision_row(dict(alias, mapping_version=config["mapping_version"], mapping_sha256=mapping_hash,
                 project_id=patients[alias["participant_id"]]["project_id"],
                 case_id=patients[alias["participant_id"]]["case_id"],
                 upstream_diagnosis_id=patients[alias["participant_id"]]["case_id"],
                 evidence_json=canonical({"source_system": "GDC", "origin": "observed",
                                          **patients[alias["participant_id"]]})), "mapping_id", batch_id, now)
            for alias in config["identities"]]


def stored_rows(root: Path, name: str) -> list[dict]:
    from deltalake import DeltaTable

    table = DeltaTable(str(root / "silver" / name))
    require(table.to_pyarrow_table().schema.equals(audit_schemas()[name]), f"Clinic audit schema differs: {name}")
    return table.to_pyarrow_table().to_pylist()


def validate_profile(profile: dict) -> None:
    require(isinstance(profile, dict) and set(profile) == PROFILE_KEYS and profile["format"] == PROFILE
            and profile["is_synthetic"] is True and profile["clinic_id"] in ("A", "B", "C"),
            "Unsupported/malformed synthetic clinical profile")
    require(isinstance(profile["revision"], int) and not isinstance(profile["revision"], bool)
            and profile["revision"] in (1, 2), "Unsupported clinic source revision")
    for key in PROFILE_KEYS:
        if key.endswith("sha256") and key != "previous_export_sha256":
            checksum(profile[key], key)
        elif key == "previous_export_sha256" and profile[key] is not None:
            checksum(profile[key], key)
    require((profile["revision"] == 1) == (profile["previous_export_sha256"] is None),
            "Clinic correction must pin its predecessor")
    require(all(isinstance(profile[k], str) and profile[k] for k in
                ("local_patient_id", "local_diagnosis_id", "mapping_version", "identity_mapping_id", "validation_id")),
            "Missing clinic mapping/validation identity")
    checksum(profile["identity_mapping_id"], "identity mapping ID")
    checksum(profile["validation_id"], "validation ID")


def source_bytes(root: Path, bundle: dict, name: str) -> bytes:
    record = bundle["sources"][name]
    sha = checksum(record["sha256"], name)
    expected = Path("bronze") / sha / name
    require(record["path"] == str(expected), f"Unexpected clinic Bronze path: {name}")
    require((root / expected).resolve().is_relative_to(root.resolve()), "Clinic Bronze symlink leaves lakehouse")
    payload = transport.read_bytes(root / expected)
    require(digest(payload) == sha and len(payload) == record["bytes"], f"Corrupt clinic Bronze source: {name}")
    return payload


def verify_clinic_pins(root: Path, bundle: dict) -> None:
    profile = bundle["execution"]["clinic_profile"]
    validate_profile(profile)
    rows = {}
    for name, key, expected in (("clinic_identity_mappings", "mapping_id", profile["identity_mapping_id"]),
                                ("clinic_validation_results", "validation_id", profile["validation_id"])):
        matches = [r for r in stored_rows(root, name) if r[key] == expected]
        require(len(matches) == 1 and identity(content(matches[0], key)) == expected,
                f"Missing/corrupt pinned clinic audit row: {name}")
        rows[name] = matches[0]
    mapping_row, validation = (rows[n] for n in AUDIT_TABLES)
    require(mapping_row["participant_id"] == bundle["participant_id"]
            and all(mapping_row[k] == profile[k] for k in
                    ("clinic_id", "local_patient_id", "local_diagnosis_id", "mapping_version", "mapping_sha256")),
            "Pinned clinic identity contradicts publication")
    require(validation["status"] == "valid" and all(validation[k] == profile[k] for k in
            ("clinic_id", "local_patient_id", "revision", "manifest_sha256", "export_sha256",
             "mapping_version", "mapping_sha256", "adapter_sha256"))
            and validation["identity_mapping_id"] == profile["identity_mapping_id"]
            and validation["participant_id"] == bundle["participant_id"], "Invalid pinned clinic validation result")
    mapping_payload = source_bytes(root, bundle, "clinic_mapping.json")
    require(digest(mapping_payload) == profile["mapping_sha256"], "Pinned clinic mapping hash mismatch")
    config = mapping_config(mapping_payload)
    expected_maps = identity_rows(config, profile["mapping_sha256"], "ignored", "ignored")
    require(any(content(r, "mapping_id") == content(mapping_row, "mapping_id") for r in expected_maps),
            "Pinned identity differs from stored mapping bytes")
    manifest_payload = source_bytes(root, bundle, "clinic_manifest.json")
    require(digest(manifest_payload) == profile["manifest_sha256"], "Pinned clinic manifest hash mismatch")
    manifest = transport.loads(manifest_payload)
    require(set(manifest) == MANIFEST_KEYS and all(manifest[k] == profile[k] for k in
            MANIFEST_KEYS & PROFILE_KEYS), "Clinic manifest/profile mismatch")
    require(validation["issues_json"] == canonical([
        {"field": f, "raw_value": None, "reason": "synthetic_export_omission"} for f in manifest["omissions"]]),
        "Pinned clinic validation omission evidence differs")
    patient = next(p for p in config["patients"] if p["participant_id"] == bundle["participant_id"])
    xml = source_bytes(root, bundle, "clinical.xml")
    require(digest(xml) == profile["seed_sha256"] == patient["xml_sha256"], "Original clinic seed hash mismatch")
    encoding = config["clinics"][profile["clinic_id"]]["encoding"]
    payload = source_bytes(root, bundle, f"feed.{encoding}")
    require(digest(payload) == profile["export_sha256"], "Pinned clinic export hash mismatch")
    person, facts = normalize(transport.decode(payload, encoding), manifest, config, seed_projection(patient, xml))
    expected = {"participants": [person], "clinical_facts": facts}
    for name in prototype.SILVER_TABLES:
        actual = bundle["records"][name]
        if name not in expected:
            require(not actual, f"Synthetic clinical-only profile contains {name}")
            continue
        require(len(actual) == 1, "Synthetic profile has duplicate/missing selected records")
        for field, value in expected[name][0].items():
            require(actual[0][field] == value, f"Synthetic clinical projection mismatch: {name}.{field}")
        require(actual[0]["source_system"] == f"SIMULATED_CLINIC/{profile['clinic_id']}"
                and actual[0]["origin"] == "derived" and actual[0]["raw_sha256"] == profile["export_sha256"],
                "Synthetic clinical source/origin mismatch")
        provenance = transport.loads(actual[0]["provenance_json"].encode())
        require(provenance["evidence"]["clinic_profile"] == profile
                and provenance["source_namespace"] == actual[0]["source_system"],
                "Synthetic clinical provenance profile mismatch")


def predecessor_exists(root: Path, manifest: dict) -> None:
    from deltalake import DeltaTable

    if manifest["revision"] == 1:
        require(manifest["previous_export_sha256"] is None, "Initial clinic export has a predecessor")
        return
    path = root / "gold" / "patient_bundles"
    require(DeltaTable.is_deltatable(str(path)), "Correction predecessor is not published")
    matches = []
    for row in DeltaTable(str(path)).to_pyarrow_table().to_pylist():
        bundle = transport.loads(row["bundle_json"].encode())
        old = bundle["execution"].get("clinic_profile")
        if old and old["clinic_id"] == manifest["clinic_id"] and old["local_patient_id"] == manifest["local_patient_id"] \
                and old["revision"] == 1 and old["export_sha256"] == manifest["previous_export_sha256"] \
                and bundle["participant_id"] == manifest["participant_id"]:
            prototype.read_bundle(root, row["bundle_id"])
            matches.append(row)
    require(bool(matches), "Correction does not reference an explicitly published source predecessor")


def ingest_batch(manifests: list[Path] | None, *, mapping_path: Path, plan_path: Path, raw_root: Path,
                 metadata_zip: Path, output: Path, report_path: Path,
                 exports_root: Path | None = None, revision: int = 1) -> dict:
    import pyarrow as pa
    from deltalake import DeltaTable
    from deltalake.exceptions import DeltaError

    output = output.resolve()
    require(output.is_dir(), "Use an existing lakehouse root; this command does not initialize a second lakehouse")
    require(not report_path.resolve().is_relative_to(output)
            and not report_path.resolve().is_relative_to(raw_root.resolve()), "Report must be outside real lakehouse/raw data")
    require(manifests is None or bool(manifests)
            and len(set(p.resolve() for p in manifests)) == len(manifests), "Empty/duplicate clinic batch")
    require(report_path.resolve() not in {p.resolve() for p in
            [mapping_path, plan_path, metadata_zip, *(manifests or [])]}, "Report would overwrite a source input")
    batch_id, now = str(uuid4()), datetime.now(timezone.utc).isoformat()
    mapping_payload = transport.read_bytes(mapping_path)
    mapping_hash, code_hash = digest(mapping_payload), adapter_fingerprint()
    schemas, prepared, audits = audit_schemas(), [], []
    report = {"profile": PROFILE, "batch_id": batch_id, "status": "preflight", "publications": [], "validation": []}
    with prototype.writer_lock(output):
        try:
            config = mapping_config(mapping_payload)
            plan_payload = transport.read_bytes(plan_path)
            seeds = load_seeds(plan_payload, raw_root, config)
            require(metadata_zip.stat().st_size <= 32_000_000, "Metadata ZIP exceeds existing prototype limit")
            archive = metadata_zip.read_bytes()
            require(len(archive) <= 32_000_000, "Metadata ZIP exceeds existing prototype limit")
            mappings = identity_rows(config, mapping_hash, batch_id, now)
            if manifests is None:
                require(exports_root is not None and revision in (1, 2), "Choose an explicit exports root/revision")
                manifests = [
                    exports_root / a["clinic_id"] / a["local_patient_id"] / f"r{revision:04d}" / "manifest.json"
                    for a in config["identities"] if revision == 1
                    or (a["clinic_id"], a["local_patient_id"]) == ("B", "B-001")]
            if exports_root is not None:
                require(all(p.resolve().is_relative_to(exports_root.resolve()) for p in manifests),
                        "Manifest leaves isolated exports root")
            path = output / "silver" / "clinic_identity_mappings"
            if DeltaTable.is_deltatable(str(path)):
                require(all(r["mapping_sha256"] == mapping_hash for r in stored_rows(output, path.name)
                            if r["mapping_version"] == config["mapping_version"]),
                        "Existing immutable mapping version has different content; use a new mapping version")
        except (ValueError, KeyError, TypeError, OSError, ET.ParseError) as exc:
            prototype.bronze(output, {"clinic_mapping.json": mapping_payload})
            values = dict(mapping_sha256=mapping_hash, adapter_sha256=code_hash, status="rejected",
                          issues_json=canonical([{"field": "mapping/seed", "raw_value": None, "reason": str(exc)}]),
                          **{k: None for k in schemas["clinic_validation_results"].names
                             if k not in {"validation_id", "mapping_sha256", "adapter_sha256", "status",
                                          "issues_json", "batch_id", "ingested_at"}})
            audit = revision_row(values, "validation_id", batch_id, now)
            prototype.append_revisions(output / "silver" / "clinic_validation_results", [audit],
                                       schemas["clinic_validation_results"], "validation_id")
            report.update(status="rejected", validation=[content(audit, "validation_id")])
            atomic_json(report_path, report)
            raise BatchRejected(report) from exc
        mapping_index = {(r["clinic_id"], r["local_patient_id"]): r for r in mappings}
        seen = set()
        for path in manifests:
            sources = {"clinic_mapping.json": mapping_payload}
            values = dict(mapping_sha256=mapping_hash, mapping_version=config["mapping_version"],
                          adapter_sha256=code_hash, clinic_id=None, local_patient_id=None, participant_id=None,
                          revision=None, manifest_sha256=None, export_sha256=None, identity_mapping_id=None)
            try:
                manifest_payload = transport.read_bytes(path)
                sources["clinic_manifest.json"] = manifest_payload
                values["manifest_sha256"] = digest(manifest_payload)
                manifest = transport.loads(manifest_payload)
                require(isinstance(manifest, dict), "Clinic manifest must be an object")
                require(manifest.get("filename") in ("feed.ndjson", "feed.csv", "feed.xml"), "Unsafe/unmapped clinic filename")
                feed_path = path.parent / manifest["filename"]
                require(feed_path.resolve().is_relative_to(path.parent.resolve()), "Clinic feed symlink leaves export directory")
                payload = transport.read_bytes(feed_path)
                sources[manifest["filename"]] = payload
                values["export_sha256"] = digest(payload)
                require(set(manifest) == MANIFEST_KEYS and manifest["format"] == PROFILE
                        and manifest["is_synthetic"] is True, "Unsupported clinic manifest")
                key = (manifest["clinic_id"], manifest["local_patient_id"])
                if key not in mapping_index:
                    raise InvalidCell("clinic/local_patient_id", key, "Unmapped clinic/local patient identity")
                require(key not in seen, "Duplicate patient/clinic export in submitted batch")
                seen.add(key)
                mapped = mapping_index[key]
                require(manifest["revision"] in (1, 2) and type(manifest["revision"]) is int,
                        "Unsupported clinic source revision")
                values.update({k: manifest[k] for k in ("clinic_id", "local_patient_id", "revision")})
                values.update(participant_id=mapped["participant_id"], identity_mapping_id=mapped["mapping_id"])
                seed = seeds[mapped["participant_id"]]
                clinic = config["clinics"][manifest["clinic_id"]]
                require(manifest["filename"] == f"feed.{clinic['encoding']}"
                        and manifest["export_sha256"] == digest(payload)
                        and manifest["mapping_version"] == config["mapping_version"]
                        and manifest["mapping_sha256"] == mapping_hash, "Clinic payload/mapping hash or format mismatch")
                require(all(manifest[k] == seed["patient"][k] for k in ("participant_id", "case_id", "file_id"))
                        and manifest["seed_sha256"] == digest(seed["payload"]), "Clinic upstream identity/hash mismatch")
                checksum(manifest["generator_sha256"], "generator fingerprint")
                if manifest["previous_export_sha256"] is not None:
                    checksum(manifest["previous_export_sha256"], "correction predecessor")
                predecessor_exists(output, manifest)
                person, facts = normalize(transport.decode(payload, clinic["encoding"]), manifest, config, seed)
                values.update(status="valid", issues_json=canonical([
                    {"field": f, "raw_value": None, "reason": "synthetic_export_omission"} for f in manifest["omissions"]]))
                audit = revision_row(values, "validation_id", batch_id, now)
                profile = {k: manifest[k] for k in MANIFEST_KEYS & PROFILE_KEYS}
                profile.update(manifest_sha256=digest(manifest_payload), identity_mapping_id=mapped["mapping_id"],
                               validation_id=audit["validation_id"], adapter_sha256=code_hash)
                validate_profile(profile)
                sources.update({"clinical.xml": seed["payload"], "seed_plan.json": plan_payload, "metadata.zip": archive})
                inputs = dict(participant_id=mapped["participant_id"], participant=person, clinical=facts,
                              clinical_source=manifest["filename"], clinical_manifest=manifest,
                              clinic_profile=profile, sources=sources, ct_references=[], annotations=[],
                              export={"SOURCE_INVENTORY.json": [], "imaging_metadata.csv": []})
                prepared.append(inputs)
            except (ValueError, KeyError, TypeError, OSError, ET.ParseError) as exc:
                issue = exc.issue if isinstance(exc, InvalidCell) else {"field": "export", "raw_value": None,
                                                                        "reason": str(exc)}
                values.update(status="rejected", issues_json=canonical([dict(issue, location=path.name)]))
                audit = revision_row(values, "validation_id", batch_id, now)
            prototype.bronze(output, sources)
            audits.append(audit)
        distinct_audits = {row["validation_id"]: row for row in audits}
        prototype.append_revisions(output / "silver" / "clinic_validation_results", list(distinct_audits.values()),
                                   schemas["clinic_validation_results"], "validation_id")
        report["validation"] = [dict(validation_id=r["validation_id"], **content(r, "validation_id")) for r in audits]
        if any(r["status"] == "rejected" for r in audits):
            report["status"] = "rejected"
            atomic_json(report_path, report)
            raise BatchRejected(report)
        prototype.append_revisions(output / "silver" / "clinic_identity_mappings", mappings,
                                   schemas["clinic_identity_mappings"], "mapping_id")
    report["status"] = "publishing"
    atomic_json(report_path, report)
    try:
        for inputs in prepared:
            result = prototype.publish_inputs(inputs, output)
            report["publications"].append(dict(clinic_id=inputs["clinic_profile"]["clinic_id"],
                local_patient_id=inputs["clinic_profile"]["local_patient_id"], participant_id=inputs["participant_id"],
                revision=inputs["clinic_profile"]["revision"], **result))
            atomic_json(report_path, report)
    except (ValueError, OSError, DeltaError, pa.ArrowException) as exc:
        report.update(status="failed", error=str(exc))
        atomic_json(report_path, report)
        raise
    report["status"] = "published"
    atomic_json(report_path, report)
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "correct", "ingest"))
    for name in ("mapping", "seed-plan", "raw-root", "exports-root", "lakehouse-root"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--metadata-zip", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--manifest", type=Path, action="append")
    parser.add_argument("--revision", type=int, choices=(1, 2), default=1)
    args = parser.parse_args(argv)
    try:
        import pyarrow as pa
        from deltalake.exceptions import DeltaError

        output, exports = args.lakehouse_root.resolve(), args.exports_root.resolve()
        require(output.is_dir() and not exports.is_relative_to(output) and not output.is_relative_to(exports),
                "Use the existing lakehouse and an isolated, non-overlapping exports root")
        if args.action in ("export", "correct"):
            paths = export_batch(args.mapping, args.seed_plan, args.raw_root, exports, args.action == "correct")
            print(canonical({"status": "exported", "is_synthetic": True, "manifests": [str(p) for p in paths]}))
            return
        require(args.metadata_zip is not None and args.report is not None, "Ingest requires --metadata-zip and --report")
        report = ingest_batch(args.manifest, mapping_path=args.mapping, plan_path=args.seed_plan, raw_root=args.raw_root,
                              metadata_zip=args.metadata_zip, output=output, report_path=args.report,
                              exports_root=exports, revision=args.revision)
    except (ImportError, ValueError, KeyError, TypeError, OSError, ET.ParseError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    except (DeltaError, pa.ArrowException) as exc:
        parser.exit(1, f"ERROR: Clinic storage publication failed: {exc}. Check the report before replay.\n")
    print(canonical(report))


if __name__ == "__main__":
    main()
