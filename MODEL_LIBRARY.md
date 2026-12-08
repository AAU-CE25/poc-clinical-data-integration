# 3DTwin model library

The model library brings the existing lung-survival output and eleven additional model candidates into one selectable workspace. You can browse models by organ and task, inspect their requirements, check draft inputs and download a plan once all draft checks pass.

The generic anatomical navigation also includes breast and prostate regions. Selecting an unconnected imaging region opens its relevant model cards and requirements; it does not create patient-specific anatomy.

The existing Cox survival integration continues to display published outputs. The eleven new entries have catalog and input-planning support; their inference engines, weights and result adapters are not installed or connected by this update. A planned request is not a queued job or a prediction.

## Updated branch base

This integration was applied to `feature/vht-visualization` at commit `ee2c81cda7a09cbc7a736b5c01ce47823131dd06`, checked on 7 December 2026. It preserves the newer I3LUNG cohort browser, published MLEF outputs, clinical/event filtering, radiomics feature comparisons, DICOM slice captions and fixed 3D scale when toggling lung visibility. The canonical entry point is `Visuals/vht_app.py`; the upstream nested `Visuals/Visuals/` copies are left unchanged.

The delivery includes a complete source ZIP and a patch against that upstream commit. The patch can be applied to a clean checkout of the current upstream branch with `git apply --check` followed by `git apply`; if the check reports conflicts, review the newer changes before applying. Keep existing uncommitted work and local clinical/image datasets. The source ZIP is suitable for a separate checkout and does not contain those local datasets. No changes were pushed to GitHub: the available repository connection has read permission only.

## Start the application

Keep `Visuals`, `ML` and `database` beside each other. When applying the updated code to an existing project, merge the supplied source files into that project and retain its local data directories and Python environment. The code package does not contain the clinical lakehouse, DICOM scans or generated mesh assets.

With your existing project environment active, run these commands from the project root:

```powershell
cd Visuals
python -m streamlit run vht_app.py
```

For a new environment that only needs the model library, install its small dependency set from `Visuals`:

```powershell
python -m pip install -r requirements-catalog.txt
python -m streamlit run vht_app.py
```

