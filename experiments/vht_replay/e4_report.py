"""Audit a finished run and export paired comparisons. Python 3.11+, matplotlib only for --plots."""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, quantiles


def read(path):
    return json.loads(path.read_bytes())


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def checksum(path):
    return sha256(path.read_bytes()).hexdigest()


def load_run(folder):
    src = folder / "share" if (folder / "share").is_dir() else folder
    if not (src / "complete.json").is_file():
        raise ValueError("Missing complete.json. Preserve failed or interrupted runs separately.")
    complete, plan = read(src / "complete.json"), read(src / "plan.json")
    check(checksum(src / "plan.json") == complete["plan_sha256"], "Plan hash mismatch.")
    inventory = {p.relative_to(src).as_posix(): checksum(p) for p in src.rglob("*.json")
                 if p != src / "complete.json"}
    check(inventory == complete["files"], "Missing, additional or modified JSON evidence.")
    check(len(plan["order"]) == complete["trials"] == len(list((src / "trials").glob("*.json"))),
          "Wrong number of trials.")
    rows = []
    for order, entry in enumerate(plan["order"], 1):
        name = f"trial-{order:04d}"
        t = read(src / "trials" / (name + ".json"))
        check(entry["order"] == order and all(t[k] == v for k, v in entry.items()), name + ": wrong plan cell.")
        check(t["status"] == "complete" and t["valid"] and t["checks"] and all(t["checks"].values()),
              name + ": failed checks.")
        tag = f"x{t['multiplier']}-p{t['percent']}.json"
        ref, workload = read(src / "references" / tag), read(src / "workloads" / tag)
        stats = t["execution"]
        check(t["actual"] == t["reference"] and all(t["actual"][k] == ref[k] for k in t["actual"])
              and stats["output_digest"] == ref["results_digest"]
              and workload["target_manifest_digest"] == ref["manifest_digest"] == stats["input_digest"]
              and stats["mode"] == t["executor"] and stats["build_digest"] == plan["source"]["compatibility"]["build_digest"],
              name + ": wrong reference, executor or build.")
        k, n = workload["changed_count"], workload["patient_count"]
        expected = n if t["replay"] == "full" else k
        check(t["n"] == n and t["k"] == k and stats["processed_patients"] == expected
              and stats["reused_patients"] == n-expected and stats["removed_patients"] == 0
              and t["policy_scopes"] == 4 and len(ref["coverage"]) == 4
              and all(r["patients"] == n for r in ref["coverage"]), name + ": wrong coverage.")
        attempts = [a for b in stats["batches"] for a in b["attempts"]]
        remote = [a for a in attempts if a.get("host_alias") == "host-b"]
        if t["executor"] == "two_host_http":
            hosts = {a["host_alias"] for a in attempts}
            check(hosts <= {"host-a", "host-b"} and hosts == set(stats["host_aliases"])
                  and len(hosts) == min(2, len(stats["batches"]))
                  and t["two_hosts_contributed"] == (len(hosts) == 2),
                  name + ": inconsistent two-host participation.")
        else:
            check(not remote and not t["two_hosts_contributed"], name + ": unexpected second host.")
        check(all(sum(a[field] for a in attempts) == stats[field] for field in ("request_bytes", "response_bytes"))
              and not any(stats[x] for x in ("retries", "failed_attempts", "failed_batches", "duplicate_replies")),
              name + ": attempt evidence inconsistent.")
        check(0 < t["wall_seconds"] <= t["return_seconds"] and t["verify_seconds"] >= 0, name + ": invalid timings.")
        row = dict(entry, **{key: t[key] for key in ("started_utc", "finished_utc", "n", "k",
            "observed_inputs", "single_batch", "two_hosts_contributed", "wall_seconds", "admission_seconds",
            "queue_seconds", "return_seconds", "post_publication_seconds", "verify_seconds", "roster_per_second",
            "changed_per_second", "processed_per_second")})
        row.update({key: stats[key] for key in ("processed_patients", "reused_patients", "removed_patients",
            "worker_count", "coordinator_seconds", "worker_seconds", "reduction_seconds", "persistence_seconds",
            "progress_persistence_seconds", "request_bytes", "response_bytes", "retries", "failed_attempts",
            "failed_batches", "duplicate_replies")})
        row.update(target_events=workload["target_observations"], target_bytes=workload["target_bytes"],
                   remote_body_bytes=sum(a["request_bytes"] + a["response_bytes"] for a in remote),
                   body_bytes=stats["request_bytes"]+stats["response_bytes"], batch_count=len(stats["batches"]),
                   host_aliases="+".join(stats["host_aliases"]), **t["actual"], canonical_match=True)
        rows.append(row)
    return rows, plan


