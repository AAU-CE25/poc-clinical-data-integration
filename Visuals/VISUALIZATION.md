# Virtual Human Twin visualization prototype

Research proof of concept for lung cancer data integration (TCGA-LUAD and TCGA-LUSC). This document records the visualization implementation, how to reproduce the evaluation, and the evidence collected during development.

## 1. Scope and contribution

The dashboard explores how heterogeneous clinical records, patient-specific anatomical annotations, medical images and external predictive outputs can be presented in a common patient workspace. The visualization contribution is the integration and interaction design: navigation between data types, representation of anatomical and temporal context, and communication of predictive outputs and uncertainty.

Model training, clinical assessment, database design, segmentation inference and clinical validation of registration are outside this visualization evaluation. Published survival outputs are consumed as provided; the treatment-response and spatial-field examples are deliberately synthetic, demonstrating possible output formats for future external models.

## 2. Architecture

```mermaid
flowchart TD
    A["Published lakehouse bundles"] --> B["Read-only data-source adapter"]
    B --> C["Patient workspace — Streamlit"]
    D["Verified meshes and DICOM scans"] --> E["Imaging and geometry preparation"]
    E --> C
    F["Published survival outputs"] --> B
    C --> G["Interactive Plotly and image views"]
    H["Illustrative prediction samples"] --> C
```

- **Data boundary:** `vht_data_source.py` exposes publication discovery, patient views and prediction retrieval. Database reads run in short-lived worker processes, isolating the native database libraries from the Streamlit UI. Patient and publication identifiers are checked before display.
- **Presentation:** `vht_app.py` manages patient selection and page navigation. `vht_prediction_views.py` presents published and illustrative predictions; reusable prediction and geometry calculations reside in `vht_prediction_geometry.py`. Each view is scoped to the selected publication; cached patient views avoid repeat worker reads while browsing.
- **Imaging:** `vht_imaging.py` validates and loads prepared mesh assets; `vht_anatomy_viewer.py` generates the interactive anatomy viewer; `vht_scan_viewer.py` handles source scans; `vht_fusion_viewer.py` handles CT/PET pairing, mapping and fusion; `vht_linked_viewer.py` links slices, lesion selections and 3D geometry.
- **Other views:** `vht_body.py` provides the generic anatomical navigation map; `vht_timeline.py` extracts dated source events and prepares their visualization.
- **Browser interaction:** Plotly controls handle anatomy rotation, zoom, shading and visibility. Linked imaging uses shared cursor coordinates, synchronized planes, and browser messaging for detached MPR views.
- **Performance:** Cached source data, mesh preparation and viewer HTML reduce repeat work. Original mesh coordinates are stored in a smaller numeric representation only when exactly representable. Optional smoothed coordinates are losslessly compressed; smoothing is a separate display operation, not a change to the original annotations.

## 3. Implemented capabilities

| View | Function | Interpretation |
|---|---|---|
| Overview | Generic anatomical navigation map, clinical summary, availability | Organ markers indicate available data, not health status |
| Independent imaging | Interactive 3D annotation surfaces, source CT/PET slices, compatible PET/CT fusion | Displays existing verified data; relative PET intensity is not SUV |
| Linked imaging | Single slice and synchronized four-panel MPR; compact, expanded and detached layouts | Shared patient-space coordinates and reference planes; optional separate display controls |
| Lesion inspection | Connected-component selection, jump to lesion, highlights and native-mask estimates | Component numbers are modality-specific; voxel extents are not clinical tumor diameters |
| Timeline | Recorded clinical offsets, filters and source-event inspection | Recorded dates/offsets retain their source time references |
| Clinical records | Structured records, source fields and missingness | Source records are not a reconciled disease state |
| Predictions | Published survival samples, illustrative treatment trajectories and uncertainty bands, synthetic 3D shape comparison, local burden and uncertainty heatmaps | Only published survival values are actual model outputs |
| Provenance | Publication identifiers, source references and asset verification | Provides traceability for the selected publication |

The workspace supports clinical-only patients and patients with local thoracic annotations. It explicitly distinguishes unavailable assets, unavailable predictions and unsupported model cohorts. Published survival outputs are withheld for simulated publications and unsupported cohorts.

