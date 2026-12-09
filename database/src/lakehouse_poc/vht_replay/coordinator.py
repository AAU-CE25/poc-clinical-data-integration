"""Replay executors and the single-host coordinator for the analysis directory."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from enum import StrEnum
from http.client import BadStatusLine, HTTPConnection, HTTPException, IncompleteRead, RemoteDisconnected
import math
import multiprocessing
import os
from pathlib import Path
import platform
import re
from time import perf_counter, sleep
from urllib.parse import urlsplit

from .cohort import CohortInput, CohortStore, CutoffRule, Operation, _patient_revisions, _validate_results, assemble_results, generation_identity
from .execution import ComparisonStatus, ENDPOINT, Reason
from .identity import SCHEMA_VERSION, digest
from .observations import LUAD, TIME_ORIGIN, Label, LuadImport, QuarantinedRow
from .records import RecordError, WriterBusy, _now, _source_manifest_key, _writer_lock
from .worker import (
    MAX_PATIENTS, MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES, InvalidBatch, batch_request, batch_response, compatibility,
    decode_json, encode_json, history_from_payload, is_digest, job_scope, private_address, require_fields,
    specification_from_payload, timed_batch,
)


class ExecutionMode(StrEnum):
    SEQUENTIAL = "sequential"
    PROCESSES = "local_processes"
    SAME_HOST_HTTP = "same_host_http_control"
    TWO_HOST_HTTP = "two_host_http"


HTTP_MODES = (ExecutionMode.SAME_HOST_HTTP, ExecutionMode.TWO_HOST_HTTP)


def _endpoint(url):
    parts = urlsplit(url)
    if (parts.scheme != "http" or not parts.hostname or parts.path or parts.query or parts.fragment
            or parts.username is not None or not parts.port):
        raise ValueError("Worker endpoints use http://IPv4:port.")
    return str(private_address(parts.hostname)), parts.port


@dataclass(frozen=True)
class ExecutionConfig:
    mode: ExecutionMode = ExecutionMode.SEQUENTIAL
    workers: tuple[str, ...] = ()
    parallel_workers: int = 2
    batch_size: int = 32
    max_attempts: int = 3
    timeout: float = 10.0
    host_alias: str = "host-a"

    def __post_init__(self):
        object.__setattr__(self, "mode", ExecutionMode(self.mode))
        object.__setattr__(self, "workers", tuple(self.workers))
        endpoints = [_endpoint(url) for url in self.workers]
        if (len(set(endpoints)) != len(endpoints) or len(endpoints) > 8
                or bool(endpoints) != (self.mode in HTTP_MODES)):
            raise ValueError("Configure up to eight distinct worker endpoints for HTTP execution.")
        if self.mode == ExecutionMode.TWO_HOST_HTTP and len(endpoints) < 2:
            raise ValueError("Two-host execution requires at least two worker endpoints.")
        if not (type(self.parallel_workers) is int and 1 <= self.parallel_workers <= 8
                and type(self.batch_size) is int and 1 <= self.batch_size <= MAX_PATIENTS
                and type(self.max_attempts) is int and 1 <= self.max_attempts <= 5
                and type(self.timeout) in (float, int) and 0 < self.timeout <= 60
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", self.host_alias)):
            raise ValueError("Invalid execution concurrency, batch size, retry policy, timeout or host alias.")


class TransportError(ValueError):
    def __init__(self, message, retryable, request_bytes=0, response_bytes=0):
        super().__init__(message)
        self.retryable = retryable
        self.request_bytes = request_bytes
        self.response_bytes = response_bytes


def _http_json(url, path, timeout, body=None):
    host, port = _endpoint(url)
    connection = HTTPConnection(host, port, timeout=timeout)
    sent = received = 0
    try:
        # Count a submitted body once request() returns. A broken send can be partial.
        connection.request("POST" if body is not None else "GET", path, body,
                           {"Content-Type": "application/json"} if body is not None else {})
        sent = len(body) if body is not None else 0
        with connection.getresponse() as response:
            if response.status >= 500 or response.status in (408, 429):
                retryable = True
            else:
                retryable = False
            lengths = response.headers.get_all("Content-Length", [])
            if (response.chunked or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0])
                    or not 0 < int(lengths[0]) <= MAX_RESPONSE_BYTES):
                raise TransportError("Invalid or oversized worker response length.", retryable, sent)
            raw = response.read(int(lengths[0]))
            received = len(raw)
            if received != int(lengths[0]):
                raise TransportError("Worker response was interrupted.", True, sent, received)
            if response.status != 200:
                raise TransportError(f"Worker returned HTTP {response.status}.", retryable, sent, received)
            if response.headers.get_content_type() != "application/json":
                raise TransportError("Worker response is not JSON.", False, sent, received)
        try:
            return decode_json(raw), sent, received
        except (ValueError, RecursionError) as exc:
            raise TransportError("Malformed worker response JSON.", False, sent, received) from exc
    except IncompleteRead as exc:
        raise TransportError("Worker response was interrupted.", True, sent, len(exc.partial)) from exc
    except BadStatusLine as exc:
        raise TransportError("Worker response has no valid status line.", isinstance(exc, RemoteDisconnected),
                             sent, received) from exc
    except (OSError, HTTPException) as exc:
        raise TransportError(f"Worker connection failed ({type(exc).__name__}).", True, sent, received) from exc
    finally:
        connection.close()


def check_worker(url, timeout):
    try:
        health, _, _ = _http_json(url, "/health", timeout)
        expected = compatibility()
        require_fields(health, (*expected, "ready", "python_version", "host_alias", "worker_alias"))
        version = health["python_version"]
        if (digest({key: health[key] for key in expected}) != digest(expected)
                or not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version)
                or tuple(map(int, version.split(".")[:2])) < (3, 11)):
            raise InvalidBatch("Worker build, schema, versions or Python runtime are incompatible.")
        for key in ("host_alias", "worker_alias"):
            if not isinstance(health[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", health[key]):
                raise InvalidBatch("Invalid worker alias.")
        if health["ready"] is not True:
            return {"ready": False, "retryable": health["ready"] is False, "error": "Worker is not ready."}
        return health
    except TransportError as exc:
        return {"ready": False, "retryable": exc.retryable, "error": str(exc)}
    except (ValueError, TypeError) as exc:
        return {"ready": False, "retryable": False, "error": str(exc)}


def _nonnegative_int(value):
    return type(value) is int and value >= 0


def _ids(value):
    return isinstance(value, list) and all(is_digest(item) for item in value) and value == sorted(set(value))


def _label(value):
    return isinstance(value, str) and value in Label._value2member_map_


def _validate_row(row, spec, visible):
    operation_fields = []
    if spec.operation != Operation.PROJECT:
        operation_fields.append("forecast")
    if spec.operation == Operation.EVALUATE:
        operation_fields.append("comparison")
    require_fields(row, ("policy_key", "cutoff_day", "state_id", "eligible", "reason", "recorded_label", "evidence_class",
                         "observed_day", "age_days", "observation_ids", "supporting_ids", "missing_ids", "incompatible_ids",
                         *operation_fields))
    day, observations = row["cutoff_day"], row["observation_ids"]
    if (type(row["eligible"]) is not bool or not isinstance(row["reason"], str) or row["reason"] not in set(Reason)
            or row["eligible"] != (row["reason"] == Reason.ELIGIBLE)
            or row["evidence_class"] not in ("conflict", "no_usable_label", *Label)
            or (row["recorded_label"] is not None and not _label(row["recorded_label"]))
            or (day is not None and (not _nonnegative_int(day) or not is_digest(row["state_id"])))
            or (day is None and (spec.cutoff_rule != CutoffRule.FIRST_USABLE or row["state_id"] is not None or row["eligible"]))
            or any(row[key] is not None and not _nonnegative_int(row[key]) for key in ("observed_day", "age_days"))
            or not _ids(observations)
            or any(item not in visible or (day is not None and visible[item] is not None and visible[item] > day)
                   for item in observations)
            or any(not _ids(row[key]) or not set(row[key]).issubset(observations)
                   for key in ("supporting_ids", "missing_ids", "incompatible_ids"))):
        raise InvalidBatch("Malformed result row or observation outside the replay scope.")
    forecast = row.get("forecast")
    if forecast is not None:
        require_fields(forecast, ("output", "endpoint", "input_fingerprint", "input_observation_ids"))
        if (not _label(forecast["output"]) or forecast["output"] != row["recorded_label"]
                or forecast["endpoint"] != ENDPOINT or not is_digest(forecast["input_fingerprint"])
                or forecast["input_observation_ids"] != row["supporting_ids"]):
            raise InvalidBatch("Malformed forecast result.")
    comparison = row.get("comparison")
    if comparison is not None:
        require_fields(comparison, ("status", "target_day", "target_label", "gap_days", "agreement",
                                    "target_observation_ids", "skipped_conflict_days", "evaluation_cutoff_day"))
        end, target, status = comparison["evaluation_cutoff_day"], comparison["target_day"], comparison["status"]
        ids, conflicts = comparison["target_observation_ids"], comparison["skipped_conflict_days"]
        if (not _nonnegative_int(end) or day is None or end < day or status not in tuple(ComparisonStatus)
                or not isinstance(conflicts, list) or any(not _nonnegative_int(d) or not day < d <= end for d in conflicts)
                or not _ids(ids)):
            raise InvalidBatch("Malformed comparison result.")
        if status == ComparisonStatus.MATCHED:
            if (not _nonnegative_int(target) or not day < target <= end or not ids
                    or not _label(comparison["target_label"]) or type(comparison["agreement"]) is not bool
                    or not _nonnegative_int(comparison["gap_days"]) or comparison["gap_days"] != target - day
                    or forecast is None or comparison["agreement"] != (forecast["output"] == comparison["target_label"])
                    or any(visible.get(item) != target for item in ids)):
                raise InvalidBatch("Malformed comparison target or target outside the replay scope.")
        elif ids or any(comparison[key] is not None for key in ("target_day", "target_label", "gap_days", "agreement")):
            raise InvalidBatch("Comparison without an observed target includes target data.")


def validate_batch_response(spec, histories, scope, result):
    expected = {**compatibility(), "job_key": scope["job_key"], "generation_id": scope["generation_id"],
                "batch_input_digest": scope["batch_input_digest"], "specification_digest": digest(scope["specification"]),
                "patient_count": len(histories),
                "input_observation_count": sum(len(h.observations) + len(h.deliveries) for h in histories)}
    require_fields(result, (*expected, "worker_seconds", "result_row_count", "patient_results", "output_digest"))
    if digest({key: result[key] for key in expected}) != digest(expected):
        raise InvalidBatch("Worker response identity, version or input counts do not match the job.")
    patients, seconds = result["patient_results"], result["worker_seconds"]
    if (not isinstance(patients, list) or digest(patients) != result["output_digest"]
            or type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0
            or not _nonnegative_int(result["result_row_count"])):
        raise InvalidBatch("Worker output digest or measurement is invalid.")
    roster = _patient_revisions(histories)
    for patient in patients:
        require_fields(patient, ("patient_key", "patient_revision", "rows"))
        require_fields(patient["patient_key"], ("cohort_id", "patient_id"))
        if not isinstance(patient["rows"], list):
            raise InvalidBatch("Invalid patient result rows.")
    if [p["patient_key"] for p in patients] != [p["patient_key"] for p in roster]:
        raise InvalidBatch("Worker result has missing, unexpected, duplicate or unordered patients.")
    for history, patient in zip(histories, patients, strict=True):
        visible = {obs.observation_id: obs.day for obs in history.visible_observations(spec.arrival_cutoff)
                   if _nonnegative_int(obs.day) and obs.time_origin == TIME_ORIGIN}
        for row in patient["rows"]:
            _validate_row(row, spec, visible)
    _validate_results(spec, {"patients": roster}, patients)
    for patient in patients:
        scopes = [(row["cutoff_day"], row["policy_key"]) for row in patient["rows"]]
        days = spec.cutoffs if spec.cutoff_rule == CutoffRule.FIXED else (scopes[0][0],)
        if scopes != [(day, policy.key) for day in days for policy in spec.policies]:
            raise InvalidBatch("Worker result rows are out of canonical scope order.")
    if sum(len(p["rows"]) for p in patients) != result["result_row_count"]:
        raise InvalidBatch("Worker result row count does not match the payload.")
    return result


@dataclass(frozen=True)
class Batch:
    scope: dict
    histories: tuple
    body: bytes | None


def _batches(spec, histories, manifest_digest, config):
    def bounded(chunk):
        scope = job_scope(spec, chunk, manifest_digest)
        body = encode_json(batch_request(scope, chunk)) if config.mode in HTTP_MODES else None
        if body is None or len(body) <= MAX_REQUEST_BYTES:
            yield Batch(scope, chunk, body)
        elif len(chunk) == 1:
            raise InvalidBatch("A single patient history exceeds the request byte limit.")
        else:
            midpoint = len(chunk) // 2
            yield from bounded(chunk[:midpoint])
            yield from bounded(chunk[midpoint:])

    for offset in range(0, len(histories), config.batch_size):
        yield from bounded(tuple(histories[offset:offset + config.batch_size]))


def _check_topology(config, readiness):
    hosts = {health["host_alias"] for health in readiness if health["ready"]}
    workers = {(health["host_alias"], health["worker_alias"]) for health in readiness if health["ready"]}
    if len(workers) != sum(health["ready"] for health in readiness):
        raise InvalidBatch("Worker endpoints must have distinct host and worker alias pairs.")
    if config.mode == ExecutionMode.SAME_HOST_HTTP and hosts - {config.host_alias}:
        raise InvalidBatch("Same-host HTTP workers must use the coordinator host alias.")
    if config.mode == ExecutionMode.TWO_HOST_HTTP and all(health["ready"] for health in readiness):
        if len(hosts) != 2 or config.host_alias not in hosts:
            raise InvalidBatch("Two-host HTTP requires one coordinator-host alias and one remote host alias.")


def _http_batch(spec, batch, config, readiness, index):
    attempts = []
    endpoints = list(range(len(config.workers)))
    endpoints = endpoints[index % len(endpoints):] + endpoints[:index % len(endpoints)]
    endpoints.sort(key=lambda i: not readiness[i]["ready"])
    endpoints = [i for i in endpoints if readiness[i]["ready"] or readiness[i]["retryable"]]
    if not endpoints:
        return None, attempts, "No compatible worker endpoints. " + readiness[0]["error"]
    for attempt in range(config.max_attempts):
        endpoint = endpoints[attempt % len(endpoints)]
        url, health = config.workers[endpoint], readiness[endpoint]
        if not health["ready"]:
            health = check_worker(url, config.timeout)
        measurement = {"endpoint_slot": endpoint + 1, "request_bytes": 0, "response_bytes": 0}
        try:
            if not health["ready"]:
                raise TransportError(health["error"], health["retryable"])
            measurement.update(host_alias=health["host_alias"], worker_alias=health["worker_alias"],
                               python_version=health["python_version"])
            if config.mode == ExecutionMode.SAME_HOST_HTTP and health["host_alias"] != config.host_alias:
                raise InvalidBatch("Worker alias differs from the coordinator host alias.")
            known_hosts = {item["host_alias"] for item in readiness if item["ready"]} | {health["host_alias"]}
            if config.mode == ExecutionMode.TWO_HOST_HTTP and len(known_hosts | {config.host_alias}) > 2:
                raise InvalidBatch("Worker alias falls outside the configured two-host topology.")
            result, sent, received = _http_json(url, "/v1/replay-batch", config.timeout, batch.body)
            measurement.update(request_bytes=sent, response_bytes=received)
            if (not isinstance(result, dict) or result.pop("host_alias", None) != health["host_alias"]
                    or result.pop("worker_alias", None) != health["worker_alias"]):
                raise InvalidBatch("Worker response aliases differ from readiness.")
            attempts.append({**measurement, "outcome": "validated"})
            return result, attempts, None
        except TransportError as exc:
            measurement.update(request_bytes=exc.request_bytes, response_bytes=exc.response_bytes)
            error, retryable = str(exc), exc.retryable
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as exc:
            error, retryable = str(exc), False
        attempts.append({**measurement, "outcome": "failed", "error": error, "retryable": retryable})
        if not retryable:
            break
    return None, attempts, error


def _native_batch(spec, batch, host_alias):
    result = batch_response(batch.scope, timed_batch(spec, batch.histories))
    return result, [{"host_alias": host_alias, "worker_alias": f"process-{os.getpid()}",
                     "python_version": platform.python_version(), "request_bytes": 0, "response_bytes": 0,
                     "outcome": "validated"}], None


def _record_batch(spec, batch, outcome, stats, accepted, patients, progress):
    result, attempts, error = outcome
    stats["batches"].append({"job_key": batch.scope["job_key"], "input_digest": batch.scope["batch_input_digest"],
                             "patients": len(batch.histories), "attempts": attempts})
    record = stats["batches"][-1]
    if error is not None:
        record["error"] = error
        return error
    try:
        validate_batch_response(spec, batch.histories, batch.scope, result)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        attempts[-1].update(outcome="failed", retryable=False, error=str(exc))
        record["error"] = str(exc)
        return str(exc)
    key, output = result["job_key"], result["output_digest"]
    record.update(output_digest=output, worker_seconds=result["worker_seconds"], rows=result["result_row_count"],
                  input_observations=result["input_observation_count"])
    if key in accepted:
        if accepted[key] != output:
            raise InvalidBatch("Duplicate reply disagrees with the accepted output digest.")
        stats["duplicate_replies"] += 1
        return None
    accepted[key] = output
    patients.extend(result["patient_results"])
    progress(len(patients))
    return None


def _dispatch(spec, histories, manifest_digest, config, stats, progress):
    batches = enumerate(_batches(spec, histories, manifest_digest, config))
    accepted, patients = {}, []
    if not histories:
        return patients, None
    readiness = []
    if config.mode in HTTP_MODES:
        with ThreadPoolExecutor(max_workers=len(config.workers)) as pool:
            readiness = list(pool.map(lambda url: check_worker(url, config.timeout), config.workers))
        stats["readiness"] = readiness
        _check_topology(config, readiness)
    if config.mode == ExecutionMode.SEQUENTIAL:
        for _, batch in batches:
            error = _record_batch(spec, batch, _native_batch(spec, batch, config.host_alias), stats, accepted, patients, progress)
            if error:
                return patients, error
        return patients, None

    if config.mode == ExecutionMode.PROCESSES:
        pool = ProcessPoolExecutor(max_workers=config.parallel_workers, mp_context=multiprocessing.get_context("spawn"))
        capacity = config.parallel_workers
    else:
        capacity = min(len(config.workers), config.parallel_workers)
        pool = ThreadPoolExecutor(max_workers=capacity)
    failure = None
    in_flight = {}
    with pool:
        while True:
            while not failure and len(in_flight) < capacity:
                item = next(batches, None)
                if item is None:
                    break
                index, batch = item
                if config.mode == ExecutionMode.PROCESSES:
                    task = pool.submit(_native_batch, spec, batch, config.host_alias)
                else:
                    task = pool.submit(_http_batch, spec, batch, config, readiness, index)
                in_flight[task] = batch
            if not in_flight:
                break
            done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
            for task in done:
                batch = in_flight.pop(task)
                try:
                    outcome = task.result()
                except (OSError, ValueError, RuntimeError) as exc:
                    outcome = None, [{"outcome": "failed", "error": str(exc), "retryable": False,
                                      "request_bytes": 0, "response_bytes": 0}], str(exc)
                error = _record_batch(spec, batch, outcome, stats, accepted, patients, progress)
                failure = failure or error
    return patients, failure


def _finish_statistics(stats, validated):
    attempts = [attempt for batch in stats["batches"] for attempt in batch["attempts"]]
    workers = sorted({(attempt["host_alias"], attempt["worker_alias"]) for attempt in attempts
                      if attempt["outcome"] == "validated"})
    stats.update(
        processed_patients=validated, worker_count=len(workers), host_aliases=sorted({host for host, _ in workers}),
        workers=[{"host_alias": host, "worker_alias": alias} for host, alias in workers],
        request_bytes=sum(item["request_bytes"] for item in attempts),
        response_bytes=sum(item["response_bytes"] for item in attempts),
        retries=sum(max(0, len(batch["attempts"]) - 1) for batch in stats["batches"]),
        failed_attempts=sum(attempt["outcome"] == "failed" for attempt in attempts),
        failed_batches=sum("error" in batch for batch in stats["batches"]),
        worker_seconds=sum(batch.get("worker_seconds", 0) for batch in stats["batches"]),
    )


@contextmanager
def _coordinator_lock(root):
    """Keep long-running coordination single-writer without blocking patient writes."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".coordinator.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise WriterBusy("A cohort coordinator is already running a generation.") from exc
        except OSError as exc:
            if os.name == "nt" and exc.errno == 13:
                raise WriterBusy("A cohort coordinator is already running a generation.") from exc
            raise
        # Closing the handle here, or on process exit, releases the OS lock.
        yield