For the patient browser, imaging tools and database integration, use the complete environment instead:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run vht_app.py
```

Use the same Python environment for installation and launch. The ML training environment remains separate; browsing the library does not require PyTorch, scikit-survival, R, SPM or downloaded neural-network weights.

The **Model library** workspace can be opened without a clinical database or patient selection. It is the initial workspace when the default local lakehouse is absent. Existing instances can still use **Patient browser**, and the illustrative **Dynamic VHT demo** remains separate.

For I3LUNG, choose **Patient browser → Cohort: I3LUNG**, select a subject, then open **Predictions → Model library**. The cohort requires its existing `I3LUNG_DATA.zip` under `Visuals/data/i3lung`; published results additionally require `i3lung_prediction_sample.zip`. Neither archive is included in this update. The catalog workspace itself needs neither archive.

## Browse and prepare a request

1. Select **Model library** in the sidebar. In a loaded patient's workspace, open **Predictions** to use the catalog with that patient's display context.
2. Filter by organ or task, or search for a model. Select the model you want to inspect.
3. Read its endpoint, expected output, intended population, input requirements and runtime/access status. An organ filter does not establish that the selected patient is eligible for the model.
4. Download the input template or edit the JSON input draft. Start with unknown values left empty. Values entered here are draft inputs, not automatically verified observations from the patient record.
5. Review the missing-input and validation messages. A filename or image reference does not establish that a scan has the correct modality, geometry, sequences or acquisition protocol.
6. Once all required inputs pass the draft checks, prepare and download the request. Incomplete drafts remain editable. The JSON preserves the selected model, draft inputs, optional patient/publication context and the reasons execution is blocked. It can be used as a handoff for a future adapter.

Changing a model, patient or input draft must produce a corresponding new request. Keep the downloaded request with its own inputs and provenance when handing it to a teammate; do not treat an older request as describing a new selection.

The library does not infer a healthy organ from missing data. Model availability, image availability and clinical applicability are separate questions.

## Available catalog entries

| Entry | Organ or system | Output meaning | Main work before new inference |
| --- | --- | --- | --- |
| Clinical Cox survival | Lungs | Overall survival from recorded diagnosis | Published output viewing is already connected. A new execution path must preserve the original feature pipeline and provenance. |
| KFRE | Kidneys | Treated kidney-failure risk at 2 and 5 years | Implement and verify the selected equation/calibration; supply eGFR, urine albumin:creatinine ratio, age and sex for the intended CKD population. |
| aMAP | Liver | HCC risk score and risk stratum | Implement and verify the equation; supply age, sex, albumin, bilirubin and platelets for an appropriate liver-disease population. The score is not a risk percentage. |
| PREVENT | Heart/cardiovascular system | Separate cardiovascular risk endpoints | Obtain authorized code, choose the supported variant and horizon, and supply its clinical variables and eligibility information. |
| Sybil | Lungs | Incident lung-cancer risk over annual horizons | Connect a pinned inference service and its preprocessing; supply suitable low-dose chest CT. It does not estimate post-diagnosis survival. |
| Mirai | Breast | Breast-cancer risk over annual horizons | Connect a pinned inference service; supply the standard bilateral CC and MLO mammography views and their exam metadata. |
| TotalSegmentator | Whole body / multiple structures | Anatomical segmentation masks | Install a selected task and model, process an appropriate CT or MRI, and preserve label identities and geometry when adding masks/surfaces to the viewer. This is not a prognosis model. |
| Brock / PanCan | Lung nodules | Nodule malignancy probability | Verify the equation/artifact and usage terms; supply clinical factors and measurements for an identified nodule. |
| PI-CAI baseline | Prostate | Current cancer detection map and case score | Select and evaluate the exact baseline checkpoint; prepare compatible T2W, high-b DWI and ADC MRI and a result-map viewer. |
| brainageR | Brain | Estimated brain age and age gap | Install the R/SPM preprocessing and model resources; supply appropriate structural T1 MRI and chronological age where needed. It is not a dementia-risk score. |
| MELD 3.0 | Liver | Specialist severity/urgency score | Implement the published transformations, bounds and dialysis handling; supply the required labs and appropriate transplant-population context. |
| MONAI lung nodule detector | Lungs | Nodule locations and detection scores | Pin the model bundle, supply compatible CT and connect spatial detections to the source image. A detection score is not malignancy probability. |

The model card links to its source documentation. Access conditions and the selected artifact must be checked when a runtime is connected. Catalog inclusion does not claim that a model has been evaluated on 3DTwin's patients.

## Existing survival outputs

For an eligible real LUAD patient with published results, the survival entry displays the existing curve, horizons, model version and provenance. Multiple published versions require explicit selection. Simulated publications and unsupported cohorts retain their existing restrictions.

These outputs use the model's separate clinical input snapshot. Choosing a different scan, anatomical region or clinical publication does not recalculate them. Out-of-fold validation outputs and additional final-model inference remain distinguishable.

The lesion/treatment, spatial-field and metastatic progression views remain illustrative visualizations. Their presence does not indicate that a new clinical model has been installed.

I3LUNG's **Published survival** and **Published disease control** remain separate from the Cox entry. They show the release's paired MLEF outputs for clinical/blood versus multimodal inputs: survival estimates at 6 and 24 months and disease control. The release does not provide a continuous survival curve. Opening a catalog model does not apply the LUAD Cox model to I3LUNG or rerun MLEF. I3LUNG draft requests use a namespaced subject identifier, such as `I3LUNG:105`, with no invented lakehouse publication; inputs remain blank until entered and are not copied from the cohort.

## Component map

| File | Responsibility |
| --- | --- |
| `ML/model_catalog.json` | Versioned model descriptions, organ/task mapping, inputs, output semantics and documented prerequisites. |
| `Visuals/vht_model_catalog.py` | Catalog loading, filtering and draft-input checks. |
| `Visuals/vht_model_requests.py` | Explicit planned-request construction, context and execution blockers. |
| `Visuals/vht_model_library.py` | Streamlit model selection, cards, input drafts and request download. |
| `Visuals/vht_app.py` | Workspace routing and connection to the existing patient/survival workflow. |
| `Visuals/vht_i3lung_views.py` | I3LUNG published-result browsing and an additional catalog route with isolated subject context. |
| `database/src/lakehouse_poc/lakehouse/predictions.py` | Existing strict clinical-Cox publication contract; it remains specific to that model. |

The catalog and planning layer do not modify clinical publications, publish predictions or load executable model files. Draft inputs and a patient display context must not be relabelled as verified model-input provenance.

## Connect a future runtime

1. Select a specific model artifact or equation variant and record its version, checksum, preprocessing version, access conditions and supported population.
2. Build an input adapter that reads verified observations/assets. Preserve source identifiers, dates and units. Resolve missingness, incompatible units and conflicting observations explicitly. Validate image identity, protocol and geometry before sending images to inference.
3. Implement an execution adapter in a suitable isolated environment. Keep heavy image inference separate from the Streamlit request cycle and preserve job state and diagnostic logs. The current short-lived database-read subprocess is not an inference queue.
4. Store a genuine run with a unique run ID, model ID, artifact version and immutable input-snapshot identity. Repeated inference on new patient data must be distinguishable from the previous run even if the model version is unchanged.
5. Validate its result type before rendering. Survival curves, horizon risks, scores, age estimates, masks and detection maps need different contracts and presentation. Do not remove the existing Cox checks merely to make another model's JSON pass.
6. Connect the result renderer and only then enable execution for that adapter. Exercise valid input, missing input, incompatible patient/study identity, dependency failure and repeated-run behavior.
7. Evaluate the exact deployed artifact on suitable independent project data. Technical execution tests, synthetic inputs and published paper metrics do not establish local clinical performance.

Source images may cover only part of the body. The anatomical map can support navigation before patient-specific geometry exists, but it does not supply unseen organs or future anatomy.

## Team handoff

| Workstream | Next responsibility |
| --- | --- |
| ML | Equations/checkpoints, preprocessing and input adapters, result contracts, runtime integration and model-specific evaluation. |
| Data infrastructure | Observations with units/time/provenance, source assets, model/run/input identities and versioned result persistence. |
| Visualization | Organ availability, modality-specific inspection, output-specific charts and spatial overlays with preserved coordinate transforms. |

Datasets for inference and datasets for evaluation are separate needs. A pretrained model can run without its original training cohort once valid inputs and its runtime are available; measuring reliable performance in this project requires suitable reference outcomes or annotations.

## Verification of this update

Before the input-completeness change, the focused suite passed **87 tests**, with **one skipped** optional real-data I3LUNG test, on Python 3.12 with Streamlit 1.68.0 and Plotly 6.9.0. The optional release ZIPs are absent from this checkout. Tests cover the twelve selections, organ/task/search filtering, input validation, incomplete request planning, stale-request removal, patient separation, the actual app entry point with a missing database, existing survival horizon values and explicit version selection, plus the unchanged survival storage contract. Added checks exercise I3LUNG catalog navigation and preserved published-output values using small synthetic release archives, subject isolation, missing results, and access without TCGA imaging dependencies. Synthetic regressions also verify fixed 3D scale and feature-comparison reference selection. These are Streamlit AppTest and fixture-based checks, not browser interaction or external model accuracy tests.

From the project root, after installing the full test dependencies, reproduce the checks with:

```powershell
python -m pytest Visuals/tests/test_model_catalog.py Visuals/tests/test_model_library.py Visuals/tests/test_model_requests.py Visuals/tests/test_model_app.py Visuals/tests/test_model_i3lung.py Visuals/tests/test_model_upstream_regressions.py Visuals/tests/test_i3lung_release.py Visuals/tests/test_prediction_navigation.py Visuals/tests/test_predictions.py database/tests/lakehouse/test_predictions_contract.py -q
```

The existing clinical database code, packaged survival model files, clinical source archive and survival predictions are unchanged. No external model weights were loaded and no clinical inference was performed for a new model.

The prediction-view benchmark was adjusted to the new workspace selectors and syntax-checked. Its full timing run was not performed because it requires the local patient lakehouse and prepared imaging assets.