### Geometric representation

Native DICOM positions and pixel spacing determine the image grid. LPS coordinates are transformed to RAS for the 3D representation using sign changes on the first two axes. Fusion uses a shared DICOM frame or a compatible saved experimental CT-to-PET registration, with identity and frame validation. The registered views do not establish clinical alignment accuracy.

Lesion measurements are calculated from original binary component masks using native voxel cell widths, including nonuniform slice intervals. Display reconstruction or shading does not change those measurements. CT and PET components are independently defined annotations and should not be assumed to correspond by their component numbers.

Spatial prediction examples can use the prepared lesion geometry or a synthetic phantom. Reconstructed cross-sections are a display representation of the mesh; original voxel-mask cross-sections remain available when a matching native mask is established. The field values are invented and do not become patient-specific predictions when displayed on patient geometry.

### Prediction representation

Published survival displays the exact available sampled probabilities and horizons. No uncertainty intervals are manufactured for the published model.

The treatment-response demonstration expresses remaining burden as a percentage of a hypothetical baseline. Shaded bands display invented intervals, with no assigned statistical coverage. The 3D shapes have volumes proportional to the illustrative burden. The spatial example displays synthetic local predicted burden and its standard deviation in percentage points, with consistent scales and linked sections.

### Dynamic patient replay and shared presentation

The separate **Dynamic VHT demo** workspace replays six fictional observation days for VHT-DEMO-001. Incoming observations advance a session-local version; historical versions retain their original clinical records and scenario outputs. The demo uses the fixed, verified TCGA-50-6590 lung and tumor surfaces and reference CT/PET examination, while the two evolving lesions, clinical assessments, treatment scenarios, survival and additional-lesion risk values are synthetic. The additional nodule is a relocated fictional shape, not a second source annotation. The original CT/PET slices remain unchanged.

Both workspaces use the shared navigation, availability summary, anatomical map, clinical summary and imaging inspection in `vht_workspace.py`. They also share the prediction selector, the survival sample presenter and the metastatic risk presenter. The dynamic replay uses the same spatial-field geometry renderer, but its sections follow invented evolving surfaces rather than native voxel masks. Treatment progression and observation comparison retain separate adapters because the normal workspace uses recorded native measurements and the demo uses versioned fixture volumes and frozen forecasts.

Select individual lesions in the demo under recorded comparison, treatment progression or spatial field. The demo does not publish to the clinical lakehouse or execute a clinical model. Published patient revisions can be compared under Provenance; publication timestamps are version metadata, not examination dates. Real and synthetic observations are kept separate.

Regression tests include the fixture histories, geometry volumes, versioned forecast consistency and prediction selector state on leaving and re-entering the page.

## 4. Running the prototype

Expected repository layout:

```text
repository/
  database/
    data/lakehouse_pilot/
  Visuals/
    vht_app.py
    requirements.txt
    data/dicom_source_scans/
    registrations/
    tests/
      validate_vht.py
      validate_vht_accuracy.py
      benchmark_vht.py
```

The lakehouse must already contain published patient bundles. Local source scans, verified prepared annotation assets and compatible saved registrations must be present for the relevant imaging features. The published survival artifact must be integrated for real prediction visualization. Use the existing data preparation and model-output integration notebooks/pipeline in the repository to prepare these inputs; the dashboard itself does not download data, train a model or publish bundles.

From the repository root on Windows PowerShell, with the working Python environment available:

```powershell
.\.venv\Scripts\Activate.ps1
cd Visuals
python -m pip check
python -m streamlit run vht_app.py
```

For a new environment, install dependencies from the current branch's `Visuals/requirements.txt` in the same environment used by the database package and imaging notebooks. The evaluated desktop used Python 3.14.3, Streamlit 1.68.0 and Plotly 6.9.0. Other dependency versions should be recorded with `python -m pip freeze` when reproducing the benchmark.

The default lakehouse is `../database/data/lakehouse_pilot` relative to the Visuals directory. For an alternative existing lakehouse:

```powershell
$env:VHT_LAKEHOUSE_ROOT = "C:\path\to\lakehouse"
python -m streamlit run vht_app.py
```

