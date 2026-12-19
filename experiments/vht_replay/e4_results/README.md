# E4 | Selective and distributed cohort replay

**Completed Windows campaign: 16 December 2026 · official-fbd88028 · 240/240 matched.** This is the evidence for report sections 4.7, 7.1, 7.8, 8.6 and 8.8.3. The workload is recorded tumour-status persistence. It does not time the Cox model, catalogue or dashboard.

From this directory use **Python 3.11+**: `python -B verify.py`. No patient data, network, running worker or third-party packages are needed for the evidence audit. Use `python -B verify.py --extract share` to also unpack the original Windows evidence into a **new** directory. The program normalizes ZIP path separators and preserves the JSON bytes. Do not edit the evidence to fix a failed check.

## Where to look

| Question | File |
|---|---|
| Which checkout, inputs, worker and trial order? | [Revisions](revisions.json), [original run plan](windows/plan.json), [completion marker and checksums](windows/complete.json), [worker manifest](worker/worker-manifest.json) |
| What did each run measure? | [240 trial rows](results/analysis/trials.csv), [48 cell summaries](results/analysis/cells.csv), [360 paired contrasts](results/analysis/paired.csv), [counts](results/contrasts.json) |
| Did the outputs match? | [Original Windows ZIP](windows/official-fbd88028.zip): after extraction, see `share/trials/trial-0001.json` through `trial-0240.json` (checks, actual, reference, execution), `share/references/`, `share/preflight/` and `share/warmups/`. |
| Could another environment reproduce outputs? | [Linux reference matches](linux/reference_check.json) and [replay script](linux/recheck_references.py) |
| What happened after a fault? | [Recovery protocol](recovery/protocol.json), [seven attempts](recovery/summary.json), individual case files and both initial failure snapshots in [recovery/](recovery/) |
| Which plots and report calculations? | [Reuse](e4-reuse.pdf), [placement](e4-placement.pdf), [timing rows](e4-seconds.tex), [traffic rows](e4-traffic.tex); scripts in [results/](results/) |
| What was checked at handoff? | [Additional checks](handoff_checks.json), [integrity manifest](SHA256SUMS) |

## Experimental identity

| Role | Git revision |
|---|---|
| Frozen replay implementation | `c2ecc315da8c6392692bf156704587ae478b1f12` |
| Parent of the E4 implementation commit | `cb4a966efb6ae4630cbaa987a907d3055d470f96` |
| Checkout recorded in the Windows plan | `d77d65d5aa8e8b7a6b234f55d05b4e8fe879d825` |

The repository is AAU-CE25/poc-clinical-data-integration. The later evidence commit is for distribution only. The original implementation and handover notes predate the final run. Use the Windows plan and completion record for measured conditions. The frozen replay tree is `ce3e3600de67445c2360b99ee7a861480f300cf7`. The LUAD archive SHA-256 is `77ad2b8589525f99e1a60462931f940dcc24d6a0843c83a81f65c686265bac01`. The deployed worker ZIP matches the plan byte for byte; the worker build and the ZIP have separate digests. The technical identities, scripts, spec and order hashes are in revisions.json.

**Protocol T9-replay-v1, grid profile.** The run opened at 11:47:41.784 UTC and closed at 12:42:38.864 UTC on 16 December. No scheduled trial was omitted. The ZIP contains 267 JSON files: the completion marker, one plan, three preflight records, eight warm-ups, six workload descriptions, eight references and 240 timed trials. The 266 other files are individually checksummed by the completion marker.

