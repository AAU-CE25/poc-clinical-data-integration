# Validation

- 25 tests passed, plus 7 unittest subtests, covering the new cohort-plan path,
  existing geometry handling, nodule semantics and legacy --cohorts compatibility.
- The new notebook checks use temporary project folders without legacy patient
  CSVs or cohorts.json. They exercise LUAD/LUSC identity, case-only eligibility,
  invalid/duplicate identities, patient exclusion, source reuse, one annotation
  group being absent, fresh surface preparation and repeat preparation.
- Rebuilt all 36 real bundled SEG objects from source in an otherwise clean
  Visuals folder with the saved 1,089-case GDC plan and no legacy clinical CSVs.
  Result: 22 patients, 28 studies, 36 annotation sets, zero preparation errors.
- All 106 source/mesh file hashes and corresponding paths matched the existing
  metadata export. The current database publications therefore remain usable.
- All shipped notebook outputs and execution counts were cleared; Python cells
  passed syntax checks. No dependency changes were needed.

Scope: tested under Python 3.12 on Linux. The real rebuild used previously
verified GDC discovery metadata and downloaded DICOM sources; this was not a
new live IDC download or a rerun of all 1,089 clinical publications. Notebook 08
has documentation-only changes. Notebook 05 retains the existing IDC download
API; the patient selection now comes from the frozen GDC case list.

Run the self-contained fresh-checkout regression checks from Visuals:

```powershell
python -m pytest tests/test_cohort_plan_imaging.py -q
```

The existing tests/test_prepare_imaging.py supplies the synthetic SEG fixture used by
that test file. Some of its own standalone tests still need legacy sample data;
those tests are not prerequisites for the new database-backed workflow.
