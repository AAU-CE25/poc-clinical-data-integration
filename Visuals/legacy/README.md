# Legacy visualization experiments

These are the earlier notebook interfaces and supporting modules, kept for reproducibility and regression tests. The active application remains `../vht_app.py`.

Open either notebook with the working directory set to Visuals or Visuals/legacy. The code resolves the shared assets in Visuals. Do not copy or move the data directory. The CSV-based replay notebook requires the original cohort tables; the lakehouse widget notebook requires existing publications.

From Visuals, the historical anatomy table generator can be invoked with `python -m legacy.prepare_anatomy`. The current imaging workflow uses `prepare_imaging.py` in Visuals instead.