The optional smoothed-geometry control uses browser gzip decompression; use a current browser supporting DecompressionStream. The base anatomy geometry does not require this operation.

## 5. Validation methodology and results

All reported results are developer tests of the research prototype, not a clinical validation or an independent usability study. The evaluation uses representative publications from two lung cancer cohorts. It does not establish accuracy across the entire population.

### 5.1 Functional validation

```powershell
python -m tests.validate_vht
```

The script checked the publication index and six selected publications from four patients (five checks per publication: identity, clinical records, timeline, verified assets, published prediction). The index contained 1,089 patients and 2,179 publications.

| Patient | Cohort | Publications tested | Verified annotation sets per publication | Structured records | Dated entries | Published survival |
|---|---|---:|---|---:|---:|---|
| TCGA-50-5072 | LUAD | 2 | 3/3 | 8 | 13 | Available |
| TCGA-50-6590 | LUAD | 2 | 1/1 | 5 | 7 | Available |
| TCGA-S2-AA1A | LUAD | 1 | 0/0 | 3 | 3 | Available |
| TCGA-XC-AA0X | LUSC | 1 | 0/0 | 2 | 2 | Correctly withheld |

**Result: 31 passed, 0 failed, 1 skipped.** The simulated publication case was skipped because no matching publication was present. A manual developer walkthrough also covered clinical-only patients, unsupported-cohort behavior, synthetic prediction access and patient switching. No issue was reported.

### 5.2 Numerical and spatial consistency

```powershell
python -m tests.validate_vht_accuracy
# Reference checks only, without patient imaging:
python -m tests.validate_vht_accuracy --synthetic-only
```

Six analytical reference checks passed:

1. Lesion volume and extents for uniform and nonuniform slice spacing.
2. Slice corner and cursor projection, including rejection of incompatible coordinate frames.
3. Full transparency at zero annotation opacity.
4. Illustrative uncertainty bounds and nested intervals.
5. Relative volume encoding in synthetic 3D treatment shapes.
6. Spatial prediction and standard-deviation field consistency at the shared cursor and on the surface.

Seven additional native components were tested. Their displayed volumes agreed with independent voxel-count and physical-cell-width calculations, and each native navigation target intersected its component mask.

| Patient | Series UID suffix | Annotation component | Occupied voxels | Volume (cm³) |
|---|---|---|---:|---:|
| 5072 | 495863975412 | Nodule 1 | 2,923 | 4.4601 |
| 5072 | 495863975412 | Nodule 2 | 1,364 | 2.0813 |
| 5072 | 381828578254 | Nodule 1 | 13 | 0.0194 |
| 5072 | 381828578254 | Nodule 2 | 5,720 | 8.5544 |
| 5072 | 301800297733 | FDG-Avid Tumor 1 | 49 | 4.7920 |
| 5072 | 301800297733 | FDG-Avid Tumor 2 | 277 | 27.0897 |
| 6590 | 558410330699 | FDG-Avid Tumor 1 | 96 | 9.1919 |

**Result: 13 passed, 0 failed, 0 skipped.** Together with the functional checks: 44 passed, 0 failed, 1 skipped. These are counts of individual checks on selected cases, not independent samples or a population accuracy measure. The numerical validation does not establish registration accuracy or the biological correctness of annotations.

### 5.3 Performance

```powershell
python -m tests.benchmark_vht
```

Evaluation environment: Windows AMD64, 16 logical CPUs as reported by the benchmark, Python 3.14.3, Streamlit 1.68.0 and Plotly 6.9.0. The reported first call is the first execution at that point in a fresh benchmark process, not a guaranteed cold disk/cache condition. Repeated results are the median of three additional identical calls, potentially cached. Measurements are server-side wall-clock times, excluding browser transfer and rendering.

Both runs completed with zero failed operations and one skipped fusion case (no compatible pair for the representative 5072 source study).

