"""Verify T6 against local worker processes and the frozen replay references."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest

from lakehouse_poc.vht_replay import coordinator, worker
from lakehouse_poc.vht_replay.cohort import CohortInput, CutoffRule, Operation, ReplaySpec, assemble_results, replay_batch
from lakehouse_poc.vht_replay.coordinator import Coordinator, ExecutionConfig, ExecutionMode, validate_batch_response
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import FIXTURE_COHORT, LUAD
from lakehouse_poc.vht_replay.records import WriterBusy
from test_cohort import fixture_history


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def workers(tmp_path_factory):
    processes = []
    root = tmp_path_factory.mktemp("workers")

    def launch(alias, hook="", host="host-a"):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        command = [sys.executable, "-B"]
        if hook:
            command += ["-c", "from lakehouse_poc.vht_replay import worker\n" + hook + "\nworker.main()"]
        else:
            command += ["-m", "lakehouse_poc.vht_replay.worker"]
        env = {**os.environ, "PYTHONPATH": str(ROOT / "database/src")}
        with (root / f"{alias}.txt").open("w") as log:
            process = subprocess.Popen(
                [*command, "--port", str(port), "--worker-alias", alias, "--host-alias", host],
                cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
        processes.append(process)
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if coordinator.check_worker(url, 0.2)["ready"]:
                return url, process
            if process.poll() is not None:
                break
            time.sleep(0.05)
        pytest.fail((root / f"{alias}.txt").read_text())

    yield launch
    for process in processes:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)


@pytest.fixture(scope="module")
def http_workers(workers):
    return tuple(workers(alias)[0] for alias in ("loopback-1", "loopback-2"))


@pytest.fixture
def controlled():
    spec = ReplaySpec(FIXTURE_COHORT, (10, 365), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.EVALUATE, arrival_cutoff=3)
    base = CohortInput(FIXTURE_COHORT, tuple(fixture_history(pid) for pid in ("keep", "edit", "remove")))
    target = CohortInput(FIXTURE_COHORT, (fixture_history("new"), fixture_history("keep"), fixture_history("edit", correction=True)))
    return spec, base, target


def _drain_coordinator_process(root):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "database/src")}
    completed = subprocess.run(
        [sys.executable, "-B", "-m", "lakehouse_poc.vht_replay.coordinator", "--root", str(root), "--once"],
        env=env, capture_output=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stderr.decode()


def _complete(root, spec, inputs, config, *, base=None):
    store = Coordinator(root)
    pending = store.submit(spec, inputs, config, base_generation_id=base)
    assert pending["status"] == "pending"
    if config.mode == ExecutionMode.PROCESSES:
        # Streamlit's AppTest can leave its app installed as __main__ in pytest.
        # Exercise Windows spawn through the actual standalone coordinator entry point.
        _drain_coordinator_process(root)
        status = store.status(pending["generation_id"])
    else:
        status = Coordinator(root).run_next()
    assert status["status"] == "complete", status.get("error")
    return store.get_generation(status["generation_id"])


@pytest.mark.parametrize("operation", ["fixed", "first_usable"])
def test_frozen_native_equivalence(tmp_path, http_workers, luad, oracle, operation):
    inputs = CohortInput.from_luad(luad)
    spec = ReplaySpec(LUAD, (180, 365), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.EVALUATE)
    if operation == "first_usable":
        spec = replace(spec, cutoffs=(), policies=(NO_AGE_LIMIT,), cutoff_rule=CutoffRule.FIRST_USABLE)
    reference = assemble_results(spec, inputs.manifest(), replay_batch(spec, inputs.histories)["patient_results"])
    configs = (ExecutionConfig(), ExecutionConfig(ExecutionMode.PROCESSES),
               ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, http_workers))
    for config in configs:
        generation = _complete(tmp_path / config.mode, spec, inputs, config)
        assert generation["manifest_digest"] == digest(inputs.manifest())
        assert generation["results_digest"] == digest(reference)
        assert canonical_json(generation["results"]) == canonical_json(reference)
        stats = generation["execution"]
        assert stats["processed_patients"] == oracle["clinical_patients"] == 585
        assert stats["worker_count"] >= 1 and stats["host_aliases"] == ["host-a"]
        assert stats["failed_attempts"] == stats["retries"] == 0
        assert stats["input_digest"] == generation["manifest_digest"] and stats["output_digest"] == digest(reference)
        assert 0 < stats["worker_seconds"] and stats["reduction_seconds"] > 0 and stats["persistence_seconds"] > 0
        if config.mode == ExecutionMode.SAME_HOST_HTTP:
            assert stats["request_bytes"] > 0 and stats["response_bytes"] > 0 and stats["worker_count"] == 2
        else:
            assert stats["request_bytes"] == stats["response_bytes"] == 0
        if operation == "first_usable":
            summary, = generation["results"]["summary"]
            expected = oracle["first_usable_day_arm"]
            assert [summary["patients"], summary["issued"], summary["evaluation"]["targets"], summary["evaluation"]["agreements"]
                    ] == [oracle["clinical_patients"], expected["issued"], expected["matched"], expected["agreements"]]
            assert generation["results_digest"] == "8e76d72303ef9eefb386604f440a839a3e6826b2a72f86c47c94a9ed649c6bf0"


def test_selective_equivalence_all_executors(tmp_path, http_workers, controlled):
    spec, base, target = controlled
    expected = _complete(tmp_path / "full", spec, target, ExecutionConfig())
    configs = (ExecutionConfig(), ExecutionConfig(ExecutionMode.PROCESSES),
               ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, http_workers))
    for config in configs:
        initial = _complete(tmp_path / config.mode, spec, base, config)
        selected = _complete(tmp_path / config.mode, spec, target, config, base=initial["generation_id"])
        assert selected["results"] == expected["results"]
        assert selected["generation_id"] == expected["generation_id"]
        assert selected["replay"]["processed"] == 2 and selected["replay"]["reused"] == 1
        assert selected["replay"]["removed"] == 1
        batch, = selected["execution"]["batches"]
        assert batch["patients"] == 2
        assert batch["input_digest"] == replay_batch(spec, target.histories[::2])["batch_input_digest"]


def test_worker_request_validation_and_native_equivalence(http_workers, controlled):
    spec, base, _ = controlled
    scope = worker.job_scope(spec, base.histories, digest(base.manifest()))
    request = worker.decode_json(worker.encode_json(worker.batch_request(scope, base.histories)))
    url = http_workers[0]
    reply, sent, received = coordinator._http_json(url, "/v1/replay-batch", 2, worker.encode_json(request))
    assert sent > 0 and received > 0
    assert reply.pop("host_alias") == "host-a"
    assert reply.pop("worker_alias") == "loopback-1"
    validate_batch_response(spec, base.histories, scope, reply)
    assert reply["patient_results"] == replay_batch(spec, base.histories)["patient_results"]
    for mutator, status in (
        (lambda r: r.update(wire_version=99), 409),
        (lambda r: r["specification"].update(versions={}), 409),
        (lambda r: r.update(build_digest="0" * 64), 409),
        (lambda r: r.update(batch_input_digest="0" * 64), 400),
        (lambda r: r.update(patient_inputs_digest="0" * 64), 400),
        (lambda r: r.update(job_key="0" * 64), 400),
        (lambda r: r.update(patient_inputs=[]), 400),
        (lambda r: r["specification"].update(operation="unknown"), 400),
        (lambda r: r["specification"]["policies"][0].update(policy_key="0" * 64), 400),
    ):
        changed = deepcopy(request)
        mutator(changed)
        with pytest.raises(coordinator.TransportError, match=f"HTTP {status}") as error:
            coordinator._http_json(url, "/v1/replay-batch", 2, worker.encode_json(changed))
        assert not error.value.retryable
    with pytest.raises(coordinator.TransportError, match="HTTP 400"):
        coordinator._http_json(url, "/v1/replay-batch", 2, b'{"a":1,"a":2}')


@pytest.mark.parametrize("mutation", ["digest", "missing", "extra", "duplicate", "stale", "versions", "scope", "row"])
def test_response_validation_prevents_publication(tmp_path, monkeypatch, http_workers, controlled, mutation):
    spec, inputs, _ = controlled
    original = coordinator._http_json

    def corrupt(url, path, timeout, body=None):
        response, sent, received = original(url, path, timeout, body)
        if body is None:
            return response, sent, received
        patients = response["patient_results"]
        if mutation == "digest":
            response["output_digest"] = "0" * 64
            return response, sent, received
        if mutation == "missing":
            patients.pop()
        elif mutation == "extra":
            patients[0]["patient_key"]["patient_id"] = "unexpected"
        elif mutation == "duplicate":
            patients[1] = patients[0]
        elif mutation == "stale":
            response["generation_id"] = "0" * 64
        elif mutation == "versions":
            response["versions"] = {}
        elif mutation == "scope":
            patients[0]["rows"][0]["cutoff_day"] = 10000
        elif mutation == "row":
            patients[0]["rows"][0]["bad_field"] = True
        response["output_digest"] = digest(patients)
        return response, sent, received

    monkeypatch.setattr(coordinator, "_http_json", corrupt)
    store = Coordinator(tmp_path)
    job = store.submit(spec, inputs, ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, http_workers))
    status = store.run_next()
    assert status["status"] == "incomplete" and status["validated_patients"] == 0
    assert status["execution"]["failed_batches"] == status["execution"]["failed_attempts"] == 1
    assert status["execution"]["retries"] == 0
    assert store.list_generations(FIXTURE_COHORT) == []
    with pytest.raises(FileNotFoundError):
        store.get_generation(job["generation_id"])


def test_real_worker_loss_after_dispatch_fails_over(tmp_path, workers, http_workers, controlled):
    crashed_url, process = workers("crash", """
