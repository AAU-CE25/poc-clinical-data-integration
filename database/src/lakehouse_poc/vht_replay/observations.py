"""Frozen LUAD source normalization and explicitly synthetic fixture delivery."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
import csv
import hashlib
import io
import re
import tarfile

from .identity import SCHEMA_VERSION, digest

LUAD = "TCGA-LUAD"
FIXTURE_COHORT = "synthetic-luad"
FIELD = "tumor_status"
TIME_ORIGIN = "recorded_diagnosis"
MAPPING_VERSION = "luad-tsv@1"
ARCHIVE_NAME = "clinical.project-tcga-luad.2026-10-02.tar.gz"
ARCHIVE_SHA256 = "77ad2b8589525f99e1a60462931f940dcc24d6a0843c83a81f65c686265bac01"
CASE = "cases.submitter_id"
FOLLOW_UP = "follow_ups.follow_up_id"
DAY = "follow_ups.days_to_follow_up"
VALUE = "follow_ups.disease_response"
MISSING = {"", "--", "'--", "unknown", "not reported", "not available", "not applicable",
           "[unknown]", "[not reported]", "[not available]", "[not applicable]"}


class Label(StrEnum):
    TUMOR_FREE = "tumor_free"
    WITH_TUMOR = "with_tumor"


class ValueStatus(StrEnum):
    KNOWN = "known"
    MISSING = "missing"
    INCOMPATIBLE = "incompatible"


class DayStatus(StrEnum):
    DATED = "dated"
    MISSING = "missing"
    INVALID = "invalid"
    NEGATIVE = "negative"


class Clock(StrEnum):
    RECORDED = "recorded_event_order"
    SIMULATED = "simulated_arrival"


LABELS = {"TF-Tumor Free": Label.TUMOR_FREE, "WT-With Tumor": Label.WITH_TUMOR}


@dataclass(frozen=True, order=True)
class PatientKey:
    cohort_id: str
    patient_id: str


@dataclass(frozen=True)
class SourceRef:
    archive_sha256: str | None
    member: str
    row: int
    follow_up_id: str | None


@dataclass(frozen=True)
class Observation:
    patient_key: PatientKey
    observation_id: str
    field: str
    normalized_value: Label | None
    value_status: ValueStatus
    raw_value: str
    day: int | None
    raw_day: str
    day_status: DayStatus
    time_origin: str
    source_ref: SourceRef


def normalize_observation(patient_key, source_ref, raw_day, raw_value, occurrence=1):
    """Keep physical provenance while giving equal source rows distinct identities."""
    day_text = raw_day.strip()
    day = None
    if day_text.casefold() in MISSING:
        day_status = DayStatus.MISSING
    elif not re.fullmatch(r"[+-]?[0-9]+", day_text):
        day_status = DayStatus.INVALID
    elif int(day_text) < 0:
        day_status = DayStatus.NEGATIVE
    else:
        day, day_status = int(day_text), DayStatus.DATED

    value = raw_value.strip()
    label = LABELS.get(value)
    if label is not None:
        value_status = ValueStatus.KNOWN
    elif value.casefold() in MISSING:
        value_status = ValueStatus.MISSING
    else:
        value_status = ValueStatus.INCOMPATIBLE
    observation_id = digest({
        "mapping_version": MAPPING_VERSION, "patient_key": asdict(patient_key),
        "member": source_ref.member, "follow_up_id": source_ref.follow_up_id,
        "raw_day": raw_day, "raw_value": raw_value, "occurrence": occurrence,
    })
    return Observation(patient_key, observation_id, FIELD, label, value_status, raw_value,
                       day, raw_day, day_status, TIME_ORIGIN, source_ref)


@dataclass(frozen=True)
class Delivery:
    delivery_id: str
    sequence: int
    action: str
    observation: Observation
    supersedes_id: str | None = None


def _apply_delivery(active, delivery):
    observation = delivery.observation
    if delivery.action == "correct":
        previous = active.get(delivery.supersedes_id)
        if previous is None or previous.field != observation.field:
            raise ValueError("Correction must target active evidence for the same patient and field.")
        del active[delivery.supersedes_id]
    active[observation.observation_id] = observation


def _validated_deliveries(patient_key, deliveries):
    active, by_id, observation_ids = {}, {}, set()
    last_sequence = 0
    for delivery in deliveries:
        prior = by_id.get(delivery.delivery_id)
        if prior is not None:
            if prior != delivery:
                raise ValueError("Delivery ID was reused with a different payload.")
            continue
        observation = delivery.observation
        if (not delivery.delivery_id or type(delivery.sequence) is not int
                or delivery.sequence <= last_sequence):
            raise ValueError("Unique deliveries require a strictly increasing positive sequence.")
        if observation.patient_key != patient_key or observation.observation_id in observation_ids:
            raise ValueError("Delivery has a different patient or a reused observation ID.")
        if delivery.action not in {"add", "correct"} or (delivery.action == "add" and delivery.supersedes_id):
            raise ValueError("Invalid fixture delivery action.")
        _apply_delivery(active, delivery)
        by_id[delivery.delivery_id] = delivery
        observation_ids.add(observation.observation_id)
        last_sequence = delivery.sequence
    return tuple(by_id.values())


@dataclass(frozen=True)
class PatientHistory:
    patient_key: PatientKey
    source_digest: str = ""
    observations: tuple[Observation, ...] = ()
    deliveries: tuple[Delivery, ...] = ()

    def __post_init__(self):
        if self.patient_key.cohort_id == FIXTURE_COHORT:
            if self.observations:
                raise ValueError("Synthetic evidence must be supplied as deliveries.")
            object.__setattr__(self, "deliveries", _validated_deliveries(self.patient_key, self.deliveries))
            object.__setattr__(self, "source_digest", self.revision)
        elif self.deliveries:
            raise ValueError("Deliveries require a synthetic patient namespace.")
        if any(obs.patient_key != self.patient_key for obs in self.observations):
            raise ValueError("History contains evidence for another patient.")
        if len({obs.observation_id for obs in self.observations}) != len(self.observations):
            raise ValueError("History contains duplicate observation IDs.")
        if self.clock == Clock.RECORDED and (not self.source_digest or any(
                obs.source_ref.archive_sha256 != self.source_digest for obs in self.observations)):
            raise ValueError("Recorded evidence must match the pinned archive digest.")

    @property
    def clock(self):
        return Clock.SIMULATED if self.patient_key.cohort_id == FIXTURE_COHORT else Clock.RECORDED

    @property
    def revision(self):
        # Source locations can change when other patients' rows move. Keep the
        # patient revision independent and pin the extract separately.
        payload = {"patient_key": asdict(self.patient_key), "mapping_version": MAPPING_VERSION}
        if self.clock == Clock.SIMULATED:
            payload["deliveries"] = [asdict(delivery) for delivery in self.deliveries]
        else:
            rows = []
            for observation in sorted(self.observations, key=lambda row: row.observation_id):
                row = asdict(observation)
                row.pop("source_ref")
                rows.append(row)
            payload["observations"] = rows
        return digest(payload)

    def visible_observations(self, arrival_cutoff):
        if self.clock == Clock.RECORDED:
            if arrival_cutoff is not None:
                raise ValueError("Recorded event order has no arrival cutoff.")
            return self.observations
        if type(arrival_cutoff) is not int or arrival_cutoff < 0:
            raise ValueError("Synthetic replay requires a nonnegative arrival cutoff.")
        active = {}
        for delivery in self.deliveries:
            if delivery.sequence > arrival_cutoff:
                break
            _apply_delivery(active, delivery)
        return tuple(active.values())


@dataclass(frozen=True)
class QuarantinedRow:
    row: int
    patient_id: str
    follow_up_id: str
    raw_day: str
    raw_value: str


@dataclass(frozen=True)
class LuadImport:
    archive_sha256: str
    histories: dict[str, PatientHistory]
    quarantined: tuple[QuarantinedRow, ...]

    def manifest(self):
        return {
            "schema_version": SCHEMA_VERSION, "dataset_id": LUAD,
            "archive_sha256": self.archive_sha256, "mapping_version": MAPPING_VERSION,
            "patients": [{"patient_key": asdict(history.patient_key), "patient_revision": history.revision}
                         for _, history in sorted(self.histories.items())],
            "quarantined_rows": len(self.quarantined),
        }


def _table(archive, member, required):
    with io.TextIOWrapper(archive.extractfile(member), encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t", strict=True)
        columns = next(reader, [])
        if not required.issubset(columns) or len(columns) != len(set(columns)):
            raise ValueError(f"Invalid or missing column in {member}.")
        while True:
            row_number = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            if not cells:
                continue
            if len(cells) != len(columns):
                raise ValueError(f"Malformed TSV row in {member} at line {row_number}.")
            yield row_number, dict(zip(columns, cells))


def _patient_id(value):
    return value.strip() if re.fullmatch(r"TCGA-[A-Z0-9]{2}-[A-Z0-9]{4}", value.strip()) else ""


def load_luad_archive(path: Path, *, expected_sha256=ARCHIVE_SHA256):
    """Read only the specified TSV members from a single verified archive snapshot."""
    payload = Path(path).read_bytes()
    archive_sha256 = hashlib.sha256(payload).hexdigest()
    if archive_sha256 != expected_sha256:
        raise ValueError("LUAD archive SHA-256 does not match the pinned source.")
    member = "follow_up.tsv"
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        roster = {_patient_id(row[CASE]) for _, row in _table(archive, "clinical.tsv", {CASE})}
        if not roster or "" in roster:
            raise ValueError("Invalid patient linkage in clinical.tsv roster.")
        grouped, quarantined, occurrences = defaultdict(list), [], Counter()
        for row_number, row in _table(archive, member, {CASE, FOLLOW_UP, DAY, VALUE}):
            patient_id = _patient_id(row[CASE])
            if patient_id not in roster:
                quarantined.append(QuarantinedRow(row_number, row[CASE], row[FOLLOW_UP], row[DAY], row[VALUE]))
                continue
            follow_up_id = row[FOLLOW_UP].strip()
            if follow_up_id.casefold() in MISSING:
                follow_up_id = None
            fingerprint = (patient_id, follow_up_id, row[DAY], row[VALUE])
            occurrences[fingerprint] += 1
            source_ref = SourceRef(archive_sha256, member, row_number, follow_up_id)
            grouped[patient_id].append(normalize_observation(
                PatientKey(LUAD, patient_id), source_ref, row[DAY], row[VALUE], occurrences[fingerprint],
            ))
    histories = {pid: PatientHistory(PatientKey(LUAD, pid), archive_sha256, tuple(grouped[pid]))
                 for pid in sorted(roster)}
    return LuadImport(archive_sha256, histories, tuple(quarantined))


def synthetic_history():
    """One fixed, invented delivery stream for controlled replay and corrections."""
    patient = PatientKey(FIXTURE_COHORT, "SYNTHETIC-01")

    def row(sequence, day, value):
        ref = SourceRef(None, "synthetic-replay@1", sequence, f"fixture-row-{sequence}")
        return normalize_observation(patient, ref, str(day), value)

    target = row(3, 20, "WT-With Tumor")
    duplicate = Delivery("fixture-6", 6, "add", row(6, 25, "WT-With Tumor"))
    deliveries = (
        Delivery("fixture-1", 1, "add", row(1, 10, "TF-Tumor Free")),
        Delivery("fixture-2", 2, "add", row(2, 5, "WT-With Tumor")),
        Delivery("fixture-3", 3, "add", target),
        Delivery("fixture-4", 4, "correct", row(4, 20, "TF-Tumor Free"), target.observation_id),
        Delivery("fixture-5", 5, "add", row(5, 25, "TF-Tumor Free")),
        duplicate, duplicate,
    )
    return PatientHistory(patient, deliveries=deliveries)
