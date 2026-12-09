"""Deterministic cohort replay and immutable local generation publication."""

from collections import Counter
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from time import perf_counter

from .execution import (
    COMPARISON_RULE_VERSION, INPUT_SCHEMA_VERSION, MODEL_ID, MODEL_VERSION,
    ComparisonSelector, ComparisonStatus, EvidencePolicy, artifact_digest, compare, execute, prepare_request, resolve,
)
from .identity import SCHEMA_VERSION, digest
from .observations import FIXTURE_COHORT, LUAD, MAPPING_VERSION, TIME_ORIGIN, Clock, LuadImport, PatientHistory
from .records import AnalysisStore, RecordError, _now, _writer_lock
from .state import PROJECTOR_VERSION, StateSelector, project

COHORT_VERSION = "cohort-replay@1"


class Operation(StrEnum):
    PROJECT = "projection_only"
    ISSUE = "issue_forecasts"
    EVALUATE = "issue_and_evaluate"


class CutoffRule(StrEnum):
    FIXED = "fixed_days"
    FIRST_USABLE = "first_usable_day"


def implementation_versions():
    return tuple(sorted({
        "cohort": COHORT_VERSION, "mapping": MAPPING_VERSION, "projector": PROJECTOR_VERSION,
        "adapter": f"{MODEL_ID}@{MODEL_VERSION}", "artifact_digest": artifact_digest(),
        "input_schema": INPUT_SCHEMA_VERSION, "comparison": COMPARISON_RULE_VERSION,
    }.items()))


@dataclass(frozen=True)
class ReplaySpec:
    cohort_filter: str
    cutoffs: tuple[int, ...]
    policies: tuple[EvidencePolicy, ...]
    operation: Operation = Operation.PROJECT
    cutoff_rule: CutoffRule = CutoffRule.FIXED
    arrival_cutoff: int | None = None
    versions: tuple = field(default_factory=implementation_versions)

    def __post_init__(self):
        object.__setattr__(self, "operation", Operation(self.operation))
        object.__setattr__(self, "cutoff_rule", CutoffRule(self.cutoff_rule))
        if self.cohort_filter == FIXTURE_COHORT:
            if type(self.arrival_cutoff) is not int or self.arrival_cutoff < 0:
                raise ValueError("Synthetic cohort replay requires an arrival cutoff.")
        elif self.cohort_filter != LUAD or self.arrival_cutoff is not None:
            raise ValueError("Real cohort replay uses the LUAD roster and recorded event order.")
        if self.cutoff_rule == CutoffRule.FIXED:
            if not self.cutoffs or any(type(day) is not int or day < 0 for day in self.cutoffs):
                raise ValueError("Select one or more nonnegative integer cutoffs.")
        elif self.cutoffs or self.operation != Operation.EVALUATE or self.cohort_filter != LUAD:
            raise ValueError("First usable day is a retrospective LUAD reference arm without common cutoffs.")
        if not self.policies or any(not isinstance(policy, EvidencePolicy) for policy in self.policies):
            raise ValueError("Select one or more versioned evidence policies.")
        object.__setattr__(self, "cutoffs", tuple(sorted(set(self.cutoffs))))
        object.__setattr__(self, "policies", tuple(sorted(set(self.policies), key=lambda policy: policy.key)))

    def payload(self):
        return {"schema_version": SCHEMA_VERSION, "cohort_filter": self.cohort_filter, "cutoffs": list(self.cutoffs),
                "policies": [{**asdict(policy), "policy_key": policy.key} for policy in self.policies],
                "operation": self.operation, "cutoff_rule": self.cutoff_rule, "arrival_cutoff": self.arrival_cutoff,
                "versions": dict(self.versions)}


def _ordered_histories(histories, cohort):
    ordered = tuple(sorted(histories, key=lambda history: history.patient_key))
    keys = [history.patient_key for history in ordered]
    if len(set(keys)) != len(keys) or any(key.cohort_id != cohort for key in keys):
        raise ValueError("Cohort input requires unique patients in the selected cohort.")
    return ordered


@dataclass(frozen=True)
class CohortInput:
    cohort_id: str
    histories: tuple[PatientHistory, ...]
    luad_import: LuadImport | None = None

    def __post_init__(self):
        ordered = _ordered_histories(self.histories, self.cohort_id)
        if self.cohort_id == LUAD:
            if self.luad_import is None or {history.patient_key.patient_id: history for history in ordered} != self.luad_import.histories:
                raise ValueError("Real generations require the complete versioned LUAD import.")
        elif self.cohort_id != FIXTURE_COHORT or self.luad_import is not None:
            raise ValueError("Unsupported cohort input.")
        object.__setattr__(self, "histories", ordered)

    @classmethod
    def from_luad(cls, dataset):
        return cls(LUAD, tuple(dataset.histories.values()), dataset)

    def manifest(self):
        dataset_manifest = self.luad_import.manifest() if self.luad_import else None
        return {"schema_version": SCHEMA_VERSION, "cohort_id": self.cohort_id,
                "dataset_manifest": dataset_manifest, "patients": _patient_revisions(self.histories)}