def summarize(rows):
    groups, keys = defaultdict(list), {}
    for r in rows:
        key = (r["multiplier"], r["percent"], r["executor"], r["replay"])
        i = (*key, r["repetition"])
        check(i not in keys, "Duplicate pairing key.")
        keys[i] = r
        groups[key].append(r)
    cells, paired = [], []
    for (size, pct, executor, replay), values in sorted(groups.items()):
        durations = [r["wall_seconds"] for r in values]
        q1, _, q3 = quantiles(durations, n=4, method="inclusive") if len(values) >= 2 else ("", "", "")
        cell = dict(multiplier=size, percent=pct, executor=executor, replay=replay,
                    n=values[0]["n"], k=values[0]["k"], repetitions=len(values),
                    min_s=min(durations), q1_s=q1, median_s=median(durations), q3_s=q3, max_s=max(durations),
                    trials_with_two_hosts=sum(r["two_hosts_contributed"] for r in values),
                    workers_min=min(r["worker_count"] for r in values), workers_max=max(r["worker_count"] for r in values))
        for field in ("request_bytes", "response_bytes", "body_bytes", "remote_body_bytes", "roster_per_second", "changed_per_second",
                      "processed_per_second", "admission_seconds", "queue_seconds", "coordinator_seconds",
                      "worker_seconds", "reduction_seconds", "persistence_seconds", "progress_persistence_seconds",
                      "verify_seconds", "post_publication_seconds", "processed_patients", "reused_patients"):
            cell["median_" + field] = median(r[field] for r in values)
        # Within-mode placement effects and within-executor reuse effects must not be conflated.
        comparisons = [("vs_sequential", "sequential", replay), ("vs_full", executor, "full")]
        if executor == "two_host_http":
            comparisons.append(("vs_loopback", "same_host_http_control", replay))
        else:
            cell.update(median_paired_speedup_vs_loopback="", faster_pairs_vs_loopback="")
        for label, other, mode in comparisons:
            ratios = []
            for r in values:
                base = keys[size, pct, other, mode, r["repetition"]]
                check(base["results_digest"] == r["results_digest"], "Pair compares different outputs.")
                ratios.append(base["wall_seconds"] / r["wall_seconds"])
                if (other, mode) != (executor, replay):
                    paired.append(dict(multiplier=size, percent=pct, repetition=r["repetition"],
                        contrast=label, executor=executor, replay=replay, baseline_order=base["order"],
                        measured_order=r["order"], speedup=ratios[-1],
                        seconds_saved=base["wall_seconds"] - r["wall_seconds"],
                        both_hosts_in_measured_trial=r["two_hosts_contributed"]))
            cell["median_paired_speedup_" + label] = median(ratios)
            cell["faster_pairs_" + label] = sum(v > 1 for v in ratios)
        cells.append(cell)
    return cells, paired


