# Four-study audit and retained Slicer evidence

## Latest local audit

`latest-audit/study-audit.json` is the latest four-target check. It was run on the existing local files; no missing scan was downloaded and no original asset was changed.

| Patient | Acquisition and modality | Complete source instances | Result |
|---|---|---|---|
| TCGA-17-Z060 | 31 December 1986, PET | 0/227 expected | Source scan, SEG and surfaces unavailable; not assessable |
| TCGA-17-Z060 | 2 May 1987, PET | 0/307 expected | Source scan, SEG and surfaces unavailable; not assessable |
| TCGA-50-5072 | 11 February 2000, CT | 348/348 | SEG/surface hashes and within-examination source geometry verified |
| TCGA-50-5072 | 19 April 2000, CT | 0/348 expected | SEG/surface hashes verified; source geometry not assessable |

The original audit command returns a nonzero status when not all targets are verified. That is expected for this inventory and must not be replaced by "four studies passed". The command, exit status and dates are in `audit-run.json`.

The representative February CT overlay was generated during source audit; the exact audit rather than the screenshot is published. The exact study, series, segmentation-instance and frame UIDs, per-instance hashes and geometry are retained in the audit. The earlier restored-source audit is separately copied under `restored-ct-audit`.

## Retained two-PET Slicer comparison

The existing paper compared 3D Slicer 5.12.4 with the dashboard using:

- TCGA-50-6590, 13 December 1996 PET;
- TCGA-50-5072, 19 April 2000 PET, tumour SEG series ending in `.683205`.

These are different from the four-target CT/PET audit above. In particular, the April CT nodule annotation is not the April PET tumour annotation.

Five original figure images were recovered losslessly from the existing PDF in the historical handover; no duplicate figures are included in this public evidence directory. They show the volume comparison, two PET-plane comparisons, and the anterior/lung-toggle surface checks. No new Slicer inspection or independent sign-off is claimed.

The native local SEG masks reproduce the reported label counts and displayed volumes:

| Patient and label | Voxels | Displayed volume, cm3 |
|---|---|---|
| TCGA-50-6590, FDG-avid tumour | 96 | 9.19187 |
| TCGA-50-5072, FDG-avid tumour | 326 | 31.8817 |
| TCGA-50-5072, lung | 37,870 | 3,703.56 |

`slicer-evidence/mask-volume-check.json` records this recheck with segmentation file hashes. It corroborates the label-volume numbers, not a renewed whole-scan registration comparison. The retained PET planes were -1138.4 mm (displayed 180/261, instance 82) and -280.2 mm (displayed 192/267, instance 76).

The fixed-scene lung-toggle behaviour has a fresh test in `../05-software-verification/imaging`. Its fixture is synthetic and is not a new clinical anatomy evaluation.

## Clinical and longitudinal limits

Independent anatomy review was recorded as pending at the time of this receipt and was not completed in the final project. Neither shared patient identity, matched volumes, nor a successful within-examination overlay establishes cross-study lesion correspondence, acquisition comparability, clinical-day alignment, malignancy, PET/CT fusion accuracy, or disease progression.

Section 7.4 and Section 8.8.2 should retain these distinctions. Section 7.7's CT image is a study-context/display check; it does not add comparative timeline evidence.
