"""Verify T6 once on the frozen LUAD grid and first-usable-day reference arm."""

import argparse
import json
from pathlib import Path

from lakehouse_poc.vht_replay.cohort import CohortInput, CutoffRule, Operation, ReplaySpec
from lakehouse_poc.vht_replay.coordinator import Coordinator, ExecutionConfig, ExecutionMode
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT
from lakehouse_poc.vht_replay.identity import canonical_json
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, LUAD, load_luad_archive


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="A fresh directory for immutable acceptance results.")
    parser.add_argument("--mode", type=ExecutionMode, choices=tuple(ExecutionMode)[1:], required=True)
    parser.add_argument("--worker", action="append", default=[], help="Repeat once per HTTP worker URL.")
    parser.add_argument("--host-alias", default="host-a")
    args = parser.parse_args()
    try:
        config = ExecutionConfig(args.mode, tuple(args.worker), host_alias=args.host_alias)
        args.output.mkdir(parents=True, exist_ok=False)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    oracle = json.loads((Path(__file__).parent / "oracle.json").read_text(encoding="utf-8"))
    archive = ROOT / "ML/survival_demo/data/raw" / ARCHIVE_NAME
    inputs = CohortInput.from_luad(load_luad_archive(archive))
    if inputs.luad_import.archive_sha256 != oracle["archive_sha256"]:
        raise SystemExit("Frozen archive differs from the oracle.")
    specs = {
        "fixed-grid": ReplaySpec(LUAD, (180, 365), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.EVALUATE),
        "first-usable-day": ReplaySpec(LUAD, (), (NO_AGE_LIMIT,), Operation.EVALUATE, CutoffRule.FIRST_USABLE),
    }
    for arm, spec in specs.items():
        generations = []
        for execution in (ExecutionConfig(host_alias=args.host_alias), config):
            store = Coordinator(args.output / execution.mode)
            job = store.submit(spec, inputs, execution)
            status = store.run_next()
            if status["status"] != "complete":
                raise SystemExit(f"{arm} / {execution.mode}: {status['error']}")
            generation = store.get_generation(job["generation_id"])
            generations.append(generation)
            stats = generation["execution"]
            if execution.mode == ExecutionMode.TWO_HOST_HTTP and len(stats["host_aliases"]) != 2:
                raise SystemExit(f"{arm}: two distinct host aliases did not produce validated results.")
            if execution.mode == ExecutionMode.SAME_HOST_HTTP and stats["worker_count"] != len(execution.workers):
                raise SystemExit(f"{arm}: some configured local workers produced no validated results.")
            print(json.dumps({"arm": arm, "mode": execution.mode, "generation_id": job["generation_id"],
                              "input_digest": stats["input_digest"], "output_digest": stats["output_digest"],
                              "patient_count": stats["patient_count"], "worker_count": stats["worker_count"],
                              "host_aliases": stats["host_aliases"], "request_bytes": stats["request_bytes"],
                              "response_bytes": stats["response_bytes"], "retries": stats["retries"]}))
        sequential, measured = generations
        if (sequential["generation_id"] != measured["generation_id"]
                or sequential["results_digest"] != measured["results_digest"]
                or canonical_json(sequential["results"]) != canonical_json(measured["results"])):
            raise SystemExit(f"{arm}: canonical results differ from sequential replay.")
        if arm == "first-usable-day":
            summary, = measured["results"]["summary"]
            expected = oracle["first_usable_day_arm"]
            observed = {"issued": summary["issued"], "matched": summary["evaluation"]["targets"],
                        "agreements": summary["evaluation"]["agreements"]}
            if summary["patients"] != oracle["clinical_patients"] or observed != expected:
                raise SystemExit(f"{arm}: reference counts differ from the oracle.")
            print(json.dumps({"patients": summary["patients"], **observed}))
    print("Both canonical results match sequential replay and the first-usable-day counts match the oracle.")


if __name__ == "__main__":
    main()
