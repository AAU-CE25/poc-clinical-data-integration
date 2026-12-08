"""Pure cutoff projection over versioned patient evidence."""

from collections import defaultdict
from dataclasses import asdict, dataclass

from .identity import SCHEMA_VERSION, digest
from .observations import FIELD, TIME_ORIGIN, Clock, Label, Observation, PatientHistory, PatientKey, ValueStatus

PROJECTOR_VERSION = "recorded-status@1"


@dataclass(frozen=True)
class StateSelector:
    patient_key: PatientKey
    patient_revision: str
    clock_mode: Clock
    event_cutoff_day: int
    arrival_cutoff: int | None = None

    def __post_init__(self):
        if type(self.event_cutoff_day) is not int or self.event_cutoff_day < 0:
            raise ValueError("Clinical cutoff must be a nonnegative integer day.")
        if self.clock_mode == Clock.RECORDED and self.arrival_cutoff is None:
            return
        if self.clock_mode == Clock.SIMULATED and type(self.arrival_cutoff) is int and self.arrival_cutoff >= 0:
            return
        raise ValueError("Arrival cutoff is required only for simulated arrivals.")

    @classmethod
    def for_history(cls, history, day, arrival=None):
        return cls(history.patient_key, history.revision, history.clock, day, arrival)


@dataclass(frozen=True)
class StatusDay:
    day: int
    label: Label | None
    observation_ids: tuple[str, ...]


@dataclass(frozen=True)
class StatusEvidence:
    latest_day: int | None
    candidate_label: Label | None
    contributing_ids: tuple[str, ...]
    age_days: int | None
    conflict: bool
    missing_ids: tuple[str, ...]
    incompatible_ids: tuple[str, ...]


@dataclass(frozen=True)
class PatientState:
    state_id: str
    selector: StateSelector
    source_digest: str
    projector_version: str
    observation_ids: tuple[str, ...]
    observations: tuple[Observation, ...]
    status_days: tuple[StatusDay, ...]
    status_evidence: StatusEvidence


def source_inventory(history, selector):
    """Visible source records without a comparable day, outside the as-of view."""
    return tuple(sorted((obs for obs in _visible(history, selector) if not _is_ordered(obs)),
                        key=lambda obs: obs.observation_id))


def _visible(history, selector):
    if (selector.patient_key != history.patient_key or selector.patient_revision != history.revision
            or selector.clock_mode != history.clock):
        raise ValueError("State selector does not match the patient, revision and clock of the evidence.")
    return history.visible_observations(selector.arrival_cutoff)


def _is_ordered(observation):
    return type(observation.day) is int and observation.day >= 0 and observation.time_origin == TIME_ORIGIN


def project(selector: StateSelector, history: PatientHistory):
    observations = tuple(sorted(
        (obs for obs in _visible(history, selector)
         if _is_ordered(obs) and obs.day <= selector.event_cutoff_day),
        key=lambda obs: (obs.day, obs.observation_id),
    ))
    known, missing, incompatible = defaultdict(list), [], []
    for obs in observations:
        if obs.field != FIELD:
            incompatible.append(obs.observation_id)
        elif obs.value_status == ValueStatus.KNOWN and isinstance(obs.normalized_value, Label):
            known[obs.day].append(obs)
        elif obs.value_status == ValueStatus.MISSING:
            missing.append(obs.observation_id)
        else:
            incompatible.append(obs.observation_id)

    status_days = []
    for day, rows in known.items():
        labels = {row.normalized_value for row in rows}
        status_days.append(StatusDay(day, next(iter(labels)) if len(labels) == 1 else None,
                                     tuple(sorted(row.observation_id for row in rows))))
    latest = status_days[-1] if status_days else None
    status = StatusEvidence(
        latest.day if latest else None, latest.label if latest else None,
        latest.observation_ids if latest else (), selector.event_cutoff_day - latest.day if latest else None,
        latest is not None and latest.label is None, tuple(sorted(missing)), tuple(sorted(incompatible)),
    )
    observation_ids = tuple(sorted(obs.observation_id for obs in observations))
    state_id = digest({
        "schema_version": SCHEMA_VERSION, "selector": asdict(selector), "projector_version": PROJECTOR_VERSION,
        "observation_ids": observation_ids, "status_evidence": asdict(status),
    })
    return PatientState(state_id, selector, history.source_digest, PROJECTOR_VERSION, observation_ids,
                        observations, tuple(status_days), status)
