"""Single-writer analysis records. Lakehouse publications remain read-only."""

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import tempfile
import time

from .execution import ExecutionRejected, compare, execute
from .identity import SCHEMA_VERSION, canonical_json, digest
from .observations import MAPPING_VERSION, Clock


class RecordError(ValueError):
    """An analysis record is unavailable, incompatible or inconsistent."""


class WriterBusy(RecordError):
    """Another publisher holds the analysis directory lock."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _source_manifest_key(source_digest):
    return digest({"archive_sha256": source_digest, "mapping_version": MAPPING_VERSION})


@contextmanager
def _writer_lock(root, timeout):
    """Use the lakehouse's exclusive-create lock pattern in the analysis scope."""
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".writer.lock"
    deadline = time.monotonic() + timeout
    while True:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError as exc:
            if time.monotonic() >= deadline:
                raise WriterBusy("Analysis publisher is busy. Retry, or verify its PID on the owning host "
                                 "before removing a stale lock.") from exc
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(canonical_json({"host": socket.gethostname(), "pid": os.getpid(), "started_at": _now()}))
        yield
    finally:
        lock.unlink()


class AnalysisStore:
    def __init__(self, root, *, lock_timeout=2.0):
        self.root = Path(root)
        self.lock_timeout = lock_timeout

    def _path(self, kind, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
            raise RecordError("Invalid analysis record identity.")
        return self.root / kind / f"{key}.json"

    def _read(self, kind, key):
        path = self._path(kind, key)
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
            payload = envelope["payload"]
            if (envelope["schema_version"] != SCHEMA_VERSION or envelope["kind"] != kind
                    or envelope["key"] != key or envelope["digest"] != digest(payload)
                    or payload["schema_version"] != SCHEMA_VERSION):
                raise RecordError(f"Invalid or unsupported analysis record {path.name}.")
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise RecordError(f"Unreadable analysis record {path.name}.") from exc
        return payload

    def _commit(self, kind, key, payload, *, ignore_created_at=False):
        path = self._path(kind, key)
        try:
            existing = self._read(kind, key)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if ignore_created_at:
                proposed = {**payload, "created_at": existing["created_at"]}
            else:
                proposed = payload
            if digest(proposed) != digest(existing):
                raise RecordError("Immutable record has a different payload for the same identity.")
            return existing
        return self._write(kind, key, payload)

    def _write(self, kind, key, payload):
        """Atomically replace a record under the caller's writer lock."""
        path = self._path(kind, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        envelope = {"schema_version": SCHEMA_VERSION, "kind": kind, "key": key,
                    "digest": digest(payload), "payload": payload}
        encoded = canonical_json(envelope)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             suffix=".part", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            # A concurrent Windows reader can briefly hold the destination open.
            for attempt in range(5):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if os.name != "nt" or attempt == 4:
                        raise
                    time.sleep(0.01)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return json.loads(encoded)["payload"]

    @staticmethod
    def _runs(patient_key):
        return f"runs/{digest(asdict(patient_key))}"

    def _commit_source(self, history, dataset):
        if history.clock == Clock.SIMULATED:
            self._commit("fixtures", history.source_digest, {
                "schema_version": SCHEMA_VERSION, "history": asdict(history), "patient_revision": history.revision,
            })
            return
        if dataset is not None:
            if (dataset.archive_sha256 != history.source_digest
                    or dataset.histories.get(history.patient_key.patient_id) != history):
                raise RecordError("History differs from the selected LUAD import.")
        manifest_key = _source_manifest_key(history.source_digest)
        try:
            manifest = self._read("manifests", manifest_key)
        except FileNotFoundError as exc:
            if dataset is None:
                raise RecordError("A versioned LUAD import is required before writing this source.") from exc
        else:
            saved = self._read("evidence", manifest["evidence_digest"])
            matches = digest(saved["histories"].get(history.patient_key.patient_id)) == digest(asdict(history))
            if not matches:
                raise RecordError("History differs from its stored source evidence.")
            return
        self._commit_luad(dataset)

    def _commit_luad(self, dataset):
        evidence = {
            "schema_version": SCHEMA_VERSION, "archive_sha256": dataset.archive_sha256,
            "histories": {pid: asdict(value) for pid, value in dataset.histories.items()},
            "quarantined": [asdict(row) for row in dataset.quarantined],
        }
        evidence_id = digest(evidence)
        self._commit("evidence", evidence_id, evidence)
        self._commit("manifests", _source_manifest_key(dataset.archive_sha256),
                     {**dataset.manifest(), "evidence_digest": evidence_id})

    def issue(self, request, selector, history, policy, *, dataset=None):
        try:
            run = execute(request, selector, history, policy)
        except ExecutionRejected as exc:
            error = {"schema_version": SCHEMA_VERSION, "status": "execution_rejected",
                     "request_id": request.request_id, "selector": asdict(selector),
                     "message": str(exc), "created_at": _now()}
            with _writer_lock(self.root, self.lock_timeout):
                self._commit("execution_errors", digest(error), error)
            raise
        with _writer_lock(self.root, self.lock_timeout):
            self._commit_source(history, dataset)
            return self._commit(self._runs(selector.patient_key), run["run_id"], {**run, "created_at": _now()},
                                ignore_created_at=True)

    def get_run(self, patient_key, run_id):
        run = self._read(self._runs(patient_key), run_id)
        request = run["request"]
        selector = run["issued_state"]["selector"]
        request_body = {key: value for key, value in request.items() if key != "request_id"}
        expected_id = digest({"schema_version": SCHEMA_VERSION, "request_id": digest(request_body)})
        if (run["run_id"] != run_id or expected_id != run_id or request["patient_key"] != asdict(patient_key)
                or request["request_id"] != run["request_id"] or selector["patient_key"] != asdict(patient_key)):
            raise RecordError("Issued run does not match the requested patient and identity.")
        return run

    def list_runs(self, patient_key):
        paths = (self.root / self._runs(patient_key)).glob("*.json")
        return sorted((self.get_run(patient_key, path.stem) for path in paths),
                      key=lambda record: (record["created_at"], record["run_id"]), reverse=True)

    def evaluate(self, run_id, history, selection, *, dataset=None):
        with _writer_lock(self.root, self.lock_timeout):
            run = self.get_run(history.patient_key, run_id)
            evaluation = compare(run, history, selection)
            self._commit_source(history, dataset)
            return self._commit(f"evaluations/{run_id}", evaluation["evaluation_id"], evaluation)

    def list_evaluations(self, patient_key, run_id):
        self.get_run(patient_key, run_id)
        kind = f"evaluations/{run_id}"
        records = [self._read(kind, path.stem) for path in sorted((self.root / kind).glob("*.json"))]
        if any(record["run_id"] != run_id for record in records):
            raise RecordError("Stored comparison refers to a different run.")
        return records
