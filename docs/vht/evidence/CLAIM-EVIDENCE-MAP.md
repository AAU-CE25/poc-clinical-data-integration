# Claim-to-evidence map

The submitted report is authoritative; this directory preserves historical and later software receipts, not new experiments. Original retained source paths may refer to artifacts beyond this directory. The manifest provides original and publication-copy digests.

| Report scope | Public evidence | Boundary / retained material |
|---|---|---|
| 7.2 Clinical publication | [original receipts, readback and isolated tests](03-clinical-integration/) and [test results](05-software-verification/) | 15 initial clinic publications, 16 after correction, exact retry, no duplication; 21 Gold bundles include 5 pre-existing. Full source feeds and lakehouse are not included. |
| 7.3 Survival | [archived export aggregate summary](03-clinical-integration/prediction-export-summary.json), [ML results](../../../ML/survival_demo/results/) and [prediction archive](../../../ML/exports/survival_predictions.json) | 509 evaluated out-of-fold, 13 refit-unseen-patient, 63 unavailable; research use only. |
| 7.3.4 Catalogue | [model catalogue](../../../MODEL_LIBRARY.md) | Eleven additional candidates are not executed. |
| 7.4 Anatomy | [historical study-level audit](04-imaging/historical-four-study-audit/study-audit.json), [latest audit](04-imaging/latest-audit/study-audit.json), [restored CT](04-imaging/restored-ct-audit/study-audit.json), [volume measurements](04-imaging/slicer-evidence/mask-volume-check.json) | Historical four targets verified; latest only one complete 348-slice CT; other three unavailable. Exact UID/instance inventories are published; source imagery and screenshots are not included. No independent anatomy or clinical-time validation. |
| 7.5 E1 | [formal run-04 receipts](01-E1-E2/run-04/), [repeat](01-E1-E2/run-05/), [closeout](01-E1-E2/closeout-run-02/), [guard verification](01-E1-E2/closeout-verification/) | 37 direct E1 checks; 51 combined checks in each accepted manifest, 17 matching canonical export hashes and 3 generation identities. Pinned clinical rows checked against repository archive. Full cohort/store not provided. |
| 7.5.4 RO-Crate | [public synthetic example and recorded validation](../../../extensions/ro_crate/verification/README.md) | Real patient-derived crates/raw reports not supplied; no claim of independent replication. |
| 7.6 E2 | [formal aggregate and reconciliation](01-E1-E2/run-04/), [prior aggregate evidence](../../../experiments/vht_replay/t7_aggregate_results/README.md) | 8,775 patient-configurations; 1,571 matched-interval reconciliations; no full patient roster matrix. |
| 7.7 E3 | [walkthrough](02-E3/walkthrough/), [software checks](05-software-verification/e3/) | Structured retrospective notes, prepared records and three automated checks; no complete paired timing/actions, independent human sign-off or comparative accuracy. |
| 7.8 E4 | [existing archived trial and recovery evidence](../../../experiments/vht_replay/e4_results/README.md) | 240 Windows trials, Linux reference recheck and synthetic recovery cases; not duplicated. |

The five final post-freeze software test groups record 37 passing tests (10 clinical, 12 infrastructure, 3 E3, 5 imaging, 7 predictions). The initial launcher setup errors and historical E3 preparation checks are distinct from these and from human evaluation.