def _patient_revisions(histories):
    return [{"patient_key": asdict(history.patient_key), "patient_revision": history.revision,
             "source_digest": history.source_digest} for history in histories]


def _latest_day(history, arrival_cutoff):
    return max((obs.day for obs in history.visible_observations(arrival_cutoff)
                if obs.day is not None and obs.day >= 0 and obs.time_origin == TIME_ORIGIN), default=0)


def _result_row(spec, history, state, policy, last_day, *, no_first_day=False):
    decision = resolve(state, policy)
    evidence = state.status_evidence
    row = {
        "policy_key": policy.key, "cutoff_day": None if no_first_day else state.selector.event_cutoff_day,
        "state_id": None if no_first_day else state.state_id, "eligible": decision.eligible,
        "reason": decision.primary_reason, "recorded_label": evidence.candidate_label,
        "evidence_class": "conflict" if evidence.conflict else (evidence.candidate_label or "no_usable_label"),
        "observed_day": evidence.latest_day, "age_days": evidence.age_days,
        "observation_ids": list(state.observation_ids), "supporting_ids": list(evidence.contributing_ids),
        "missing_ids": list(evidence.missing_ids), "incompatible_ids": list(evidence.incompatible_ids),
    }
    if spec.operation == Operation.PROJECT:
        return row
    row["forecast"] = None
    if spec.operation == Operation.EVALUATE:
        row["comparison"] = None
    if decision.eligible and not no_first_day:
        request = prepare_request(state, policy)
        run = execute(request, state.selector, history, policy)
        # Batch forecasts belong to the generation. Archive-specific interactive
        # run IDs and file locations would invalidate otherwise unchanged cases.
        row["forecast"] = {"output": run["output"], "endpoint": run["endpoint"],
                           "input_fingerprint": request.input_fingerprint,
                           "input_observation_ids": list(request.input_observation_ids)}
        if spec.operation == Operation.EVALUATE:
            end_day = max(last_day, state.selector.event_cutoff_day)
            end = StateSelector.for_history(history, end_day, spec.arrival_cutoff)
            comparison = compare(run, history, ComparisonSelector(end, full_reviewed_extract=history.clock == Clock.RECORDED))
            row["comparison"] = {key: comparison[key] for key in ("status", "target_day", "target_label", "gap_days", "agreement")}
            row["comparison"]["target_observation_ids"] = list(comparison["target_observation_ids"])
            row["comparison"]["skipped_conflict_days"] = [day["day"] for day in comparison["skipped_conflicts"]]
            row["comparison"]["evaluation_cutoff_day"] = end_day
    return row


def _replay_patient(spec, history):
    last_day = _latest_day(history, spec.arrival_cutoff) if spec.operation == Operation.EVALUATE else None
    if spec.cutoff_rule == CutoffRule.FIRST_USABLE:
        full = project(StateSelector.for_history(history, last_day), history)
        first = next((day.day for day in full.status_days if day.label is not None), None)
        if first is None:
            states = [full]
        else:
            states = [project(StateSelector.for_history(history, first), history)]
    else:
        first = 0  # Fixed cutoffs always have a scope, even with no evidence.
        states = [project(StateSelector.for_history(history, day, spec.arrival_cutoff), history) for day in spec.cutoffs]
    return {
        "patient_key": asdict(history.patient_key), "patient_revision": history.revision,
        "rows": [_result_row(spec, history, state, policy, last_day, no_first_day=first is None)
                 for state in states for policy in spec.policies],
    }


def replay_batch(spec: ReplaySpec, histories):
    """Pure, order-invariant batch kernel with no Streamlit, storage or transport."""
    if spec.versions != implementation_versions():
        raise ValueError("Replay specification does not match the running implementation.")
    ordered = _ordered_histories(histories, spec.cohort_filter)
    results = [_replay_patient(spec, history) for history in ordered]
    return {
        "schema_version": SCHEMA_VERSION, "specification_digest": digest(spec.payload()),
        "batch_input_digest": digest(_patient_revisions(ordered)), "patient_results": results,
        "output_digest": digest(results),
        "input_observation_count": sum(len(history.observations) + len(history.deliveries) for history in ordered),
        "result_row_count": sum(len(patient["rows"]) for patient in results),
    }


