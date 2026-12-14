"""T9: benchmark the frozen coordinator. No participant-level stores are shared."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import itertools
import json
import multiprocessing as mp
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "database/src"))

from lakehouse_poc.vht_replay.cohort import ReplaySpec, Operation, generation_identity
from lakehouse_poc.vht_replay.coordinator import Coordinator, ExecutionConfig, ExecutionMode, check_worker
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, LUAD
from lakehouse_poc.vht_replay.worker import ReplayServer, compatibility, private_address
from e4_workloads import build_base, build_target, validate_result_references
from e4_hosts import host_info, bundle, verify_inventory

FROZEN = "c2ecc315da8c6392692bf156704587ae478b1f12"
CONFIG = json.loads((HERE / "benchmark.json").read_bytes())
SPEC = ReplaySpec(LUAD, tuple(CONFIG["cutoffs"]), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.EVALUATE)
LOCAL = list(CONFIG["executors"][:3])
PROFILE = { # 1x and 10x independent workload-size blocks; no changing cells mid-run.
    "native": ([1], [1, 10, 100], 5), "scale-check": ([10], [1, 100], 1),
    "scaled": ([10], [1, 10, 100], 5), "smoke": ([1], [1], 1),
    "minimum": ([1, 10], [1, 100], 5), "grid": ([1, 10], [1, 10, 100], 5),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def identity():
    files = ("database/src/lakehouse_poc", "experiments/vht_replay/oracle.json",
             "experiments/vht_replay/benchmark.json", "experiments/vht_replay/check_distributed.py",
             "ML/survival_demo/data/raw/" + ARCHIVE_NAME)
    git("merge-base", "--is-ancestor", FROZEN, "HEAD")
    require(not git("diff", "--name-only", FROZEN, "--", *files), "Frozen replay paths changed.")
    require(not git("status", "--porcelain", "--untracked-files=all", "--", *files),
            "Frozen input, executable or acceptance code is dirty.")
    archive_hash = sha(ROOT / files[-1])
    require(archive_hash == json.loads((HERE / "oracle.json").read_bytes())["archive_sha256"],
            "Frozen LUAD archive failed SHA-256.")
    scripts = ["run_e4.py", "e4_workloads.py", "e4_hosts.py", "benchmark.json", "oracle.json", "check_distributed.py"]
    return {"frozen_revision": FROZEN, "checkout": git("rev-parse", "HEAD"),
            "replay_git_tree": git("rev-parse", "HEAD:database/src/lakehouse_poc/vht_replay"),
            "coordinator_sha256": sha(ROOT / files[0] / "vht_replay/coordinator.py"),
            "archive_sha256": archive_hash, "compatibility": compatibility(),
            "script_sha256": {name: sha(HERE / name) for name in scripts}}


def schedule(profile, remote):
    sizes, rates, repetitions = PROFILE[profile]
    executors = CONFIG["executors"] if remote else LOCAL
    rows = []
    for size in sizes:
        rng = random.Random(CONFIG["seed"] + size)
        for rep in range(1, repetitions + 1):
            pairs = list(itertools.product(rates, executors))
            rng.shuffle(pairs)
            for pct, executor in pairs:
                # Match within block; alternate which replay mode runs first.
                reverse = (rep + rates.index(pct) + executors.index(executor)) % 2
                for replay in CONFIG["replay_modes"][::-1 if reverse else 1]:
                    rows.append(dict(order=len(rows)+1, multiplier=size, percent=pct,
                                     executor=executor, replay=replay, repetition=rep))
    return rows


def _serve(alias, pipe):
    with ReplayServer(("127.0.0.1", 0), "host-a", alias, {"127.0.0.1"}, 10) as server:
        pipe.send(server.server_port)
        pipe.close()
        server.serve_forever()


@contextmanager
def worker(alias):
    ctx = mp.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_serve, args=(alias, writer))
    process.start()
    writer.close()
    try:
        require(reader.poll(20), "Local HTTP server did not start.")
        yield "http://127.0.0.1:" + str(reader.recv())
    finally:
        reader.close()
        if process.is_alive():
            process.terminate()
        process.join(10)
        if process.is_alive():
            process.kill()
            process.join()


def configs(stack, remote):
    workers = tuple(stack.enter_context(worker("local-" + str(i))) for i in (1, 2))
    options = dict(batch_size=CONFIG["batch_size"], parallel_workers=CONFIG["parallel_workers"])
    out = {"sequential": ExecutionConfig(parallel_workers=1, batch_size=options["batch_size"]),
           "local_processes": ExecutionConfig(ExecutionMode.PROCESSES, **options),
           "same_host_http_control": ExecutionConfig(ExecutionMode.SAME_HOST_HTTP, workers, **options)}
    if remote:
        require(not private_address(urlsplit(remote).hostname).is_loopback, "A second loopback is not a second host.")
        out["two_host_http"] = ExecutionConfig(ExecutionMode.TWO_HOST_HTTP, (workers[0], remote), **options)
    return out


def preflight(root, config, remote_inventory):
    ready = [check_worker(u, config.timeout) for u in config.workers]
    require(all(h["ready"] for h in ready), "Not all workers are compatible and ready.")
    if config.mode == ExecutionMode.TWO_HOST_HTTP:
        require([h["host_alias"] for h in ready] == ["host-a", "host-b"], "Expected host-a and host-b.")
        require(ready[1]["python_version"] == remote_inventory["host"]["python_version"], "Remote Python mismatch.")
    args = [sys.executable, "-B", str(HERE / "check_distributed.py"), "--mode", config.mode,
            "--output", str(root / "private" / "preflight" / config.mode)]
    for endpoint in config.workers:
        args += ["--worker", endpoint]
    env = {**os.environ, "PYTHONPATH": str(ROOT / "database/src"), "PYTHONUTF8": "1"}
    result = subprocess.run(args, cwd=ROOT, env=env, text=True, capture_output=True)
    if result.returncode:
        (root / "private" / "preflight-error.txt").write_text(result.stderr, encoding="utf-8")
        raise ValueError("Functional comparison failed; inspect private/preflight-error.txt.")
    records = [json.loads(s) for s in result.stdout.splitlines() if s.startswith("{")]
    require(len(records) == 5, "Unexpected acceptance log.")
    return {"readiness": ready, "acceptance": records}


class TimedCoordinator(Coordinator):
    """Only observe returns. No monkey-patching of the replay or persistence implementation."""
    published = None
    claimed = None

    def _run_job(self, job):
        self.claimed = time.perf_counter()
        return super()._run_job(job)

    def _commit(self, kind, key, payload, **kw):
        result = super()._commit(kind, key, payload, **kw)
        if kind == "cohort_generations":
            self.published = time.perf_counter()
        return result


def compare(generation, reference, n, k, selective, cfg, base_id):
    r, stats = generation["replay"], generation["execution"]
    processed = k if selective else n
    checks = {
        "specification": generation["specification"] == reference["specification"] == SPEC.payload(),
        "source": generation["input_manifest"] == reference["input_manifest"]
                  and generation["manifest_digest"] == reference["manifest_digest"] == stats["input_digest"],
        "identity": generation["generation_id"] == reference["generation_id"],
        "digest": generation["results_digest"] == reference["results_digest"] == stats["output_digest"],
        "rows": canonical_json(generation["results"]["patients"]) == canonical_json(reference["results"]["patients"]),
        "coverage": canonical_json(generation["results"]["summary"]) == canonical_json(reference["results"]["summary"]),
        "whole_result": canonical_json(generation["results"]) == canonical_json(reference["results"]),
        "work": r["processed"] == stats["processed_patients"] == processed
                and r["reused"] == stats["reused_patients"] == n - processed and r["removed"] == 0
                and r["base_generation_id"] == (base_id if selective else None)
                and (not selective or (r["changed"] == k and not r["invalidated"])),
        "runtime": stats["mode"] == cfg.mode and stats["build_digest"] == compatibility()["build_digest"]
                   and stats["patient_count"] == n and len(generation["results"]["patients"]) == n,
        "batch_totals": sum(b["patients"] for b in stats["batches"]) == processed
                        and sum(b["rows"] for b in stats["batches"]) == 4 * processed,
        "no_fault": not any(stats[x] for x in ("retries", "failed_attempts", "failed_batches", "duplicate_replies")),
    }
    if cfg.workers:
        workers_needed = min(len(stats["batches"]), len(cfg.workers))
        checks["http_participation"] = (stats["worker_count"] == workers_needed and
            len(stats["readiness"]) == len(cfg.workers) and all(h["ready"] for h in stats["readiness"]) and
            (cfg.mode != ExecutionMode.TWO_HOST_HTTP or len(stats["host_aliases"]) == workers_needed))
    return checks


def reference(path, inputs):
    store = Coordinator(path)
    job = store.submit(SPEC, inputs, ExecutionConfig(parallel_workers=1))
    require(job["status"] == "pending" and store.run_next()["status"] == "complete", "Reference failed.")
    g = store.get_generation(job["generation_id"])
    require(g["replay"]["processed"] == len(inputs.histories) and not g["replay"]["reused"], "Reference coalesced.")
    validate_result_references(inputs, g["results"])
    return g


def signature(g):
    return {key: g[key] for key in ("generation_id", "manifest_digest", "results_digest")}


def run_one(path, target, ref, cfg, base_path, base_id, k, cell):
    single = cell["replay"] == "selective"
    if single:
        shutil.copytree(base_path, path)
    else:
        path.mkdir(parents=True, exist_ok=False)
    store = TimedCoordinator(path)
    key = ref["generation_id"]
    require(not store._path("cohort_generations", key).exists(), "Already completed: would bypass execution.")
    n = len(target.histories)
    record = {**cell, "started_utc": now(), "reference": signature(ref), "n": n, "k": k,
              "load_before_1m_5m_15m": list(os.getloadavg()) if hasattr(os, "getloadavg") else None}
    start = time.perf_counter()
    job = store.submit(SPEC, target, cfg, base_generation_id=base_id if single else None)
    admitted = time.perf_counter()
    require(job["status"] == "pending" and job["generation_id"] == key, "Coalesced or wrong job.")
    status = store.run_next()
    returned = time.perf_counter()
    record.update(status=status["status"], admission_seconds=admitted-start,
                  queue_seconds=store.claimed-admitted, return_seconds=returned-start,
                  execution=status.get("execution"), finished_utc=now(), valid=False)
    if status["status"] != "complete" or store.published is None:
        record.update(error=status.get("error", "Missing publication"), checks={})
        return record
    wall = store.published - start
    verify = time.perf_counter()
    actual = store.get_generation(key)
    checks = compare(actual, ref, n, k, single, cfg, base_id)
    checks["publication"] = sum(x["generation_id"] == key for x in store.list_generations(LUAD)) == 1
    vtime = time.perf_counter() - verify
    stats = actual["execution"]
    record.update(actual=signature(actual), valid=all(checks.values()), checks=checks,
                  execution=stats, work=actual["replay"], wall_seconds=wall,
                  post_publication_seconds=returned-store.published, verify_seconds=vtime,
                  roster_per_second=n/wall, changed_per_second=k/wall,
                  processed_per_second=stats["processed_patients"]/wall,
                  single_batch=len(stats["batches"]) == 1,
                  two_hosts_contributed=len(stats["host_aliases"]) == 2,
                  observed_inputs=sum(b["input_observations"] for b in stats["batches"]),
                  policy_scopes=len(actual["results"]["summary"]))
    return record


def run_size(root, size, cells, configs_by_name, keep):
    private, public = root / "private", root / "share"
    tag = f"x{size}"
    base = build_base(size)
    base_path = private / f"{tag}-base"
    base_ref = reference(base_path, base)
    write(public / "references" / f"{tag}-base.json",
          {**signature(base_ref), "coverage": base_ref["results"]["summary"]})
    targets = {}
    for rate in sorted({c["percent"] for c in cells}):
        target, meta = build_target(base, rate, CONFIG["seed"])
        affected = meta.pop("affected_ids")
        meta["affected_ids_digest"] = digest(affected)
        name = f"{tag}-p{rate}"
        write(private / "affected" / f"{name}.json", {"affected_ids": affected})
        write(public / "workloads" / f"{name}.json", meta)
        ref = reference(private / f"{name}-reference", target)
        require(ref["manifest_digest"] == meta["target_manifest_digest"] and
                base_ref["manifest_digest"] == meta["base_manifest_digest"] and
                ref["generation_id"] == generation_identity(meta["target_manifest_digest"], SPEC.payload()),
                "Input identity mismatch.")
        write(public / "references" / f"{name}.json", {**signature(ref), "coverage": ref["results"]["summary"]})
        targets[rate] = (target, ref, meta["changed_count"])
    for mode, cfg in configs_by_name.items():
        name = f"warm-{tag}-{mode}"
        record = run_one(private / name, base, base_ref, cfg, None, None, 0,
                         dict(multiplier=size, percent=0, executor=mode, replay="full", repetition=0, order=0))
        write(public / "warmups" / f"{name}.json", record)
        require(record["valid"], f"Warm-up mismatch: {name}, see retained evidence.")
        if not keep:
            shutil.rmtree(private / name)
    for cell in cells:
        target, ref, changed = targets[cell["percent"]]
        name = "trial-%04d" % cell["order"]
        path = private / name
        try:
            record = run_one(path, target, ref, configs_by_name[cell["executor"]], base_path,
                             base_ref["generation_id"], changed, cell)
        except Exception as exc:
            write(public / "trials" / f"{name}.json", {**cell, "valid": False, "status": "exception",
                  "error_class": type(exc).__name__, "reference": signature(ref)})
            raise
        write(public / "trials" / f"{name}.json", record)
        require(record["valid"], f"Trial {name} failed: see retained evidence.")
        print(name, tag, cell["percent"], cell["executor"], cell["replay"],
              round(record["wall_seconds"], 3), "s", flush=True)
        if not keep:  # Remove only this fresh, verified disposable trial store.
            shutil.rmtree(path)


def run(args):
    root, remote = args.output.resolve(), args.remote_worker
    require(all((remote, args.remote_inventory, args.link, args.confirm_two_hosts)) or
            not any((remote, args.remote_inventory, args.link, args.confirm_two_hosts)),
            "Two-host runs require --remote-worker, --remote-inventory, --link and --confirm-two-hosts.")
    root.mkdir(exist_ok=False, parents=True)
    (root / "private").mkdir()
    public = root / "share"
    build = identity()
    worker_info = bundle(root / "private" / "transfer")
    require(worker_info["build_digest"] == build["compatibility"]["build_digest"], "Unexpected imported worker.")
    inventory = None
    if remote:
        inventory = json.loads(args.remote_inventory.read_bytes())
        verify_inventory(worker_info, inventory)
    plan = schedule(args.profile, bool(remote))
    planned = {(r["multiplier"], r["percent"], r["executor"], r["replay"], r["repetition"]) for r in plan}
    grid = set(itertools.product(CONFIG["history_multipliers"], CONFIG["change_percentages"],
                                 CONFIG["executors"], CONFIG["replay_modes"],
                                 range(1, CONFIG["trials_per_configuration"] + 1)))
    require(len(planned) == len(plan) and planned <= grid, "Trial plan not a subset of benchmark.json.")
    manifest = dict(schema_version=1, protocol="T9-replay-v1", profile=args.profile, created_utc=now(),
                    source=build, host_a=host_info(), host_b=inventory, worker_bundle=worker_info,
                    topology=args.link or "single host; two independent loopback server processes",
                    competing_work=args.load_note, specification=SPEC.payload(), spec_digest=digest(SPEC.payload()),
                    pinned_config=CONFIG, order=plan, order_digest=digest(plan),
                    omitted_dimensions=["multiplier", "percent", "executor", "replay", "repetition", "reason"],
                    omitted=[[*p, "second physical host not configured" if p[2]=="two_host_http" and not remote
                              else f"outside preselected {args.profile} profile"] for p in sorted(grid - planned)],
                    timing="perf_counter: submit entry through return of the generation-manifest commit; "
                           "run_next return and explicit read-back/canonical verification timed separately.",
                    preparation="Fresh root per trial; pre-verified base copied before selective timing. "
                                "Full replay starts empty. No added sleep or cache flush. "
                                "One untimed full base per size/executor; HTTP processes persistent; "
                                "spawn pool recreated per generation; functional checks and references excluded.",
                    order_design="By size, repetition, seeded shuffled (percent, executor) pairs, alternating replay order.",
                    retained_stores=args.keep_stores)
    write(public / "plan.json", manifest)
    print(f"Plan pinned: {len(plan)} trials, {len(grid-planned)} exclusions. Running functional preflight.", flush=True)
    with ExitStack() as stack:
        cfgs = configs(stack, remote)
        for mode, cfg in cfgs.items():
            if mode != "sequential":
                write(public / "preflight" / f"{mode}.json", preflight(root, cfg, inventory))
        for size in PROFILE[args.profile][0]:
            print(f"Preflight passed. Preparing {size}x references and warm-ups.", flush=True)
            run_size(root, size, [c for c in plan if c["multiplier"] == size], cfgs, args.keep_stores)
    write(public / "complete.json", dict(completed_utc=now(), trials=len(plan), plan_sha256=sha(public / "plan.json"),
          files={p.relative_to(public).as_posix(): sha(p) for p in sorted(public.rglob("*.json"))}))
    print(f"Verified {len(plan)} trials. Aggregate evidence: {public}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True, help="New directory, preferably under data/.")
    p.add_argument("--profile", choices=PROFILE, default="grid")
    p.add_argument("--load-note", default="Competing work not assessed; no claim of exclusive host use.")
    p.add_argument("--keep-stores", action="store_true", help="Retain even successful patient-level trial stores locally.")
    p.add_argument("--remote-worker", help="Private IPv4 HTTP URL on the verified second physical host.")
    p.add_argument("--remote-inventory", type=Path)
    p.add_argument("--link", choices=("wired", "wireless", "mixed"))
    p.add_argument("--confirm-two-hosts", action="store_true", help="Operator confirms physical separation.")
    run(p.parse_args())