def csv_out(path, rows):
    with path.open("x", encoding="utf-8", newline="") as file:
        w = csv.DictWriter(file, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def placement_tables(out, cells):
    """One LaTeX table per size, for physical-host campaigns only."""
    lookup = {(c["multiplier"], c["percent"], c["executor"], c["replay"]): c for c in cells}
    remote = [c for c in cells if c["executor"] == "two_host_http"]
    lines = []
    for size in sorted({c["multiplier"] for c in remote}):
        subset = [c for c in remote if c["multiplier"] == size]
        lines += [r"\begin{table}[htbp]", r"\centering\small",
                  r"\caption{HTTP placement for " + f"{subset[0]['n']:,}" +
                  r" histories. Times are medians in seconds; the range is for two configured hosts. "
                  r"$S$ is the median paired loopback/two-host ratio. Both counts trials with "
                  r"validated work by both hosts. MB counts median HTTP body bytes to and from "
                  r"host B only, divided by $10^6$.}",
                  r"\setlength{\tabcolsep}{4pt}", r"\begin{tabular}{@{}rlrrrrrr@{}}",
                  r"\hline", r"Changed & Mode & Local HTTP & Two hosts & Range & $S$ & Both & MB \\",
                  r"\hline"]
        for c in subset:
            local = lookup[size, c["percent"], "same_host_http_control", c["replay"]]
            lines.append(f"{c['k']:,} & {c['replay'].capitalize()} & {local['median_s']:.3f} & "
                         f"{c['median_s']:.3f} & {c['min_s']:.3f}--{c['max_s']:.3f} & "
                         f"{c['median_paired_speedup_vs_loopback']:.2f} & "
                         f"{c['trials_with_two_hosts']}/{c['repetitions']} & "
                         f"{c['median_remote_body_bytes']/1e6:.3f}" + r" \\")
        lines += [r"\hline", r"\end{tabular}", r"\end{table}", ""]
    if lines:
        (out / "placement.tex").write_text("\n".join(lines), encoding="utf-8")


def plots(out, cells, size):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    names = {"sequential": "Sequential", "local_processes": "Local processes",
             "same_host_http_control": "HTTP · loopback", "two_host_http": "HTTP · two hosts configured"}
    subset = [c for c in cells if c["multiplier"] == size]
    rates = sorted({c["percent"] for c in subset})
    modes = [e for e in names if any(c["executor"] == e for c in subset)]
    lookup = {(c["percent"], c["executor"], c["replay"]): c for c in subset}
    plt.rcParams.update({"font.size": 9.5, "pdf.fonttype": 42, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False})
    f, axes = plt.subplots(1, len(rates), figsize=(10, 3.15 + .35*(len(modes)-3)),
                           squeeze=False, sharex=True, sharey=True)
    for i, p in enumerate(rates):
        ax = axes[0,i]
        for j, mode in enumerate(modes):
            y = len(modes) - j - 1
            for label, color, shift, shape in (("full", "#24497a", .13, "o"), ("selective", "#b34713", -.13, "s")):
                c = lookup[p, mode, label]
                yval = c["median_s"]
                err = [[yval-c["min_s"]], [c["max_s"]-yval]] if c["repetitions"] > 1 else None
                ax.errorbar(yval, y+shift, xerr=err, color=color, fmt=shape, capsize=2.8,
                            ms=5.5, lw=1.35, label=label.capitalize() if not j else None)
        ax.set_yticks(range(len(modes)), [names[m] for m in modes[::-1]])
        ax.tick_params(axis="y", length=0, pad=6)
        ax.set_ylim(-.45, len(modes)-.5)
        ax.set_xlim(left=0, right=max(c["max_s"] for c in subset)*1.10)
        ax.set_title(f"{p}% changed  ·  k = {c['k']:,}", fontsize=10, pad=9, weight="bold")
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.grid(axis="x", color="#dce3eb", linewidth=.65)
        ax.set_axisbelow(True)
        ax.set_xlabel("Elapsed time (s)")
    f.legend(*axes[0,0].get_legend_handles_labels(), loc="upper center", ncol=2, frameon=False)
    f.tight_layout(rect=(0, 0, 1, .87))
    f.savefig(out / f"elapsed-x{size}.pdf", bbox_inches="tight")
    f.savefig(out / f"elapsed-x{size}.png", dpi=180, bbox_inches="tight")
    plt.close(f)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plots", action="store_true")
    args = parser.parse_args()
    rows, plan = load_run(args.run)
    cells, pairs = summarize(rows)
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    csv_out(out / "trials.csv", rows)
    csv_out(out / "cells.csv", cells)
    csv_out(out / "paired.csv", pairs)
    if plan["profile"] in ("grid", "minimum"):
        placement_tables(out, cells)
    if args.plots:
        for size in sorted({r["multiplier"] for r in rows}):
            plots(out, cells, size)
    print(f"{len(rows)} verified trials, {len(cells)} cells, {len(pairs)} comparisons; {plan['profile']}.")
    print("Elapsed seconds: median [min, max]. Speedups are medians of matched baseline / measured times.")
    for c in cells:
        print(f"{c['multiplier']}x {c['percent']:3}% {c['executor']:22} {c['replay']:10} "
              f"{c['median_s']:.3f} [{c['min_s']:.3f}, {c['max_s']:.3f}]  "
              f"vs sequential {c['median_paired_speedup_vs_sequential']:.2f}x; "
              f"vs full {c['median_paired_speedup_vs_full']:.2f}x")


if __name__ == "__main__":
    main()
