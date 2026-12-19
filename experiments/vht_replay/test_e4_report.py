"""Paired statistics, reporting boundaries and planned trial coverage."""

import json
from statistics import median

import pytest

from e4_report import checksum, load_run, placement_tables, summarize
from run_e4 import schedule


def test_grid_and_separate_smoke():
    plan = schedule("grid", remote=True)
    assert len(plan) == 240
    assert len({(r["multiplier"], r["percent"], r["executor"], r["repetition"], r["replay"])
                for r in plan}) == 240
    assert sum(r["executor"] == "two_host_http" for r in plan) == 60
    assert len(schedule("smoke", remote=True)) == 8
    for a, b in zip(plan[::2], plan[1::2]):
        assert a["replay"] != b["replay"]
        assert all(a[k] == b[k] for k in ("multiplier", "percent", "executor", "repetition"))


def test_statistics_keep_matching_and_placement_control(tmp_path):
    # Deliberately arrange skew so that a ratio of marginal medians would be wrong.
    rows = []
    for i, (whole, delta) in enumerate([(10, 5), (11, 1), (12, 6)], 1):
        for executor, factor in [("sequential", 1), ("same_host_http_control", 2), ("two_host_http", 3)]:
            for replay, time in [("full", whole), ("selective", delta)]:
                row = dict.fromkeys(("request_bytes response_bytes body_bytes remote_body_bytes roster_per_second "
                    "changed_per_second processed_per_second admission_seconds queue_seconds coordinator_seconds "
                    "worker_seconds reduction_seconds persistence_seconds progress_persistence_seconds "
                    "verify_seconds post_publication_seconds processed_patients reused_patients").split(), 0)
                row.update(order=len(rows)+1, multiplier=1, percent=1, executor=executor, replay=replay,
                           repetition=i, wall_seconds=time*factor, n=585, k=6, worker_count=1,
                           results_digest="same", two_hosts_contributed=False)
                rows.append(row)
    cells, _ = summarize(rows)
    cell = next(c for c in cells if c["executor"] == "two_host_http" and c["replay"] == "selective")
    assert cell["median_paired_speedup_vs_full"] == 2 != median([10, 11, 12]) / median([5, 1, 6])
    assert cell["median_paired_speedup_vs_loopback"] == pytest.approx(2/3)
    assert cell["trials_with_two_hosts"] == 0
    placement_tables(tmp_path, cells)
    assert "0.67 & 0/3" in (tmp_path / "placement.tex").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        summarize(rows + [rows[-1]])
    rows[-1]["results_digest"] = "different"
    with pytest.raises(ValueError, match="different outputs"):
        summarize(rows)


def test_partial_or_edited_evidence_is_not_a_completed_series(tmp_path):
    with pytest.raises(ValueError, match="complete.json"):
        load_run(tmp_path)
    plan = tmp_path / "plan.json"
    plan.write_text('{"order":[]}', encoding="utf-8")
    (tmp_path / "complete.json").write_text(json.dumps({"plan_sha256": checksum(plan),
        "files": {"plan.json": checksum(plan), "trials/trial-0001.json": "missing"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="Missing"):
        load_run(tmp_path)
    plan.write_text('{"order":[1]}', encoding="utf-8")
    with pytest.raises(ValueError, match="Plan hash"):
        load_run(tmp_path)