| Operation | Baseline first (s) | Baseline repeat (s) | Optimized first (s) | Optimized repeat (s) |
|---|---:|---:|---:|---:|
| Publication index worker | 2.145 | 2.122 | 5.205 | 2.066 |
| DICOM source index | 1.475 | 0.000 | 8.349 | 0.000 |
| Patient worker – 5072 | 5.108 | 5.022 | 8.083 | 4.993 |
| Patient worker – 6590 | 4.978 | 4.954 | 5.202 | 5.010 |
| 3D HTML generation – 5072 | 4.373 | 3.913 | 4.656 | 0.000 |
| 3D HTML generation – 6590 | 0.214 | 0.190 | 0.216 | 0.000 |
| Native coronal reformat – 5072 | 0.961 | 0.037 | 0.732 | 0.036 |
| Native sagittal reformat – 5072 | 0.039 | 0.037 | 0.038 | 0.037 |
| Native coronal reformat – 6590 | 0.321 | 0.026 | 0.325 | 0.026 |
| Fusion preparation – 6590 | 0.928 | 0.003 | 0.947 | 0.003 |
| Fused axial sampling – 6590 | 0.052 | 0.003 | 0.052 | 0.003 |
| Fused coronal reformat – 6590 | 0.556 | 0.052 | 0.558 | 0.052 |
| Fused sagittal reformat – 6590 | 0.054 | 0.053 | 0.054 | 0.054 |

A result printed as 0.000 seconds is below the benchmark's displayed millisecond precision, not zero processing time. Only one before/after run was collected. Variability in unrelated first-call timings should not be attributed to the anatomy optimization.

| Patient | Baseline HTML payload | Optimized HTML payload | Reduction |
|---|---:|---:|---:|
| 5072 | 34.30 MiB | 29.85 MiB | 13.0% |
| 6590 | 5.97 MiB | 5.75 MiB | 3.7% |

The strongest observed effect of the optimization was the elimination of repeated HTML generation for the same cached study. Initial generation and large payloads remain limitations. The payload measurement is the uncompressed HTML length in bytes, not actual network traffic. A synthetic mesh comparison also verified equality of original vertices and triangle indices and exact recovery of the compressed optional smoothing coordinates.

Manual developer testing reported no noticeable delay during rotation, opacity changes, optional smoothing, MPR navigation, lesion navigation, PET toggling, detached MPR and prediction slider use. This was an informal observation; no instrumented browser latency or frame-rate data were collected.

### 5.4 Usability

No independent-user or clinician usability study was conducted, and no numerical usability rating is reported. The interface was refined iteratively through developer feedback: consistent controls, bordered viewer panels, compact sidebar, sticky navigation, detached MPR, integrated uncertainty controls and clearer missing-data messaging. These are design iterations, not evidence of clinical workflow suitability.

## 6. Limitations and future work

- Patient-specific imaging is only available for publications with locally verified assets and source data. The prototype is lung-cancer focused, not a complete whole-body twin.
- Native CT/PET segmentations come from different modalities and resolutions. Measurements describe the supplied annotations; they are not validated clinical measurements or matched cross-modality lesions.
- Saved rigid registrations are experimental; quantitative registration validation against independent anatomical landmarks remains future work.
- Acquisition dates are not aligned to clinical follow-up offsets. Longitudinal tumor evolution cannot be inferred from these data.
- The published survival model covers the supported LUAD subset; uncertainty is not published. Treatment and spatial examples are synthetic.
- The evaluation uses a limited sample of patients, one desktop environment and a small set of repeated measurements. Full cohort, multi-user, memory use, browser rendering and scalability tests are not established.
- The initial worker reads and large anatomy payloads remain performance limitations. Future work could investigate additional caching, streaming or progressive geometry loading, and multi-resolution representations with explicitly quantified geometric error.
- Independent usability studies with clinicians and model developers and interoperability with future prediction providers remain possible extensions.

## 7. Research evaluation

The prototype demonstrates the feasibility of integrating source clinical records, native imaging annotations and externally supplied predictions into a common patient-centered interface without conflating them. The linked anatomical and cross-sectional representations provide spatial context; provenance, explicit time references and missingness preserve source interpretation. The synthetic treatment and spatial examples demonstrate ways of visualizing future model output types, including uncertainty, without making claims of predictive validity.

The validation provides evidence of functional operation, numerical consistency on reference cases and sampled native lesions, and performance gains for repeated anatomy generation. It does not demonstrate improved patient outcomes, clinical decision-making accuracy or usability for healthcare professionals.
