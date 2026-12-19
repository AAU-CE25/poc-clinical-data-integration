"""Versioned engineering inputs for E4, using the unmodified recorded-event kernel.

Only the 1x *base* is an original clinical extract. The coordinator's LUAD
namespace selects recorded-event semantics; it does not imply that generated
records are clinical data. Generated imports pin the hash of a canonical JSON
source, never the hash of the clinical archive. Keep all runs in isolated roots.
"""

from dataclasses import asdict, replace
from pathlib import Path
import random

from lakehouse_poc.vht_replay.cohort import CohortInput
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import (
    ARCHIVE_NAME, ARCHIVE_SHA256, LUAD, Label, LuadImport, PatientHistory,
    PatientKey, SourceRef, load_luad_archive, normalize_observation,
)

ARCHIVE = Path(__file__).resolve().parents[2] / "ML/survival_demo/data/raw" / ARCHIVE_NAME
RECIPE = "e4-recorded-rekey-append@1"
ROSTER = 585
EVENTS = 2703
CHANGE_DAY = 180


def _validate(inputs):
    seen = set()
    for history in inputs.histories:
        if history.deliveries or history.source_digest != inputs.luad_import.archive_sha256:
            raise ValueError("E4 requires recorded histories bound to one source.")
        for obs in history.observations:
            if obs.patient_key != history.patient_key or obs.observation_id in seen:
                raise ValueError("Non-unique or misbound E4 observation.")
            seen.add(obs.observation_id)
    return len(seen)


def _engineered(parent, records, kind):
    # Hash patient keys and every source row *before* attaching the enclosing
    # source digest. Including even empty patients prevents roster collisions.
    # A row is [member, row, follow-up ID, raw day, raw label]. Original
    # normalized observations are kept when only their source locator changes.
    source_id = digest({
        "recipe": RECIPE, "kind": kind, "parent_source_sha256": parent,
        "roster": [
            [key.patient_id, [[o.source_ref.member, o.source_ref.row, o.source_ref.follow_up_id,
                               o.raw_day, o.raw_value] for o in rows]]
            for key, rows in records
        ],
    })
    histories = {}
    for key, rows in records:
        rebound = tuple(replace(o, source_ref=replace(o.source_ref, archive_sha256=source_id)) for o in rows)
        if key.patient_id in histories:
            raise ValueError("Rekeying caused a patient collision.")
        histories[key.patient_id] = PatientHistory(key, source_id, rebound)
    return CohortInput.from_luad(LuadImport(source_id, histories, ()))


def build_base(multiplier: int, archive: Path | None = None) -> CohortInput:
    """Build the frozen 1x import or ten individually rekeyed copies of it."""
    if type(multiplier) is not int or multiplier not in (1, 10):
        raise ValueError("E4 supports the pinned 1x and 10x workloads.")
    native = CohortInput.from_luad(load_luad_archive(archive if archive is not None else ARCHIVE))
    if (len(native.histories) != ROSTER or _validate(native) != EVENTS
            or native.luad_import.quarantined):
        raise ValueError("The frozen roster, event count or quarantine inventory changed.")
    if multiplier == 1:
        return native

    records = []
    for copy in range(1, multiplier + 1):
        for ordinal, history in enumerate(native.histories, 1):
            key = PatientKey(LUAD, f"E4-{copy:02d}-{ordinal:04d}")
            rows = []
            for o in history.observations:
                # The physical TSV row disambiguates repeated/missing follow-up IDs.
                ref = SourceRef(None, f"e4-copy-{copy:02d}/follow_up.tsv", o.source_ref.row,
                                f"E4-{copy:02d}-row-{o.source_ref.row}")
                rows.append(normalize_observation(key, ref, o.raw_day, o.raw_value))
            records.append((key, rows))
    base = _engineered(ARCHIVE_SHA256, records, "replica")
    if len(base.histories) != multiplier * ROSTER or _validate(base) != multiplier * EVENTS:
        raise ValueError("Replication changed the expected roster or observation count.")
    return base


def _addition(history, ordinal):
    # Tie-break on observation ID, without resolving conflicts in the kernel.
    candidates = (o for o in history.observations if o.normalized_value is not None
                  and o.day is not None and o.day <= CHANGE_DAY)
    last = max(candidates, key=lambda o: (o.day, o.observation_id), default=None)
    value = "TF-Tumor Free" if last and last.normalized_value == Label.WITH_TUMOR else "WT-With Tumor"
    ref = SourceRef(None, "e4-engineered-update@1", ordinal, f"E4-update-{ordinal:05d}")
    return normalize_observation(history.patient_key, ref, str(CHANGE_DAY), value)


def _size(inputs):
    # Byte-for-byte equivalent to canonical_json([asdict(h) ...]).encode("utf-8"),
    # counted one patient at a time to limit peak memory for the 10x roster.
    items = sum(len(canonical_json(asdict(h)).encode("utf-8")) for h in inputs.histories)
    return 2 + max(0, len(inputs.histories) - 1) + items


