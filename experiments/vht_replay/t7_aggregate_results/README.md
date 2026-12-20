# T7 aggregate results

The six original tables and two vector figures are byte-for-byte copies from the verified T7 closeout run. The tables summarize eligibility, follow-up availability and retrospective agreement with recorded tumor status. The supplementary and temporal-bin results are exploratory. The [supplementary evidence](#supplementary-e1e2-evidence) includes selected historical run-04 artifacts and a sanitized correctness summary. Independent human reference-case verification was not completed and is outside the final experimental requirements.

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

## Supplementary E1/E2 evidence

| File | Classification | SHA-256 |
| --- | --- | --- |
| [Exploratory target availability](exploratory-target-availability.csv) | Original run-04 CSV | `074494c7dfa952160d2582c68d49f71a8e3c227a8e891ea33c15261204d10f89` |
| [First-usable-day label transitions](first-usable-day-label-transitions.csv) | Original run-04 CSV | `1e78e6c27896d2eec5c0b7a2effc7ef9107fdc6adecdeb3bf2eb85f06243cd56` |
| [E1 regression matrix](e1-regression-matrix.csv) | Original run-04 CSV | `276bfb02e4e2c18963ab798f085df51e1e640cd17132e35c6cd4c1772e781cc7` |
| [E1 correctness summary](e1-correctness-summary.csv) | Sanitized derivative of run-04 `e1-correctness.json` | `c91e526400b7782ef08ff3013fa0e1753b44404b230c0c232510562878b78614` |
| [Controlled synthetic fixture](e1-synthetic/fixtures/dae304b42f852d299c037a0c008af2e28cd1de571e300805b53acc660666040e.json) | Original run-04 envelope | `3d9c9afcc8fa0a29cd6abd9b292a728a2713f3b0c78a625cd057fa4b1992f89e` |
| [Original synthetic issuance](e1-synthetic/runs/5d4a266d91255a86fd6440cbcdf1e4a22343445e8f5bc8fbced5cd76d9da185a/5cefb99855f4cb3a35bc6570c3478d808f9ae0d04293556a3061c50cf717cdee.json) | Original run-04 envelope, day 10 at arrival 1 | `2c27b89fa54fc96ecec30b2aeeb3f5ccbd69d184578f3a80339ebbe5515fe863` |
| [Original synthetic comparison](e1-synthetic/evaluations/5cefb99855f4cb3a35bc6570c3478d808f9ae0d04293556a3061c50cf717cdee/b10d8cb8e74bd067864917e37bcb19ed350c152432b44bee770816579e35df8a.json) | Original run-04 envelope, day 20 at arrival 3 | `6282c07bdabbd7bfb4cac641bd563b08a5ca36c2368df2590b6c60573d2bbcf3` |
| [Corrected synthetic comparison](e1-synthetic/evaluations/5cefb99855f4cb3a35bc6570c3478d808f9ae0d04293556a3061c50cf717cdee/b55d31bbdcd261fe6c7161282cc613510921c8d821f7a05b7a7be91469ae08fb.json) | Original run-04 envelope, day 20 at arrival 4 | `1f9eb52fe835e6761ef7f73080b75a72abdf70c73eae5c2c610f1f53587a75ba` |

The correctness summary keeps all 37 conditions in source order, with the original method and status and a Boolean equality check of the original expected and observed values using canonical JSON. It omits those values and the original evidence references, which can contain patient-linked records or identifiers. The source JSON SHA-256 is `4abfaadd08aa867fd8025669f093ea37cf8f3ccd3629b2b41199f0be87dd744e`.

The seven original files match both the handover manifest and the recovered run-04 output hashes. The four synthetic envelopes retain the original store layout and bytes. The two comparisons reopen under the same issued-run identity and record disagreement before the target correction and agreement after it. This is the historical evaluation evidence. The [RO-Crate example](../../../extensions/ro_crate/example/README.md) is a separate post-freeze export.

### Aggregate disclosure and source conditions

The two added tables summarize the TCGA Lung Adenocarcinoma project (TCGA-LUAD) clinical metadata from the National Cancer Institute Genomic Data Commons (NCI GDC). The input archive is pinned by the hash above. GDC permits publication of analyses of its open-access data, requires attribution to the dataset and repository, and prohibits attempts to reidentify study participants. [TCGA-LUAD project](https://portal.gdc.cancer.gov/projects/TCGA-LUAD) · [GDC data analysis policies](https://gdc.cancer.gov/analyze-data/data-analysis-policies) · [GDC data access policies](https://gdc.cancer.gov/about-gdc/gdc-policies)

The smallest positive count in each table is two. The horizon table groups results by replay arm, cutoff, policy and follow-up window. Its cumulative counts can be recovered from the previously published forecast-to-target bins. The label transition table adds a directional breakdown of the already reported 258 matches and 205 agreements. Neither table includes case or observation keys, demographics, site, calendar dates or individual histories. Combining the tables with the existing aggregate bundle yields cohort counts, without a shared key that assigns a transition or follow-up window to a patient. A reader who already has the source observations can derive those classifications from the pinned input and the documented rules. The two tables retain their original counts and contain no additional patient records.

## Historical execution receipts

The recovered execution receipts report Python 3.13.12 and the frozen implementation above. Earlier run-04 and run-05 receipts identify the implementation revision. The closeout receipt also records the executing checkout and tree. The later evaluator publication revision is documented in the [T7 reproduction guide](../t7.md).

| Execution | Recorded result | SHA-256 of recovered manifest |
| --- | --- | --- |
| Run-04, 13:35 UTC on 11 December 2026 | 51 combined checks passed. The direct E1 matrix contains 37 passing conditions. Its JUnit report records 42 passing focused tests and the regression matrix records 15 passing conditions. | `9cefaee1e57c7e61e526d607c87e33fccde04ef6d652a5499308f48ec0e2d23c` |
| Run-05, 13:36 UTC on 11 December 2026 | 51 combined checks passed. The repeat receipt reports no differences against run-04 for all 17 canonical exports and matching identities and result digests for all three cohort generations. Focused regression tests were not requested for the repeat. | `8ec914e741b64edb69ed5e534dd48d503452d610fbbd528b9aec38b96ef0cc43` |
| Closeout run-02, 18:06 UTC on 11 December 2026 | 51 combined checks passed. The corrected closeout matched all 17 canonical exports and the three cohort generation identities and result digests from run-04. Its JUnit report records 42 passing focused tests and the manifest records 15 passing regression conditions. The separate closeout verification JUnit report records nine passing frozen-identity regression tests. | `dff6ebed8cb1c98aaa98d4223cd8f52487d9d1db4fbe910afd8c98e29ee56645` |
| Initial run-01, 13:31 UTC on 11 December 2026 | 50 combined checks passed and one failed. The failed condition concerns the diagnostic-age discrepancy below. This execution is outside the accepted comparison set. | `07f8c5de158a63bfb606fb89df92016223137ffd2b5ce90a11f3dc56651f0a31` |

The historical retrieval verified 191 manifest-listed output files across these four executions. This integration checked the hashes of the delivered receipts, including the earlier manifest pins for run-04 and closeout run-02, and compared the canonical hash maps and cohort generation records in the three accepted manifests. The full historical output directories, machine-specific receipts and patient-linked records remain outside the repository.

### E1 regression and verification

The run-04 regression receipt records seven matching dashboard/direct comparisons, four real and three synthetic. The comparison excluded creation time for canonical payload equality. The direct matrix separately records a fresh-process check that retrieved the original records and their creation metadata, as well as checks for preserved issuance through rewind and corrections. The 42 focused tests, 15 regression conditions and nine separate frozen-identity tests are distinct measures. [Historical independent verification procedure](../../../docs/vht/independent-verification.md)

### E2 raw reconciliation

The recovered run-04 reconciliation records all 8,775 patient-configuration combinations and 1,571 matched temporal interval identities. It reports zero unresolved normalized-source and patient-configuration discrepancies. All 458 first-usable-day issues had evidence age zero. These results refer to the accepted runs and the pinned extract. The patient-linked reconciliation and row records are held outside the repository. [Evaluation design and denominators](../t7.md#evaluation-design)

### Initial diagnostic-age discrepancy

The run-01 manifest and reconciliation are retained historical receipts. Its sole failed check reported one age mismatch for a reference case without a usable issuance day. The comparison expected an unavailable issuance age and observed zero in the full-extract conflict diagnostic. The adjudicated evaluator distinguishes that zero-age diagnostic at the final conflicted day from the unavailable issuance cutoff and issuance age. The frozen implementation and outcome definitions stayed fixed.

The retrieval inventory verified nine of the 12 evaluator and reference files recorded by run-01. The exact run-01 versions of `run_t7.py`, `t7_cohort.py` and `t7_report.py` were unavailable. Their hashes remain recorded in the historical manifest. This evidence supports the recorded discrepancy and its adjudication. It cannot establish independent verification of those three original file contents.

## Published formal execution receipts

The [supporting evidence directory](../../../docs/vht/evidence/01-E1-E2/) now includes selected real-case and formal-run receipts, including repeat/closeout and historical discrepancy records, in addition to this aggregate bundle. See the [evidence index and manifest](../../../docs/vht/evidence/README.md) for original hashes, publication derivatives and retained/unavailable artifacts. Full patient-level matrices and runtime stores remain outside the public tree. The later publication does not change frozen experiment pins or original run dates.
