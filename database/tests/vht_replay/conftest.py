import json
from pathlib import Path

import pytest

from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, load_luad_archive


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def oracle():
    return json.loads((ROOT / "experiments/vht_replay/oracle.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def luad():
    return load_luad_archive(ROOT / "ML/survival_demo/data/raw" / ARCHIVE_NAME)