def build_target(base: CohortInput, change_percent: int, seed: int = 5420) -> tuple[CohortInput, dict]:
    """Return one deterministic target and a JSON-serializable workload manifest."""
    if type(change_percent) is not int or change_percent not in (1, 10, 100) or type(seed) is not int:
        raise ValueError("Use 1, 10 or 100 percent and an integer seed.")
    n = len(base.histories)
    if n not in (ROSTER, 10 * ROSTER) or base.cohort_id != LUAD:
        raise ValueError("Expected a complete E4 base roster.")
    multiplier = n // ROSTER
    source_id = base.luad_import.archive_sha256
    base_events = _validate(base)
    if ((multiplier == 1) != (source_id == ARCHIVE_SHA256) or base_events != EVENTS * multiplier
            or base.luad_import.quarantined):
        raise ValueError("Expected an unmodified E4 base, not an earlier target.")
    permutation = sorted(h.patient_key.patient_id for h in base.histories)
    random.Random(seed).shuffle(permutation)
    count = (n * change_percent + 99) // 100
    affected = set(permutation[:count])
    records = []
    for ordinal, history in enumerate(base.histories, 1):
        rows = history.observations
        if history.patient_key.patient_id in affected:
            rows = (*rows, _addition(history, ordinal))
        records.append((history.patient_key, rows))
    target = _engineered(source_id, records, "target")
    target_events = _validate(target)
    before, after = base.manifest(), target.manifest()
    revised = set()
    for old, new in zip(before["patients"], after["patients"], strict=True):
        if old["patient_key"] != new["patient_key"]:
            raise ValueError("E4 target roster differs from its parent.")
        if old["patient_revision"] != new["patient_revision"]:
            revised.add(new["patient_key"]["patient_id"])
    if revised != affected or len(revised) != count or target_events != base_events + count:
        raise ValueError("E4 revision or event counts differ from the selected patient set.")
    return target, {
        "schema_version": 1, "recipe": RECIPE, "multiplier": multiplier,
        "base_kind": "frozen_luad" if multiplier == 1 else "synthetic_engineering_replicas",
        "target_kind": "synthetic_engineering_revision", "clinical_archive_sha256": ARCHIVE_SHA256,
        "base_source_id": source_id, "target_source_id": target.luad_import.archive_sha256,
        "source_id_definition": "Original archive SHA-256 for native base; otherwise SHA-256 of canonical "
                                "JSON containing recipe, kind, parent source ID and patient/source rows.",
        "base_manifest_digest": digest(before), "target_manifest_digest": digest(after),
        "patient_count": n, "base_observations": base_events, "target_observations": target_events,
        "base_bytes": _size(base), "target_bytes": _size(target),
        "bytes_definition": "UTF-8 canonical JSON array of normalized patient histories, excluding envelopes.",
        "seed": seed, "change_percent": change_percent, "changed_count": count,
        "affected_ids": sorted(affected), "permutation_digest": digest(permutation),
        "selection": "Sort patient IDs; random.Random(seed).shuffle; take first ceil(N * percent / 100).",
        "replication": "Copy index and sorted one-based roster ordinal rekey patients; copy and source "
                       "row rekey follow-ups. Preserve raw days, labels, multiplicities and empty histories.",
        "change": "Append one engineered day-180 observation per selected patient. Invert the last "
                  "known label at or before day 180 (maximum day, then observation ID); use With Tumor "
                  "if none. Preserve all earlier rows and leave same-day conflicts to the normal kernel.",
        "clock": "recorded_event_order", "simulated_deliveries_or_corrections": False,
    }


def validate_result_references(inputs: CohortInput, results: dict) -> None:
    """Check all supporting/target references on an E4 full replay outside the timer."""
    histories = {h.patient_key.patient_id: h for h in inputs.histories}
    for patient in results["patients"]:
        h = histories.pop(patient["patient_key"]["patient_id"], None)
        if h is None or patient["patient_key"] != asdict(h.patient_key):
            raise ValueError("Unknown or duplicate patient in E4 results.")
        by_id = {o.observation_id: o for o in h.observations}
        for row in patient["rows"]:
            cutoff = row["cutoff_day"]
            visible = {key for key, o in by_id.items() if o.day is not None and o.day <= cutoff}
            if sorted(visible) != sorted(row["observation_ids"]):
                raise ValueError("Visible observations differ from the patient's dated prefix.")
            for field in ("supporting_ids", "missing_ids", "incompatible_ids"):
                refs = row[field]
                if len(refs) != len(set(refs)) or not set(refs) <= visible:
                    raise ValueError(f"Unknown, future or duplicate {field}.")
            if row["forecast"] and sorted(row["forecast"]["input_observation_ids"]) != sorted(row["supporting_ids"]):
                raise ValueError("Forecast inputs differ from their supporting evidence.")
            if row["comparison"]:
                comparison = row["comparison"]
                day = comparison["target_day"]
                refs = comparison["target_observation_ids"]
                if ((day is None) != (not refs) or (day is not None and day <= cutoff)
                        or len(set(refs)) != len(refs)
                        or any(ref not in by_id or by_id[ref].day != day for ref in refs)):
                    raise ValueError("Invalid E4 comparison target references.")
    if histories:
        raise ValueError("Incomplete E4 patient roster.")