import os
def crash(*args):
    os._exit(25)
worker.timed_batch = crash
""")
    spec, inputs, _ = controlled
    config = ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, (crashed_url, http_workers[0]), max_attempts=2)
    generation = _complete(tmp_path, spec, inputs, config)
    assert process.wait(timeout=5) == 25
    stats = generation["execution"]
    batch, = stats["batches"]
    assert [attempt["worker_alias"] for attempt in batch["attempts"]] == ["crash", "loopback-1"]
    assert stats["failed_attempts"] == stats["retries"] == 1
    assert generation["results"]["patients"] == replay_batch(spec, inputs.histories)["patient_results"]


@pytest.mark.parametrize("failure", ["response_loss", "service_unavailable"])
def test_same_job_retry_after_real_worker_computation(tmp_path, workers, controlled, failure):
    trace = tmp_path / "jobs.txt"
    lost_response = 'self.connection.shutdown(2)' if failure == "response_loss" else 'send(self, 503, {"retryable": True})'
    url, _ = workers(failure, f"""
send = worker.ReplayHandler._send_json
calls = []
def intercept(self, status, value):
    if "job_key" in value:
        calls.append(value["job_key"])
        if len(calls) == 2:
            with open({str(trace)!r}, "w") as trace:
                trace.write("\\n".join(calls))
        if len(calls) == 1:
            {lost_response}
            return
    return send(self, status, value)
