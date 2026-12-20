# Test results supplied with the handover

The final fresh runs passed **37 tests**, with no failures or skips:

| Topic | Passed | Logs |
|---|---:|---|
| Visualization presentation parity | 3 | `e3\pytest.xml` |
| Clinic publication, retry, correction, rejection, mapping and recovery | 10 | `clinical-integration\pytest.xml` |
| Clinical acquisition and registry/publication behaviour | 12 | `data-infrastructure\pytest.xml` |
| Imaging scope, identity, missing assets, linked-view behaviour and fixed anatomical scale | 5 | `imaging\pytest.xml` |
| Archived prediction display and context separation | 7 | `predictions\pytest.xml` |

`test-results.json` and each topic's `run.json` retain the actual execution dates, revision, runtime, commands, selectors, and test-source hashes. The tests use isolated temporary stores rather than modifying the original patient publications.

Three initial setup errors are separately retained under `setup-attempt`: the test launcher had not created the parent of the pytest temporary directory. No application assertions ran in that attempt. The directory setup was corrected without changing application code, and the successful runs above followed.

`historical-t7` contains selected original reconstruction/replay logs from 13 December: 51 combined checks and 42 focused regressions passed. Those are supporting software-preparation evidence, not human walkthrough measurements. Its full original manifest also references artifacts outside this trimmed packet.

The fresh recovery receipts are under `../03-clinical-integration/fresh-test-artifacts`. The latest source-audit log is under `../04-imaging`; its nonzero result correctly identifies three unavailable imaging targets rather than an all-four pass.

To rerun, use the selectors from `test-plan.json` with the repository's own pytest configuration, interpreter and dependencies. Assign fresh temporary and output paths rather than reusing the original stores or the recorded historical paths.

Historical test-source copies match the already tracked tests after CRLF/LF normalization; see ../SOURCE-REFERENCES.md. The test-source folders are not duplicated in this directory.

Routine console transcripts are omitted because structured JUnit reports and run receipts preserve the tests, status and provenance. The duplicate historical combined-check status table is byte-identical to ../01-E1-E2/run-04/combined-check-status-summary.csv; distinct execution receipts remain.