class Coordinator(CohortStore):
    """Durable submission and status for one coordinator on the storage host."""

    def submit(self, spec, inputs, config=ExecutionConfig(), *, base_generation_id=None):
        specification = spec.payload()
        specification_from_payload(specification)
        if spec.cohort_filter != inputs.cohort_id:
            raise ValueError("Cohort input differs from the requested replay specification.")
        if base_generation_id and self.get_generation(base_generation_id)["specification"]["cohort_filter"] != inputs.cohort_id:
            raise ValueError("Selective replay base belongs to a different cohort.")
        manifest = inputs.manifest()
        manifest_digest = digest(manifest)
        key = generation_identity(manifest_digest, specification)
        with _writer_lock(self.root, self.lock_timeout):
            try:
                return self.status(key)
            except FileNotFoundError:
                pass
            self._stage_inputs(inputs, manifest)
            return self._commit("cohort_jobs", key, {
                "schema_version": SCHEMA_VERSION, "generation_id": key, "manifest_digest": manifest_digest,
                "specification": specification, "base_generation_id": base_generation_id, "config": asdict(config),
                "build_digest": compatibility()["build_digest"], "wire_version": compatibility()["wire_version"],
                "status": "pending", "created_at": _now(), "started_at": None, "attempt": 0,
                "patient_count": len(inputs.histories), "validated_patients": 0, "reused_patients": 0,
            })

    def status(self, key):
        # The manifest is authoritative, including after a crash just after publication.
        try:
            job = self._read("cohort_jobs", key)
        except FileNotFoundError:
            generation = self._read("cohort_generations", key)
            return {**generation, "status": "complete"}
        try:
            generation = self._read("cohort_generations", key)
        except FileNotFoundError:
            if job["status"] == "complete":
                raise RecordError("Complete job is missing its generation manifest.")
            return job
        return {**job, "status": "complete", "execution": generation.get("execution"),
                "validated_patients": generation["replay"]["processed"], "reused_patients": generation["replay"]["reused"]}

    def list_jobs(self, cohort_id):
        jobs = [self.status(path.stem) for path in (self.root / "cohort_jobs").glob("*.json")]
        return sorted((job for job in jobs if job["specification"]["cohort_filter"] == cohort_id),
                      key=lambda job: job["created_at"], reverse=True)

    def retry(self, key):
        with _writer_lock(self.root, self.lock_timeout):
            job = self.status(key)
            if job["status"] != "incomplete":
                return job
            job.update(status="pending", started_at=None, validated_patients=0, reused_patients=0)
            job.pop("error", None)
            job.pop("execution", None)
            return self._write("cohort_jobs", key, job)

    def _load_inputs(self, manifest):
        if manifest["cohort_id"] == LUAD:
            archive = manifest["dataset_manifest"]["archive_sha256"]
            source = self._read("manifests", _source_manifest_key(archive))
            evidence = self._read("evidence", source["evidence_digest"])
            if digest(evidence) != source["evidence_digest"]:
                raise RecordError("Stored LUAD evidence digest mismatch.")
            histories = {pid: history_from_payload(history) for pid, history in evidence["histories"].items()}
            quarantined = tuple(QuarantinedRow(**row) for row in evidence["quarantined"])
            inputs = CohortInput.from_luad(LuadImport(archive, histories, quarantined))
        else:
            histories = tuple(history_from_payload(self._read("fixtures", entry["source_digest"])["history"])
                              for entry in manifest["patients"])
            inputs = CohortInput(manifest["cohort_id"], histories)
        if inputs.manifest() != manifest:
            raise RecordError("Stored inputs differ from the requested manifest.")
        return inputs

    def _save_job(self, job):
        with _writer_lock(self.root, self.lock_timeout):
            self._write("cohort_jobs", job["generation_id"], job)

    def _run_job(self, job):
        started = perf_counter()
        key = job["generation_id"]
        recovered = job["started_at"] is not None
        job.update(started_at=_now(), attempt=job["attempt"] + 1, validated_patients=0, reused_patients=0)
        progress_seconds = 0.0
        stats = {"input_digest": job["manifest_digest"], "duplicate_replies": 0, "batches": [],
                 "reduction_seconds": 0.0, "persistence_seconds": 0.0, "recovered_pending": recovered,
                 "coordinator_python": platform.python_version(), **compatibility()}

        def progress(validated):
            nonlocal progress_seconds
            job["validated_patients"] = validated
            started_write = perf_counter()
            self._save_job(job)
            progress_seconds += perf_counter() - started_write

        try:
            progress(0)
            if job["wire_version"] != stats["wire_version"]:
                raise RecordError("Pending request was submitted with an incompatible replay wire version.")
            stats["submitted_build_digest"] = job["build_digest"]
            config = ExecutionConfig(**job["config"])
            stats.update(mode=config.mode, batch_size_limit=config.batch_size, coordinator_host_alias=config.host_alias,
                         parallel_workers=config.parallel_workers, configured_http_workers=len(config.workers),
                         max_attempts=config.max_attempts, timeout_seconds=config.timeout, patient_count=job["patient_count"])
            spec = specification_from_payload(job["specification"])
            manifest = self._read("cohort_inputs", job["manifest_digest"])
            if digest(manifest) != job["manifest_digest"] or generation_identity(job["manifest_digest"], spec.payload()) != key:
                raise RecordError("Stored job does not match the requested generation identity.")
            inputs = self._load_inputs(manifest)
            processed, reused, replay = self.plan_replay(spec, inputs, manifest, job["base_generation_id"])
            job["reused_patients"] = len(reused)
            stats.update(required_processed_patients=len(processed), reused_patients=len(reused), removed_patients=replay["removed"])
            patients, failure = _dispatch(spec, processed, job["manifest_digest"], config, stats, progress)
            if failure:
                raise RecordError(failure)
            reduce_start = perf_counter()
            results = assemble_results(spec, manifest, [*patients, *reused])
            stats["reduction_seconds"] = perf_counter() - reduce_start
            _finish_statistics(stats, job["validated_patients"])
            stats["progress_persistence_seconds"] = progress_seconds
            self._publish(spec, inputs, manifest, results, replay, execution=stats, started=started)
        except WriterBusy:
            # A short patient write may overlap the coordinator. Keep the durable job pending.
            raise
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            _finish_statistics(stats, job["validated_patients"])
            stats.update(progress_persistence_seconds=progress_seconds, coordinator_seconds=perf_counter() - started)
            job.update(status="incomplete", error=str(exc), execution=stats)
            self._save_job(job)
        return self.status(key)

    def run_next(self):
        """Claim and execute at most one pending generation. Safe to call after restart."""
        with _coordinator_lock(self.root):
            jobs = [self.status(path.stem) for path in (self.root / "cohort_jobs").glob("*.json")]
            pending = [job for job in jobs if job["status"] == "pending"]
            if pending:
                return self._run_job(min(pending, key=lambda job: job["created_at"]))
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("VHT_REPLAY_ROOT", "data/vht-replay"))
    parser.add_argument("--once", action="store_true", help="Drain queued jobs and exit.")
    args = parser.parse_args()
    coordinator = Coordinator(args.root)
    print(f"Cohort coordinator is watching {coordinator.root.resolve()}", flush=True)
    try:
        while True:
            try:
                status = coordinator.run_next()
            except WriterBusy:
                if args.once:
                    raise
                sleep(0.5)
                continue
            if status:
                print(f"{status['generation_id']} {status['status']}", flush=True)
            elif args.once:
                break
            else:
                sleep(0.5)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
