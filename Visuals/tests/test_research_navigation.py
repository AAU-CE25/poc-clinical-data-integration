"""Startup and route boundaries at the supported Streamlit entry point."""

from pathlib import Path
import sys
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "vht_app.py"
ARCHIVE = "clinical.project-tcga-luad.2026-10-02.tar.gz"


def open_app():
    app = AppTest.from_file(str(APP)).run(timeout=25)
    assert not app.exception
    return app


def with_no_archive(monkeypatch):
    is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: path.name != ARCHIVE and is_file(path))


def test_replay_ready_defaults_to_restricted_patient_replay(tmp_path, monkeypatch):
    root = tmp_path / "lakehouse"
    (root / "gold/patient_bundles").mkdir(parents=True)
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(root))
    with patch("vht_data_source.IsolatedLakehouseDataSource.publications",
               side_effect=AssertionError("Restricted startup must not read publications")):
        app = open_app()
        assert app.radio(key="vht-workspace").value == "Patient workspace"
        assert app.selectbox(key="replay-patient").value is None
    assert not app.number_input
    app.selectbox(key="replay-patient").set_value("TCGA-05-5420").run()
    assert app.radio(key="replay-visibility").value == "Cutoff-restricted replay"


def test_publication_only_defaults_to_publications(tmp_path, monkeypatch):
    with_no_archive(monkeypatch)
    root = tmp_path / "lakehouse"
    (root / "gold/patient_bundles").mkdir(parents=True)
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(root))
    with patch("vht_data_source.IsolatedLakehouseDataSource.publications", side_effect=ValueError("test index")) as load:
        app = open_app()
        assert app.radio(key="vht-workspace").value == "Patient workspace"
        assert app.radio(key="vht-patient-source").value == "TCGA publications"
        load.assert_called_once()


def test_replay_package_without_archive_opens_fixture(tmp_path, monkeypatch):
    with_no_archive(monkeypatch)
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "absent"))
    with patch.dict(sys.modules, {"vht_imaging": None}):
        app = open_app()
        assert not app.error
        assert app.radio(key="vht-workspace").value == "Patient workspace"
        assert any("SYNTHETIC-01" in item.value for item in app.title)
    assert any("Synthetic fixture" in item.value for item in app.warning)


def test_illustrative_demo_is_dispatched_from_resources(tmp_path, monkeypatch):
    monkeypatch.setenv("VHT_LAKEHOUSE_ROOT", str(tmp_path / "absent"))
    with patch("vht_dynamic_demo.render_demo") as demo:
        app = open_app()
        app.radio(key="vht-workspace").set_value("Research resources").run()
        demo.assert_not_called()
        app.radio(key="vht-resource").set_value("Illustrative VHT demonstration").run()
        assert not app.exception
        demo.assert_called_once()
