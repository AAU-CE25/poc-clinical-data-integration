# T7 aggregate results

The six tables and two vector figures are byte-for-byte copies from the verified T7 closeout run. The tables summarize eligibility, follow-up availability and retrospective agreement with recorded tumor status. The supplementary and temporal-bin results are exploratory. Independent reference-case verification is pending.

An empty maximum-age field denotes unlimited age. The first-usable-day arm uses a patient-specific cutoff. Undefined ratios are blank. A missing usable target is separate from disagreement. See the [reproduction guide](../t7.md) for definitions and commands.

## Run provenance

| Field | Recorded value |
| --- | --- |
| Source run | `vht-t7-closeout-20261211-run-02` |
| Source run period (UTC) | `2026-12-11T18:06:48.057201+00:00` to `2026-12-11T18:07:47.114188+00:00` |
| Source manifest SHA-256 | `dff6ebed8cb1c98aaa98d4223cd8f52487d9d1db4fbe910afd8c98e29ee56645` |
| Frozen implementation revision | `c2ecc315da8c6392692bf156704587ae478b1f12` |
| Executing checkout | `c2ecc315da8c6392692bf156704587ae478b1f12` on `feature/vht-patient-evolution` |
| Executing Git tree | `8c370066d4cb345c106cde253fa7d95fbebf7e41` |
| LUAD archive SHA-256 | `77ad2b8589525f99e1a60462931f940dcc24d6a0843c83a81f65c686265bac01` |
| Canonical T7 configuration digest (SHA-256) | `c4c9575a4949caa8bbd67d857ce10fac10da648b2df9c826db8aa99d473b5795` |

The executing checkout identifies the Git revision. The following file hashes identify the evaluator as read from the worktree during the source run.

| Evaluator file | SHA-256 |
| --- | --- |
| [run_t7.py](../run_t7.py) | `3203f84420ecd712570e9c0e3d5e56bd24ec450b95853cdfbdb7dedffee6b800` |
| [t7_cases.py](../t7_cases.py) | `ffcbf333e24902eacbb8f467e5bc27dcd6a7bfb280ce23d0d9d878bb50493aa4` |
| [t7_cohort.py](../t7_cohort.py) | `3335d0ccc1a2446b5e2b817e3cfe10ff53abf205e93d83d21cf4105618193d4f` |
| [t7_report.py](../t7_report.py) | `6ddd2b892f5e04b3e242c77a6386877e7124d136e87f8e1f845bb10820b208fb` |
| [check_reference.py](../check_reference.py) | `b5d6909d841348685826aee87c72099463c51fd14d14958b3e6c48e3d122cdb2` |

## Canonical cohort digests

| Arm | Generation ID | Result digest (SHA-256) |
| --- | --- | --- |
| first-usable-day | `323c1fbed72148a423e0ba76389c5ae5768ec7c05d9c76a0734c0b24c02ffc9d` | `8e76d72303ef9eefb386604f440a839a3e6826b2a72f86c47c94a9ed649c6bf0` |
| primary | `c1de0f5171d4826a425f9b275a630bfe2a88f5141a6e4c48858cfc4d3b932944` | `478dff46a34e1f41157df90f2084d582b267d1752f605d943668fac811eebaa4` |
| supplementary | `a9a7029820a7e7176dc3c37be6a321483b22b4824392ad4f7ca17c72a54dc4b5` | `fbacf3ec0449e657ec0c31528b79f6295c069110e4a6cd117e3037a8b0b770ea` |

## Bundle files

| File | Contents | SHA-256 |
| --- | --- | --- |
| [primary-summary.csv](primary-summary.csv) | Primary fixed-cutoff results | `ce875ce84aac2f055782620f7ea54a7ed39b6d972163fdd793e54d4d0f06d37f` |
| [first-usable-day.csv](first-usable-day.csv) | First-usable-day results | `d990dd82c8798d55a195543048cea9b589d282a6b101fee50f8f74d6e1604bcd` |
| [paired-policy-transitions.csv](paired-policy-transitions.csv) | Paired policy transitions | `4b68989a8b28c4e919923f032a5f1c6bc9ac6264866c9d00ad50542dae7ea60e` |
| [paired-blocker-transitions.csv](paired-blocker-transitions.csv) | Paired primary blocker transitions | `acc163febf19dec6bb69c9502a7c0b6c441c1b8f616f763f4027d318a8ef7c16` |
| [supplementary-summary.csv](supplementary-summary.csv) | Exploratory evidence-age sensitivity | `c42866da0894e266adec8699ebd91ed6081ea933a3c4ba841392ca1d6f61b20a` |
| [temporal-bins.csv](temporal-bins.csv) | Exploratory temporal-bin counts and agreement | `ea09db0c7fcfd6ff33564a47a483e2ac87ff7646b2f6148c8cdc63139a3e7f9d` |
| [coverage-versus-agreement.pdf](coverage-versus-agreement.pdf) | Issuance coverage versus conditional agreement by evidence-age policy | `0eb887b4a50b6e47989598855f463b9bd01e82632a0243a1d5788cf5824fae40` |
| [temporal-agreement-unlimited.pdf](temporal-agreement-unlimited.pdf) | Conditional agreement by temporal interval for unlimited-age primary configurations | `bc4c1088828cd9c9be524e844bb997fea8c07e97e09f11902f69e794fb378265` |

The closeout run matched all 17 canonical exports and the three cohort generations from the original run-04. The six CSVs in this bundle match both runs. The PDFs match the closeout figure hashes. Their only byte difference from the run-04 figures is the embedded creation timestamp.
