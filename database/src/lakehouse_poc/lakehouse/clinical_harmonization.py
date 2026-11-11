"""Manual clinic batches; compatibility entry point for imports and CLI."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import xml.etree.ElementTree as ET

from ..extractors import clinic_feeds as transport
from . import prototype
from .clinics.audit import (
    AUDIT_TABLES, PROFILE_KEYS, audit_schemas, content, identity_rows, predecessor_exists,
    revision_row, source_bytes, stored_rows, validate_profile, validated_revision,
)
from .clinics.exports import (
    adapter_fingerprint, export_batch, export_records, fingerprint, immutable_file,
)
from .clinics.source import (
    FIELDS, MANIFEST_KEYS, PATIENTS, PROFILE, InvalidCell, load_seeds, mapping_config,
    normalize, omission_fields, seed_projection,
)
from .full_cohort import atomic_json
from .pilot_inputs import canonical, checksum, digest, identity, require


class BatchRejected(ValueError):
    def __init__(self, report):
        super().__init__("Clinic batch rejected; no clinical rows or Gold publications written. See validation report.")
        self.report = report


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
        validation_path = output / "silver" / "clinic_validation_results"
        previous_validations = stored_rows(output, validation_path.name) if DeltaTable.is_deltatable(
            str(validation_path)) else []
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
            audit = validated_revision(values, previous_validations, batch_id, now)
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
                audit = validated_revision(values, previous_validations, batch_id, now)
                profile = {k: manifest[k] for k in MANIFEST_KEYS & PROFILE_KEYS}
                profile.update(manifest_sha256=digest(manifest_payload), identity_mapping_id=mapped["mapping_id"],
                               validation_id=audit["validation_id"], adapter_sha256=audit["adapter_sha256"])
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
                audit = validated_revision(values, previous_validations, batch_id, now)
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
