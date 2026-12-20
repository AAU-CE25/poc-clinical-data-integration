# Experimental and verification evidence

This directory contains 78 selected research evidence records supporting the final report. It is an evidence publication, not a new experiment or a standalone replay store. Original study identifiers, canonical outputs, source hashes and execution provenance are retained where needed for exact verification. Derived publication copies are labelled in the [evidence manifest](EVIDENCE-MANIFEST.csv).

- [Claim-to-evidence map](CLAIM-EVIDENCE-MAP.md)
- [E1/E2 formal execution receipts](01-E1-E2/)
- [E3 preparation, structured inspection and software evidence](02-E3/walkthrough/)
- [Clinical integration receipts](03-clinical-integration/)
- [Exact imaging audits and volume verification](04-imaging/)
- [Software verification](05-software-verification/)
- [Existing test/source references](SOURCE-REFERENCES.md)

The pinned GDC clinical archive was checked against its SHA-256 and the four recorded E1 source rows match its case, follow-up day, disease-response label and follow-up identifier exactly. All clinical case codes in selected clinical receipts occur in that pinned export. The acquisition manifest labels 40 file references open. The original source was not independently re-downloaded. See [data sources and use](../../../DATA_SOURCES_AND_USE.md) for attribution and applicable source conditions. No reidentification is permitted. Publication is not formal legal clearance.

The report's figures illustrate the interface; research evidence comprises preparation/results, structured retrospective findings and automated verification. Complete clinical runtime stores, raw DICOM/SEG/STL and unavailable historical source series are not distributed; historical paths to such assets are provenance, not a promise of availability. Imaging audit JSON is project-authored source/geometry/measurement metadata; no image pixels are included. Independent human and anatomy checks were not completed.

The original run-04 report refers to figures under its historical output directory. Their published counterparts are already tracked in the [T7 aggregate bundle](../../../experiments/vht_replay/t7_aggregate_results/README.md); the historical report is preserved unchanged.

Run python verify_integrity.py from this directory. The checks verify package bytes and evidence manifest, not scientific or legal clearance.
