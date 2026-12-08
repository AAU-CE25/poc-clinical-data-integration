"""Eligibility, deterministic persistence and comparison of issued runs."""

from dataclasses import asdict, dataclass
from enum import StrEnum
from functools import lru_cache
import hashlib
from pathlib import Path

from .identity import SCHEMA_VERSION, digest
from .observations import FIXTURE_COHORT, LUAD, MAPPING_VERSION, TIME_ORIGIN, Clock, Label, PatientKey
from .state import StateSelector, project

MODEL_ID = "recorded_status_persistence"
MODEL_VERSION = 1
INPUT_SCHEMA_VERSION = 1
COMPARISON_RULE_VERSION = "first-usable-later-day@1"
ENDPOINT = "next_usable_dated_recorded_tumor_status"


class Reason(StrEnum):
    ELIGIBLE = "eligible"
    UNSUPPORTED = "unsupported_cohort_or_mode"
    INCOMPATIBLE = "incompatible_required_evidence"
    MISSING = "missing_dated_evidence"
    CONFLICT = "latest_known_day_conflict"
    STALE = "stale_input"


class ComparisonStatus(StrEnum):
    MATCHED = "matched"
    NOT_VISIBLE = "no_later_usable_record_visible"
    NONE_IN_EXTRACT = "no_later_usable_record_in_pinned_extract"


@dataclass(frozen=True)
class EvidencePolicy:
    policy_id: str
    policy_version: int
    max_age_days: int | None

    def __post_init__(self):
        if not self.policy_id or type(self.policy_version) is not int or self.policy_version < 1:
            raise ValueError("An evidence policy requires an ID and positive version.")
        if self.max_age_days is not None and (type(self.max_age_days) is not int or self.max_age_days < 0):
            raise ValueError("Maximum observation age must be a nonnegative integer or null.")

    @property
    def key(self):
        return digest(asdict(self))


NO_AGE_LIMIT = EvidencePolicy("no-age-limit", 1, None)
MAX_180_DAYS = EvidencePolicy("max-180-days", 1, 180)


@dataclass(frozen=True)
class ResolvedInput:
    label: Label
    observed_day: int
    age_days: int
    observation_ids: tuple[str, ...]


@dataclass(frozen=True)
class Eligibility:
    state_id: str
    adapter_id: str
    adapter_version: int
    policy_key: str
    eligible: bool
    primary_reason: Reason
    details: dict
    resolved_inputs: ResolvedInput | None


def resolve(state, policy):
    evidence = state.status_evidence
    selector = state.selector
    supported = (selector.patient_key.cohort_id, selector.clock_mode) in {
        (LUAD, Clock.RECORDED), (FIXTURE_COHORT, Clock.SIMULATED),
    }
    details = {
        "observed_day": evidence.latest_day, "age_days": evidence.age_days, "max_age_days": policy.max_age_days,
        "missing_ids": evidence.missing_ids, "incompatible_ids": evidence.incompatible_ids,
        "conflict_ids": evidence.contributing_ids if evidence.conflict else (),
    }
    inputs = None
    if not supported:
        reason = Reason.UNSUPPORTED
    elif evidence.candidate_label is None and evidence.incompatible_ids:
        reason = Reason.INCOMPATIBLE
    elif evidence.latest_day is None:
        reason = Reason.MISSING
    elif evidence.conflict:
        reason = Reason.CONFLICT
    elif policy.max_age_days is not None and evidence.age_days > policy.max_age_days:
        reason = Reason.STALE
    else:
        reason = Reason.ELIGIBLE
        inputs = ResolvedInput(evidence.candidate_label, evidence.latest_day, evidence.age_days,
                               evidence.contributing_ids)
    return Eligibility(state.state_id, MODEL_ID, MODEL_VERSION, policy.key, inputs is not None, reason, details, inputs)


@dataclass(frozen=True)
class ExecutionRequest:
    schema_version: int
    request_id: str
    patient_key: PatientKey
    state_id: str
    source_digest: str
    model_id: str
    model_version: int
    artifact_digest: str
    input_schema_version: int
    preprocessing_version: str
    policy_key: str
    inputs: ResolvedInput
    input_observation_ids: tuple[str, ...]
    input_fingerprint: str


class ExecutionRejected(ValueError):
    """The active evidence and current adapter cannot execute this request."""