def _patient_id(patient):
    return patient["patient_key"]["patient_id"]


def _validate_results(spec, manifest, patients):
    expected = {_patient_id(patient): patient for patient in manifest["patients"]}
    received = {_patient_id(patient): patient for patient in patients}
    if len(received) != len(patients) or received.keys() != expected.keys():
        raise RecordError("Cohort result does not cover the expected roster exactly once.")
    policy_keys = {policy.key for policy in spec.policies}
    for pid, patient in received.items():
        if any(patient[key] != expected[pid][key] for key in ("patient_key", "patient_revision")):
            raise RecordError("Cohort result has a mismatched patient or revision.")
        rows = patient["rows"]
        if spec.cutoff_rule == CutoffRule.FIXED:
            days = spec.cutoffs
        else:
            days = tuple({row["cutoff_day"] for row in rows})
            if len(days) != 1:
                raise RecordError("First usable day must have a single patient-specific scope.")
        scopes = {(row["cutoff_day"], row["policy_key"]) for row in rows}
        if len(scopes) != len(rows) or scopes != {(day, policy) for day in days for policy in policy_keys}:
            raise RecordError("Cohort result has missing, duplicate or unrequested cutoff/policy rows.")
        for row in rows:
            forecast_expected = spec.operation != Operation.PROJECT
            evaluation_expected = spec.operation == Operation.EVALUATE
            if (("forecast" in row) != forecast_expected or ("comparison" in row) != evaluation_expected
                    or (forecast_expected and bool(row["forecast"]) != row["eligible"])
                    or (evaluation_expected and bool(row["comparison"]) != row["eligible"])):
                raise RecordError("Cohort result operations do not match specification and eligibility.")


def summarize(spec, patients):
    """Reduce all patient rows, including reused rows, using separate outcome denominators."""
    days = spec.cutoffs if spec.cutoff_rule == CutoffRule.FIXED else (None,)
    groups = {(day, policy.key): [] for day in days for policy in spec.policies}
    for patient in patients:
        for row in patient["rows"]:
            day = row["cutoff_day"] if spec.cutoff_rule == CutoffRule.FIXED else None
            groups[(day, row["policy_key"])].append(row)
    summary = []
    for (day, key), rows in groups.items():
        eligible = sum(row["eligible"] for row in rows)
        item = {"cutoff_day": day, "policy_key": key, "patients": len(rows), "eligible": eligible,
                "ineligible": len(rows) - eligible, "reasons": dict(Counter(row["reason"] for row in rows if not row["eligible"])),
                "evidence_classes": dict(Counter(row["evidence_class"] for row in rows))}
        if spec.operation != Operation.PROJECT:
            item["issued"] = sum(row["forecast"] is not None for row in rows)
        if spec.operation == Operation.EVALUATE:
            targets = [row["comparison"] for row in rows if row["comparison"]
                       and row["comparison"]["status"] == ComparisonStatus.MATCHED]
            agree = sum(target["agreement"] for target in targets)
            item["evaluation"] = {"targets": len(targets), "without_target": item["issued"] - len(targets),
                                  "agreements": agree, "disagreements": len(targets) - agree,
                                  "gap_days": sorted(target["gap_days"] for target in targets)}
        summary.append(item)
    return summary


def assemble_results(spec, manifest, patient_results):
    """Validate complete coverage and reduce batches with the canonical patient order."""
    patients = sorted(patient_results, key=_patient_id)
    _validate_results(spec, manifest, patients)
    return {"schema_version": SCHEMA_VERSION, "patients": patients, "summary": summarize(spec, patients)}


def eligibility_pairs(patients, cutoff_day, first_policy, second_policy, *, first_usable=False):
    pairs = {}
    for patient in patients:
        rows = {row["policy_key"]: row for row in patient["rows"] if first_usable or row["cutoff_day"] == cutoff_day}
        pairs[_patient_id(patient)] = (rows[first_policy]["eligible"], rows[second_policy]["eligible"])
    return pairs


def generation_identity(manifest_digest, specification):
    return digest({"schema_version": SCHEMA_VERSION, "manifest_digest": manifest_digest, "specification": specification})


