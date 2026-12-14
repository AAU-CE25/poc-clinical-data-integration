"""E4: run isolated, synthetic, same-host HTTP recovery checks, not speed trials.

Run from the repository root with Python >= 3.11:
    python -B experiments/vht_replay/e4_faults.py --output data/e4-faults-01

Only share the share/ subdirectory. The private/ tree holds actual coordinator
stores, worker traces and unredacted pre-retry job files (including endpoints).
"""

import argparse
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import socket
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "database/src"))

from lakehouse_poc.vht_replay import coordinator, worker
from lakehouse_poc.vht_replay.cohort import CohortInput, Operation, ReplaySpec
from lakehouse_poc.vht_replay.coordinator import Coordinator, ExecutionConfig, ExecutionMode
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import (
    FIXTURE_COHORT, Delivery, PatientHistory, PatientKey, SourceRef, normalize_observation,
)

TRIGGERS = {
    "worker_loss": "Exit the first worker immediately after it validates the first request, before the kernel.",
    "response_loss": "Drop the first computed response before sending its headers; retry on the other worker.",
    "duplicate_response": "Dispatch the first logical batch twice to two HTTP workers and validate both replies.",
    "partial_exhaustion": "After one batch succeeds, reply HTTP 503 to all three attempts at the next batch.",
    "no_compatible_worker": "Advertise an incompatible build during readiness; restore compatibility before retry.",
}
RETRY_CASES = {"partial_exhaustion", "no_compatible_worker"}
COMMAND = "python -B experiments/vht_replay/e4_faults.py --output <fresh-directory>"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, sort_keys=True, indent=2, allow_nan=False)
        handle.write("\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def workload():
    """Two logical batches of 32 + 1, each history has three synthetic events."""
    histories = []
    for i in range(33):
        key = PatientKey(FIXTURE_COHORT, f"fault-{i:02d}")
        deliveries = []
        for j, day in enumerate((90, 275, 420), 1):
            source = SourceRef(None, "e4-faults-v1", 3 * i + j, f"event-{i}-{j}")
            status = "TF-Tumor Free" if (i + j) % 3 else "WT-With Tumor"
            obs = normalize_observation(key, source, str(day), status)
            deliveries.append(Delivery(f"delivery-{i}-{j}", j, "add", obs))
        histories.append(PatientHistory(key, deliveries=tuple(deliveries)))
    spec = ReplaySpec(FIXTURE_COHORT, (180, 365), (NO_AGE_LIMIT, MAX_180_DAYS),
                      Operation.EVALUATE, arrival_cutoff=3)
    return spec, CohortInput(FIXTURE_COHORT, tuple(histories))


def _serve(channel, release, mode, alias, trace):
    """Instrument only this child process. The replay kernel is never replaced."""
    original_parse = worker.parse_batch_request
    original_send = worker.ReplayHandler._send_json
    calls = 0

    def log(event, payload):
        info = {key: payload[key] for key in ("job_key", "generation_id", "output_digest") if key in payload}
        with trace.open("a", encoding="utf-8") as stream:
            stream.write(canonical_json({"worker_alias": alias, "event": event, **info}) + "\n")

    def parse(request):
        nonlocal calls
        decoded = original_parse(request)
        calls += 1
        log("parsed", request)
        if mode == "worker_loss" and calls == 1:
            log("exit_before_compute", request)
            os._exit(25)
        return decoded

    def send(handler, status, value):
        if "ready" in value and mode == "no_compatible_worker" and not release.is_set():
            log("incompatible_health", value)
            value = {**value, "build_digest": "0" * 64}
        if "job_key" in value:
            if mode == "response_loss" and calls == 1:
                log("computed_then_disconnected", value)
                handler.connection.shutdown(socket.SHUT_RDWR)
                return
            if mode == "partial_exhaustion" and calls > 1 and not release.is_set():
                log("computed_then_503", value)
                return original_send(handler, 503, {"retryable": True})
            log("computed", value)
        return original_send(handler, status, value)

    worker.parse_batch_request = parse
    worker.ReplayHandler._send_json = send
    with worker.ReplayServer(("127.0.0.1", 0), "host-a", alias, {"127.0.0.1"}, 10) as server:
        channel.send(server.server_port)
        channel.close()
        server.serve_forever()


@contextmanager
def worker_process(directory, mode, alias):
    ctx = multiprocessing.get_context("spawn")
    release = ctx.Event()
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_serve, args=(writer, release, mode, alias, directory / f"{alias}.jsonl"))
    process.start()
    writer.close()
    try:
        require(reader.poll(15), "Worker failed to bind in time.")
        url = f"http://127.0.0.1:{reader.recv()}"
        yield url, process, release
    finally:
        reader.close()
        if process.is_alive():
            process.terminate()
        process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join()
        process.close()


