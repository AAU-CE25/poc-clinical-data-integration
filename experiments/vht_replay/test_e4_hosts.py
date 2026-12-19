"""Transfer checks use an isolated staging directory, not a second physical host."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

import e4_hosts as hosts


@pytest.fixture
def sender(tmp_path, monkeypatch):
    # Keep these tests runnable from a source export. The actual CLI requires Git ancestry.
    root = Path(__file__).resolve().parents[2] / "database/src"
    monkeypatch.setattr(hosts, "_frozen_modules",
                        lambda: {name: (root / name).read_bytes() for name in hosts.MODULES})
    source = tmp_path / "source"
    return source, hosts.bundle(source)


def test_repeated_builds_and_isolated_transfer(sender, tmp_path):
    source, manifest = sender
    rebuilt = tmp_path / "rebuilt"
    assert hosts.bundle(rebuilt) == manifest
    assert (source / "vht-worker.zip").read_bytes() == (rebuilt / "vht-worker.zip").read_bytes()
    with ZipFile(source / "vht-worker.zip") as archive:
        assert sorted(archive.namelist()) == sorted(hosts.MODULES)
    target = tmp_path / "target"
    receipt = hosts.verify_transfer(source, target, manifest["archive_sha256"].upper())
    hosts.verify_inventory(manifest, receipt)
    assert receipt["bundle"]["module_sha256"] == {
        p.relative_to(target).as_posix(): hosts._sha(p.read_bytes()) for p in target.rglob("*.py")
    }
    with pytest.raises(FileExistsError):
        hosts.verify_transfer(source, target, manifest["archive_sha256"])
    with pytest.raises(ValueError, match="inventory"):
        hosts.verify_inventory(manifest, {**receipt, "bundle": {**manifest, "wire_version": -1}})


def test_rejects_modified_archive_before_extraction(sender, tmp_path):
    source, manifest = sender
    with (source / "vht-worker.zip").open("ab") as archive:
        archive.write(b"altered in transit")
    target = tmp_path / "target"
    with pytest.raises(ValueError, match="archive hash"):
        hosts.verify_transfer(source, target, manifest["archive_sha256"])
    assert not target.exists()


def test_rejects_mismatched_sender_module_digest(sender, tmp_path):
    source, manifest = sender
    manifest["module_sha256"][hosts.MODULES[0]] = "0" * 64
    (source / "worker-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="module hashes"):
        hosts.verify_transfer(source, tmp_path / "target", manifest["archive_sha256"])
