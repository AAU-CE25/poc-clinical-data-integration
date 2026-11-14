"""Append-only identity/validation evidence and published-source checks."""
from __future__ import annotations

from pathlib import Path

from ...extractors import clinic_feeds as transport
from .. import prototype
from ..pilot_inputs import canonical, checksum, digest, identity, require
from .source import MANIFEST_KEYS, PROFILE, mapping_config


PROFILE_KEYS = {
    "format", "is_synthetic", "clinic_id", "local_patient_id", "local_diagnosis_id", "revision",
    "previous_export_sha256", "export_sha256", "manifest_sha256", "mapping_version", "mapping_sha256",
    "identity_mapping_id", "validation_id", "seed_sha256", "generator_sha256", "adapter_sha256",
}


AUDIT_TABLES = ("clinic_identity_mappings", "clinic_validation_results")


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


def validated_revision(values: dict, previous: list[dict], batch_id: str, now: str) -> dict:
    """Keep the original validation pin for identical inputs after a code-only refactor."""
    matches = [
        row for row in previous
        if all(row.get(field) == value for field, value in values.items()
               if field != "adapter_sha256")
    ]
    for row in matches:
        require(identity(content(row, "validation_id")) == row["validation_id"],
                "Corrupt stored clinic validation result")
    if matches:
        return min(matches, key=lambda row: (row["ingested_at"], row["validation_id"]))
    return revision_row(values, "validation_id", batch_id, now)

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


def predecessor_exists(root: Path, manifest: dict) -> None:
    import duckdb
    from deltalake import DeltaTable

    if manifest["revision"] == 1:
        require(manifest["previous_export_sha256"] is None, "Initial clinic export has a predecessor")
        return
    path = root / "gold" / "patient_bundles"
    require(DeltaTable.is_deltatable(str(path)), "Correction predecessor is not published")
    dt = DeltaTable(str(path))
    ds = dt.to_pyarrow_dataset()
    query = """
        SELECT bundle_id FROM ds
        WHERE participant_id = ?
          AND json_extract_string(bundle_json, '$.execution.clinic_profile.clinic_id') = ?
          AND json_extract_string(bundle_json, '$.execution.clinic_profile.local_patient_id') = ?
          AND CAST(json_extract(bundle_json, '$.execution.clinic_profile.revision') AS BIGINT) = 1
          AND json_extract_string(bundle_json, '$.execution.clinic_profile.export_sha256') = ?
    """
    matches = duckdb.execute(query, [
        manifest["participant_id"],
        manifest["clinic_id"],
        manifest["local_patient_id"],
        manifest["previous_export_sha256"]
    ]).fetchall()
    for (bundle_id,) in matches:
        prototype.read_bundle(root, bundle_id)
    require(bool(matches), "Correction does not reference an explicitly published source predecessor")
