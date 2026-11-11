"""Immutable synthetic feed exports; independent of Delta publication."""
from __future__ import annotations

from pathlib import Path

from ...extractors import clinic_feeds as transport
from .. import prototype
from ..pilot_inputs import canonical, checksum, digest, identity, require
from .source import PROFILE, load_seeds, mapping_config, omission_fields


def fingerprint(module) -> str:
    require(module.__file__ is not None, f"Missing clinic fingerprint source: {module.__name__}")
    return digest(Path(module.__file__).read_bytes())


def adapter_fingerprint() -> str:
    from .. import clinical_harmonization
    from . import audit, source

    return identity(*[(module.__name__, fingerprint(module)) for module in
                      (clinical_harmonization, source, audit, transport)],
                    ("clinic_exports", digest(Path(__file__).read_bytes())))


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
            if path.exists():
                previous = transport.loads(transport.read_bytes(path))
                require(isinstance(previous, dict) and "generator_sha256" in previous,
                        "Existing clinic manifest has no generator fingerprint")
                checksum(previous["generator_sha256"], "existing generator fingerprint")
                require(previous == dict(manifest, generator_sha256=previous["generator_sha256"]),
                        f"Immutable clinic manifest differs: {path}; use a new revision directory")
                manifest = previous
            immutable_file(path, (canonical(manifest) + "\n").encode())
            paths.append(path)
    return paths
