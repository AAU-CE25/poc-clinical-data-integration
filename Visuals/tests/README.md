# Visualization regression tests

From Visuals in the project environment, run `python -m pytest -q`. All legacy and current regression tests remain included. The test-only Matplotlib backend is configured in conftest.py.

The standalone validation and performance scripts are also here. From Visuals run:

```powershell
python -m tests.validate_vht
python -m tests.validate_vht_accuracy
python -m tests.benchmark_vht
```