worker.ReplayHandler._send_json = intercept
""")
    spec, inputs, _ = controlled
    config = ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, (url,), max_attempts=2)
    generation = _complete(tmp_path, spec, inputs, config)
    stats = generation["execution"]
    batch, = stats["batches"]
    assert trace.read_text().splitlines() == [batch["job_key"], batch["job_key"]]
    assert stats["failed_attempts"] == stats["retries"] == 1
    assert len(Coordinator(tmp_path).list_generations(FIXTURE_COHORT)) == 1


def test_retry_exhaustion_and_explicit_retry(tmp_path, workers, controlled):
    url, _ = workers("temporarily-busy", """
send = worker.ReplayHandler._send_json
calls = 0
def busy(self, status, value):
    global calls
    if "job_key" in value:
        calls += 1
        if calls <= 2:
            return send(self, 503, {"retryable": True})
    return send(self, status, value)
worker.ReplayHandler._send_json = busy
""")
    spec, inputs, _ = controlled
    store = Coordinator(tmp_path)
    config = ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, (url,), max_attempts=2)
    key = store.submit(spec, inputs, config)["generation_id"]
    first = store.run_next()
    assert first["status"] == "incomplete" and first["execution"]["failed_attempts"] == 2
    assert first["execution"]["retries"] == 1 and not store.list_generations(FIXTURE_COHORT)
    assert store.run_next() is None
    assert store.submit(spec, inputs)["status"] == "incomplete"
    assert Coordinator(tmp_path).retry(key)["status"] == "pending"
    second = Coordinator(tmp_path).run_next()
    assert second["status"] == "complete" and second["attempt"] == 2
    assert first["execution"]["batches"][0]["job_key"] == second["execution"]["batches"][0]["job_key"]
    assert len(store.list_generations(FIXTURE_COHORT)) == 1


def test_duplicate_replies_are_counted_once(tmp_path, http_workers, monkeypatch, controlled):
    original = coordinator._batches

    def repeat(*args):
        for batch in original(*args):
            yield batch
            yield batch

    monkeypatch.setattr(coordinator, "_batches", repeat)
    spec, inputs, _ = controlled
    config = ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, http_workers)
    generation = _complete(tmp_path, spec, inputs, config)
    assert generation["execution"]["duplicate_replies"] == 1
    assert len(generation["results"]["patients"]) == len(inputs.histories)
    assert len(Coordinator(tmp_path).list_generations(FIXTURE_COHORT)) == 1


def test_incompatible_health_stops_dispatch(tmp_path, http_workers, monkeypatch, controlled):
    original = coordinator._http_json

    def incompatible(url, path, timeout, body=None):
        assert body is None, "Batch dispatched to an incompatible worker"
        health, sent, received = original(url, path, timeout)
        return {**health, "build_digest": "0" * 64}, sent, received

    monkeypatch.setattr(coordinator, "_http_json", incompatible)
    spec, inputs, _ = controlled
    store = Coordinator(tmp_path)
    store.submit(spec, inputs, ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, http_workers))
    job = store.run_next()
    assert job["status"] == "incomplete" and "incompatible" in job["error"]
    assert job["execution"]["request_bytes"] == 0


def test_two_host_mode_routes_distinct_aliases_in_loopback_simulation(tmp_path, workers, http_workers, controlled):
    simulated_host_b, _ = workers("simulated-remote", host="host-b")
    spec, inputs, _ = controlled
    config = ExecutionConfig(ExecutionMode.TWO_HOST_HTTP, (http_workers[0], simulated_host_b), batch_size=1)
    generation = _complete(tmp_path, spec, inputs, config)
    assert generation["execution"]["host_aliases"] == ["host-a", "host-b"]
    assert generation["execution"]["worker_count"] == 2
    assert generation["results"]["patients"] == replay_batch(spec, inputs.histories)["patient_results"]


def test_restart_reruns_uncommitted_batches_with_same_keys(tmp_path, controlled):
    spec, inputs, _ = controlled
    store = Coordinator(tmp_path)
    config = ExecutionConfig(ExecutionMode.SEQUENTIAL, batch_size=1)
    pending = store.submit(spec, inputs, config)
    key = pending["generation_id"]
    code = """