class CohortStore(AnalysisStore):
    """Publish a complete roster as one immutable generation in the analysis directory."""

    def list_generations(self, cohort_id):
        records = [self._read("cohort_generations", path.stem)
                   for path in (self.root / "cohort_generations").glob("*.json")]
        return sorted((record for record in records if record["specification"]["cohort_filter"] == cohort_id
                       and self._path("cohort_results", record["results_digest"]).is_file()),
                      key=lambda record: (record["created_at"], record["generation_id"]), reverse=True)

    def get_generation(self, generation_id):
        generation = self._read("cohort_generations", generation_id)
        if (generation["generation_id"] != generation_id
                or generation_identity(generation["manifest_digest"], generation["specification"]) != generation_id):
            raise RecordError("Cohort generation identity mismatch.")
        try:
            inputs = self._read("cohort_inputs", generation["manifest_digest"])
            results = self._read("cohort_results", generation["results_digest"])
        except FileNotFoundError as exc:
            raise RecordError("Cohort generation is missing its input manifest or result records.") from exc
        if digest(inputs) != generation["manifest_digest"] or digest(results) != generation["results_digest"]:
            raise RecordError("Cohort content digest mismatch.")
        return {**generation, "input_manifest": inputs, "results": results}

    def run(self, spec, inputs, *, base_generation_id=None):
        if spec.cohort_filter != inputs.cohort_id or spec.versions != implementation_versions():
            raise ValueError("Cohort input or implementation differs from the requested replay specification.")
        manifest = inputs.manifest()
        manifest_digest, specification = digest(manifest), spec.payload()
        generation_id = generation_identity(manifest_digest, specification)
        try:
            return self.get_generation(generation_id)
        except FileNotFoundError:
            pass
        processed, reused, replay = self.plan_replay(spec, inputs, manifest, base_generation_id)
        batch = replay_batch(spec, processed)
        results = assemble_results(spec, manifest, [*batch["patient_results"], *reused])
        if (batch["specification_digest"] != digest(specification) or batch["output_digest"] != digest(batch["patient_results"])
                or batch["batch_input_digest"] != digest(_patient_revisions(processed))):
            raise RecordError("Batch scope or canonical output digest mismatch.")
        return self._publish(spec, inputs, manifest, results, replay)

    def plan_replay(self, spec, inputs, manifest, base_generation_id):
        base = self.get_generation(base_generation_id) if base_generation_id else None
        if base and base["specification"]["cohort_filter"] != spec.cohort_filter:
            raise ValueError("Selective replay base belongs to a different cohort.")
        compatible = base is not None and digest(base["specification"]) == digest(spec.payload())
        previous = {_patient_id(p): p for p in base["results"]["patients"]} if base else {}
        current = {_patient_id(p): p["patient_revision"] for p in manifest["patients"]}
        unchanged = {pid for pid in previous.keys() & current.keys() if previous[pid]["patient_revision"] == current[pid]}
        reuse = unchanged if compatible else set()
        processed = [history for history in inputs.histories if history.patient_key.patient_id not in reuse]
        replay = {"base_generation_id": base_generation_id, "invalidated": base is not None and not compatible,
                  "processed": len(processed), "reused": len(reuse), "added": len(current.keys() - previous.keys()),
                  "changed": len(previous.keys() & current.keys()) - len(unchanged),
                  "removed": len(previous.keys() - current.keys())}
        return processed, [previous[pid] for pid in sorted(reuse)], replay

    def _stage_inputs(self, inputs, manifest):
        if inputs.luad_import is not None:
            if inputs.histories:
                self._commit_source(inputs.histories[0], inputs.luad_import)
            else:
                self._commit_luad(inputs.luad_import)
        else:
            for history in inputs.histories:
                self._commit_source(history, None)
        self._commit("cohort_inputs", digest(manifest), manifest)

    def _publish(self, spec, inputs, manifest, results, replay, *, execution=None, started=None):
        """Publish the complete output of assemble_results, with the manifest last."""
        persistence_start = perf_counter()
        specification, manifest_digest = spec.payload(), digest(manifest)
        generation_id = generation_identity(manifest_digest, specification)
        result_digest = digest(results)
        with _writer_lock(self.root, self.lock_timeout):
            # A concurrent publisher may have completed the same logical request.
            try:
                return self.get_generation(generation_id)
            except FileNotFoundError:
                pass
            self._stage_inputs(inputs, manifest)
            self._commit("cohort_results", result_digest, results)
            generation = {"schema_version": SCHEMA_VERSION, "generation_id": generation_id, "manifest_digest": manifest_digest,
                          "specification": specification, "results_digest": result_digest, "created_at": _now(), "replay": replay}
            if execution is not None:
                generation["execution"] = {**execution, "output_digest": result_digest,
                                           "persistence_seconds": perf_counter() - persistence_start,
                                           "coordinator_seconds": perf_counter() - started}
            self._commit("cohort_generations", generation_id, generation)
        return self.get_generation(generation_id)