@lru_cache(maxsize=1)
def artifact_digest():
    # Universal-newline reading gives the same code identity on both platforms.
    return hashlib.sha256(Path(__file__).read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def prepare_request(state, policy):
    decision = resolve(state, policy)
    if not decision.eligible:
        raise ExecutionRejected(f"Computation ineligible ({decision.primary_reason}).")
    inputs = decision.resolved_inputs
    fields = {
        "schema_version": SCHEMA_VERSION, "patient_key": state.selector.patient_key,
        "state_id": state.state_id, "source_digest": state.source_digest, "model_id": MODEL_ID,
        "model_version": MODEL_VERSION, "artifact_digest": artifact_digest(),
        "input_schema_version": INPUT_SCHEMA_VERSION, "preprocessing_version": MAPPING_VERSION,
        "policy_key": policy.key, "inputs": inputs, "input_observation_ids": inputs.observation_ids,
        "input_fingerprint": digest(asdict(inputs)),
    }
    request_id = digest({**fields, "patient_key": asdict(fields["patient_key"]), "inputs": asdict(inputs)})
    return ExecutionRequest(request_id=request_id, **fields)


def execute(request, selector, history, policy):
    """Build a canonical run after re-projecting and checking the active request."""
    try:
        state = project(selector, history)
    except ValueError as exc:
        raise ExecutionRejected(str(exc)) from exc
    if request != prepare_request(state, policy):
        raise ExecutionRejected("Request scope, versions or inputs differ from the active eligible state.")
    run_id = digest({"schema_version": SCHEMA_VERSION, "request_id": request.request_id})
    return {
        "schema_version": SCHEMA_VERSION, "run_id": run_id, "request_id": request.request_id,
        "request": asdict(request), "issued_state": asdict(state), "policy": asdict(policy),
        "eligibility": asdict(resolve(state, policy)), "endpoint": ENDPOINT, "output": request.inputs.label,
    }


@dataclass(frozen=True)
class ComparisonSelector:
    state: StateSelector
    full_reviewed_extract: bool = False


def compare(run, history, selection):
    """Compare a frozen run against the first usable later day within explicit scope."""
    selector = selection.state
    if run.get("schema_version") != SCHEMA_VERSION or run.get("endpoint") != ENDPOINT:
        raise ValueError("Unsupported issued run schema or endpoint.")
    issued = run["issued_state"]["selector"]
    if issued["patient_key"] != asdict(selector.patient_key) or issued["clock_mode"] != selector.clock_mode:
        raise ValueError("Comparison must use the issued patient and clock mode.")
    issued_day = issued["event_cutoff_day"]
    if selector.event_cutoff_day < issued_day or (selector.clock_mode == Clock.SIMULATED
                                                 and selector.arrival_cutoff < issued["arrival_cutoff"]):
        raise ValueError("Comparison cutoff precedes issuance.")
    state = project(selector, history)
    if selection.full_reviewed_extract and (selector.clock_mode != Clock.RECORDED
                                            or any(obs.time_origin == TIME_ORIGIN and obs.day is not None
                                                   and obs.day > selector.event_cutoff_day
                                                   for obs in history.observations)):
        raise ValueError("An extract-wide comparison requires review through the last recorded day.")
    skipped_conflicts, target = [], None
    for day in state.status_days:
        if day.day <= issued_day:
            continue
        if day.label is not None:
            target = day
            break
        skipped_conflicts.append(asdict(day))
    if target is not None:
        status = ComparisonStatus.MATCHED
    elif selection.full_reviewed_extract:
        status = ComparisonStatus.NONE_IN_EXTRACT
    else:
        status = ComparisonStatus.NOT_VISIBLE
    target_ids = target.observation_ids if target else ()
    scope = {
        "schema_version": SCHEMA_VERSION, "run_id": run["run_id"],
        "comparison_rule_version": COMPARISON_RULE_VERSION, "evaluation_patient_revision": history.revision,
        "evaluation_selector": asdict(selection), "source_digest": history.source_digest,
    }
    return {
        **scope, "evaluation_id": digest(scope), "status": status,
        "target_day": target.day if target else None, "target_observation_ids": target_ids,
        "target_observations": [asdict(obs) for obs in state.observations if obs.observation_id in target_ids],
        "target_label": target.label if target else None, "gap_days": target.day - issued_day if target else None,
        "agreement": target.label == run["output"] if target else None, "skipped_conflicts": skipped_conflicts,
    }