def worker_trace(directory):
    return [json.loads(line) for path in sorted(directory.glob("*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines()]


def repeat_first_batch():
    original = coordinator._batches

    def injected(*args):
        for i, batch in enumerate(original(*args)):
            yield batch
            if i == 0:
                yield batch
    return patch.object(coordinator, "_batches", injected)


def execute(store, spec, inputs, config, retry_key=None):
    started = perf_counter()
    job = store.retry(retry_key) if retry_key else store.submit(spec, inputs, config)
    require(job["status"] == "pending", "Unexpected coalesced generation.")
    status = store.run_next()
    visible = store.status(job["generation_id"])
    duration = perf_counter() - started
    require(visible == status, "Status did not survive re-read.")
    attempt = {name: status.get(name) for name in (
        "generation_id", "status", "attempt", "error", "validated_patients", "execution")}
    attempt.update(wall_seconds=duration, action="retry" if retry_key else "submit",
                   complete_selector_count=len(store.list_generations(FIXTURE_COHORT)))
    return attempt


def preserve_failure(store, attempt, directory, share, case):
    """Snapshot the entire mutable record before retry(), not just its counters."""
    key = attempt["generation_id"]
    snapshot = directory / "attempt-01"
    snapshot.mkdir()
    raw = store.root / "cohort_jobs" / f"{key}.json"
    copy = snapshot / raw.name
    copy.write_bytes(raw.read_bytes())
    require(sha(copy) == sha(raw), "Snapshot mismatch.")
    status = json.loads(copy.read_text(encoding="utf-8"))["payload"]
    require(status == store.status(key) and status["status"] == "incomplete", "Invalid failure snapshot.")
    evidence = {"case": case, "trigger": TRIGGERS[case], "command_template": COMMAND,
                "original_job_sha256": sha(copy), "attempt": attempt, "worker_trace": worker_trace(directory)}
    save(snapshot / "index.json", evidence)
    public = share / f"{case}-attempt-01.json"
    save(public, evidence)
    return {"pre_retry_snapshot": public.name, "snapshot_sha256": sha(public),
            "original_job_sha256": sha(copy)}


def run_case(root, case, spec, inputs, reference):
    directory = root / "private" / case
    directory.mkdir()
    store = Coordinator(directory / "store")
    result = {"case": case, "trigger": TRIGGERS[case], "attempts": []}
    with ExitStack() as stack:
        url, first, release = stack.enter_context(worker_process(directory, case, "local-1"))
        urls = [url]
        if case not in RETRY_CASES:
            backup = stack.enter_context(worker_process(directory, "normal", "local-2"))
            urls.append(backup[0])
        config = ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, tuple(urls), parallel_workers=len(urls),
                                 batch_size=32, max_attempts=3, timeout=10)
        result["configured_workers"] = [f"local-{i + 1}" for i in range(len(urls))]
        with repeat_first_batch() if case == "duplicate_response" else nullcontext():
            attempt = execute(store, spec, inputs, config)
        result["attempts"].append(attempt)
        key = attempt["generation_id"]
        if case == "worker_loss":
            first.join(timeout=5)
            require(first.exitcode == 25, "First worker did not exit after request parsing.")
            result["first_worker_exit_code"] = first.exitcode
        if case in RETRY_CASES:
            result["retry_of"] = preserve_failure(store, attempt, directory, root / "share", case)
            expected = 32 if case == "partial_exhaustion" else 0
            require(attempt["validated_patients"] == expected and not attempt["complete_selector_count"],
                    "Partial work was published or the injection did not occur.")
            try:
                store.get_generation(key)
            except FileNotFoundError:
                result["direct_read_blocked_until_retry"] = True
            else:
                raise RuntimeError("Incomplete generation is directly readable.")
            failed = attempt["execution"]
            if case == "partial_exhaustion":
                require(failed["failed_attempts"] == 3 and failed["retries"] == 2,
                        "Retry bound was not exhausted as designed.")
            else:
                require("incompatible" in attempt["error"] and not failed["request_bytes"],
                        "Incompatible worker was not rejected before dispatch.")
            release.set()
            retry = execute(Coordinator(store.root), spec, inputs, config, retry_key=key)
            result["attempts"].append(retry)
            require(retry["generation_id"] == key and retry["attempt"] == 2,
                    "Explicit retry changed identity or attempt number.")
            require(sha(directory / "attempt-01" / f"{key}.json") == result["retry_of"]["original_job_sha256"],
                    "Preserved failed job changed after retry.")
        result["worker_trace_by_alias"] = worker_trace(directory)
    last = result["attempts"][-1]
    require(last["status"] == "complete" and last["complete_selector_count"] == 1,
            "Expected one complete publication.")
    stats = last["execution"]
    expected_failures = int(case in ("worker_loss", "response_loss"))
    require(stats["retries"] == stats["failed_attempts"] == expected_failures
            and stats["duplicate_replies"] == int(case == "duplicate_response"), "Incorrect recovery counters.")
    started = perf_counter()
    actual = Coordinator(store.root).get_generation(key)
    for name in ("generation_id", "manifest_digest", "specification", "input_manifest", "results_digest", "results"):
        require(canonical_json(actual[name]) == canonical_json(reference[name]), f"Canonical mismatch: {name}")
    expected_keys = {batch["job_key"]: batch["output_digest"] for batch in reference["execution"]["batches"]}
    require({batch["job_key"] for batch in stats["batches"]} == set(expected_keys),
            "Missing or unexpected batch identities.")
    for attempt in result["attempts"]:
        require(all(batch["job_key"] in expected_keys for batch in attempt["execution"]["batches"]),
                "Retry changed a logical batch identity.")
    for event in result["worker_trace_by_alias"]:
        if "job_key" in event:
            require(event["generation_id"] == key and event["job_key"] in expected_keys, "Trace identity mismatch.")
            if "output_digest" in event:
                require(event["output_digest"] == expected_keys[event["job_key"]], "Computed response mismatch.")
    if expected_failures:
        trigger = "exit_before_compute" if case == "worker_loss" else "computed_then_disconnected"
        lost, = [e for e in result["worker_trace_by_alias"] if e["event"] == trigger]
        recovered, = [b for b in stats["batches"] if b["job_key"] == lost["job_key"]]
        require([a["worker_alias"] for a in recovered["attempts"]] == ["local-1", "local-2"],
                "Expected failover with the same job key.")
    result.update(canonical_match=True, output_digest=actual["results_digest"],
                  unique_jobs=len(expected_keys), verified_rows=sum(len(p["rows"]) for p in actual["results"]["patients"]),
                  verification_seconds=perf_counter() - started)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="A fresh root; only share its share/ directory.")
    root = parser.parse_args().output.resolve()
    root.mkdir(exist_ok=False, parents=True)
    (root / "private").mkdir()
    spec, inputs = workload()
    baseline = Coordinator(root / "private" / "reference")
    ref = execute(baseline, spec, inputs, ExecutionConfig(parallel_workers=1))
    require(ref["status"] == "complete", "Sequential reference failed.")
    reference = baseline.get_generation(ref["generation_id"])
    metadata = {"version": "e4-faults-v1", "command_template": COMMAND, "scope": "one-host synthetic checks only",
                "clock": "submit/retry through run_next and visible status; excludes verification and worker startup",
                "bytes": "Known replay HTTP JSON bodies only; excludes readiness, headers and unknown partial bytes.",
                "trace_order": "Grouped by worker alias, chronological within each alias only.",
                "started_utc": datetime.now(timezone.utc).isoformat(), "script_sha256": sha(Path(__file__)),
                "coordinator_sha256": sha(Path(coordinator.__file__)), "build": worker.compatibility(),
                "workload": {"histories": len(inputs.histories), "synthetic_deliveries": 99,
                             "recipe": "e4-faults-v1, days 90/275/420; see workload()", "specification": spec.payload()},
                "reference": {k: reference[k] for k in ("generation_id", "manifest_digest", "results_digest")},
                "reference_coverage_sha256": digest(reference["results"]["summary"]), "triggers": TRIGGERS}
    save(root / "share" / "protocol.json", metadata)
    rows = []
    for case in TRIGGERS:
        result = run_case(root, case, spec, inputs, reference)
        save(root / "share" / f"{case}.json", result)
        for attempt in result["attempts"]:
            stats = attempt["execution"]
            rows.append({"case": case, **{k: v for k, v in attempt.items() if k != "execution"},
                         **{k: stats[k] for k in ("retries", "failed_attempts", "failed_batches", "duplicate_replies",
                                                  "request_bytes", "response_bytes", "workers")},
                         "canonical_match": result["canonical_match"] if attempt["status"] == "complete" else None})
        print(case, "passed")
    save(root / "share" / "summary.json", rows)


if __name__ == "__main__":
    main()