import os
import sys
from lakehouse_poc.vht_replay.coordinator import Coordinator
class ExitAfterBatch(Coordinator):
    def _save_job(self, job):
        super()._save_job(job)
        if job["validated_patients"] == 1:
            os._exit(25)
ExitAfterBatch(sys.argv[1]).run_next()
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "database/src")}
    interrupted = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path)], env=env, timeout=15)
    assert interrupted.returncode == 25
    assert store.status(key)["status"] == "pending" and store.status(key)["validated_patients"] == 1
    assert not store.list_generations(FIXTURE_COHORT)
    resumed = Coordinator(tmp_path).run_next()
    assert resumed["status"] == "complete" and resumed["attempt"] == 2
    assert resumed["execution"]["recovered_pending"]
    first_key = worker.job_scope(spec, inputs.histories[:1], pending["manifest_digest"])["job_key"]
    assert resumed["execution"]["batches"][0]["job_key"] == first_key
    assert len(store.list_generations(FIXTURE_COHORT)) == 1


def test_duplicate_submissions_and_simultaneous_drains_publish_once(tmp_path, controlled):
    spec, inputs, _ = controlled
    store = Coordinator(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        submissions = list(pool.map(lambda _: Coordinator(tmp_path).submit(spec, inputs), range(4)))
        assert len({job["generation_id"] for job in submissions}) == 1
        assert len(store.list_jobs(FIXTURE_COHORT)) == 1

        def drain(_):
            try:
                return Coordinator(tmp_path).run_next()
            except WriterBusy:
                return None

        results = list(pool.map(drain, range(4)))
    assert sum(result is not None for result in results) == 1
    key = submissions[0]["generation_id"]
    assert store.submit(spec, inputs, ExecutionConfig(ExecutionMode.PROCESSES))["status"] == "complete"
    assert store.retry(key)["status"] == "complete"
    assert len(store.list_generations(FIXTURE_COHORT)) == 1


def test_exhaustion_after_partial_validation_does_not_publish(tmp_path, monkeypatch, http_workers, controlled):
    original = coordinator._http_json
    spec, inputs, _ = controlled
    rejected = inputs.histories[1].patient_key.patient_id

    def unavailable(url, path, timeout, body=None):
        if body and worker.decode_json(body)["patient_inputs"][0]["patient_key"]["patient_id"] == rejected:
            raise coordinator.TransportError("Simulated worker unavailable", True)
        return original(url, path, timeout, body)

    monkeypatch.setattr(coordinator, "_http_json", unavailable)
    config = ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, http_workers, batch_size=1, parallel_workers=1, max_attempts=2)
    store = Coordinator(tmp_path)
    store.submit(spec, inputs, config)
    status = store.run_next()
    assert status["status"] == "incomplete" and status["validated_patients"] == 1
    assert not store.list_generations(FIXTURE_COHORT)


def test_coordinator_cli_drains_windows_spawn_process_pool(tmp_path, controlled):
    spec, inputs, _ = controlled
    store = Coordinator(tmp_path)
    job = store.submit(spec, inputs, ExecutionConfig(ExecutionMode.PROCESSES, batch_size=1))
    _drain_coordinator_process(tmp_path)
    assert store.status(job["generation_id"])["status"] == "complete", store.status(job["generation_id"])