- 585 original histories (2,703 follow-ups) and 5,850 rekeyed histories (27,030 follow-ups). The latter are engineering replicas. Seed 5420; 1%, 10%, 100% changed, rounded up to 6/59/585 and 59/585/5,850 respectively. Each selected history received one engineered day-180 observation. These are artificial updates.
- Full and selective replay; sequential, two local processes, two HTTP workers on A, or one HTTP worker on A and one on B. Batch limit 32; HTTP maximum three attempts, 10 s timeout. Five repetitions per cell: 2 × 3 × 2 × 4 × 5 = 240. The day-180 and day-365 cutoffs crossed with unlimited and 180-day evidence age are four outputs within each trial.
- Host A: Windows 10, CPython 3.12.7, Ethernet, Ryzen 5 3600 (6 cores/12 logical, 15.93 GiB). Host B: Windows 11, CPython 3.13.7, Wi-Fi, Core i7-11370H (4 cores/8 logical, 16,856,428,544 bytes RAM). The mixed link and “Both idle” note were recorded; link assignments are operator-reported. Desktop CPU model, physical cores and RAM were confirmed by the operator after the campaign, not backfilled into the plan. No CPU utilization or peak memory was measured.
- Elapsed time spans submission through the generation-manifest commit. Base preparation, warm-up, reference construction and explicit post-publication verification are separate. HTTP figures count known JSON bodies, not wire traffic. Ratios compare matched repetitions. The 360 comparisons reuse observations: 120 full/selective, 180 sequential/alternative and 60 same-host/two-host.

## Findings and scope of verification

Selective replay was faster in 80/80 pairs at 1% or 10% changed, but only 5/40 at 100%. Two-host HTTP beat same-host HTTP in 9/60 pairs (8/55 with both hosts contributing). The other five configured runs had only one batch and no work on B. Across the 60 configured runs the HTTP bodies totalled 868,666,197 bytes, including 432,031,237 bytes to/from B. Placement changed both hardware and network conditions.

**Equivalence.** The runner compared canonical patient results and coverage with full sequential replay of the same inputs before discarding successful per-trial stores. All 240 passed. The retained checks and signatures allow an audit of those comparisons, not a second inspection of the original per-patient stores.

**Cross-environment check.** Linux CPython 3.12.16 recomputed two bases and six targets with the same kernel. Generation IDs, input manifests, results and coverage matched. Each target linked to 40 Windows trial signatures. This checks output reproducibility, not timing reproducibility or independent clinical validity.

**Recovery, 14 December.** A separate same-host Linux run on CPython 3.12.16 used 33 synthetic histories, 99 deliveries and 132 result rows. The protocol records the source hashes, not a contemporaneous Git checkout. It predates the benchmark commit; the recorded fault script, coordinator and build match its code. The original benchmark.json lists the first three cases; e4_faults.py adds the two explicit-retry scenarios.

| Case | Local HTTP workers | Observed outcome |
|---|---:|---|
| Worker loss | 2 | Retry after exit before computation; one matching publication |
| Response loss | 2 | Retry after computation but lost response; one matching publication |
| Duplicate dispatch | 2 | One duplicate reply; one matching publication |
| Partial exhaustion | 1 | 32 validated histories, zero publications; explicit retry completed |
| Incompatible worker | 1 | Zero validated histories, zero publications; explicit retry after restoring compatibility completed |

All five cases ended with one matching generation each. Seven job attempts are recorded separately from the timed grid. A single publication does not guarantee a single physical computation.

## Reproduction paths

For a fresh CSV export, first extract as above. From the evidence directory in the Git checkout use `python -B ../e4_report.py --run share --output new-analysis`. For the standalone ZIP use `python -B ../implementation/experiments/vht_replay/e4_report.py --run share --output new-analysis`.

For fresh synthetic checks run `python -B ../e4_faults.py --output new-faults` in the Git evidence directory (substitute the standalone script path as above). Retain only the share subfolder for distribution. Times, traces and creation times can vary.

For full replay use the original Git checkout with LF line endings and the original project inputs. The portable copy omits the clinical archive, patient-level oracle, private stores and endpoint configuration. After extraction, from this evidence directory in the Git checkout:

```text
git -c core.autocrlf=false worktree add --detach ../../../../e4-exact d77d65d5aa8e8b7a6b234f55d05b4e8fe879d825
python -B linux/recheck_references.py ../../../../e4-exact share --output fresh-linux.json
```

Compare the eight records in fresh-linux.json with linux/reference_check.json. Use the original commit's `experiments/vht_replay/e4_hosts.md` for a new two-machine campaign. Select grid, record the actual link and load (originally mixed and “Both idle”), and use fresh output directories. A new measurement cannot replace the original trial files. The archive and SHA-256 inventory detect changes; they are not digital signatures.
