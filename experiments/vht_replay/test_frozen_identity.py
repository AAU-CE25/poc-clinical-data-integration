"""Use disposable repositories to test the evaluator's post-publication source guard."""

import subprocess

import pytest

from run_t7 import frozen_identity


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=T7 test", "-c", "user.email=t7@example.invalid",
         "-c", "commit.gpgsign=false", *args], cwd=root, encoding="utf-8",
    ).strip()


def write(root, relative, contents):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")


@pytest.fixture
def snapshot(tmp_path):
    git(tmp_path, "-c", "init.templateDir=", "init", "-q")
    for path in ("Visuals/vht_app.py", "database/src/lakehouse_poc/vht_replay/state.py",
                 "database/tests/vht_replay/test_projection.py", "ML/fixture.py", "pytest.ini",
                 "experiments/vht_replay/oracle.json", "experiments/vht_replay/benchmark.json",
                 "experiments/vht_replay/check_reference.py"):
        write(tmp_path, path, "baseline\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Frozen subject")
    return tmp_path, git(tmp_path, "rev-parse", "HEAD")


def test_frozen_and_clean_documentation_descendant(snapshot):
    root, frozen = snapshot
    initial = frozen_identity(frozen, root=root)
    assert initial["revision"] == initial["executing_checkout"]["revision"] == frozen
    write(root, "docs/vht/README.md", "research handover\n")
    write(root, "experiments/vht_replay/run_t7.py", "evaluator update\n")
    git(root, "add", "docs", "experiments/vht_replay/run_t7.py")
    git(root, "commit", "-qm", "Evaluation and documentation only")
    write(root, "experiments/vht_replay/run_t7.py", "dirty evaluation draft\n")
    new = frozen_identity(frozen, root=root)
    assert new["executing_checkout"]["revision"] == git(root, "rev-parse", "HEAD")
    assert new["executing_checkout"]["revision"] != frozen
    assert new["executing_checkout"]["tree"] != new["tree"]
    assert {key: value for key, value in new.items() if key != "executing_checkout"} == {
        key: value for key, value in initial.items() if key != "executing_checkout"
    }


@pytest.mark.parametrize("path", ["Visuals/vht_app.py", "experiments/vht_replay/oracle.json"])
def test_changed_frozen_commit_rejected_even_if_worktree_restores_file(snapshot, path):
    root, frozen = snapshot
    write(root, path, "changed\n")
    git(root, "add", path)
    git(root, "commit", "-qm", "Change a guarded path")
    write(root, path, "baseline\n")
    with pytest.raises(ValueError, match="changed frozen paths"):
        frozen_identity(frozen, root=root)


@pytest.mark.parametrize(("path", "staged"), [
    ("Visuals/vht_app.py", False), ("experiments/vht_replay/benchmark.json", True),
    ("experiments/vht_replay/check_reference.py", False), ("database/tests/new_test.py", False),
])
def test_dirty_guarded_paths_rejected(snapshot, path, staged):
    root, frozen = snapshot
    write(root, path, "changed\n")
    if staged:
        git(root, "add", path)
    with pytest.raises(ValueError, match="staged, unstaged or untracked"):
        frozen_identity(frozen, root=root)


def test_assume_unchanged_flag_rejected(snapshot):
    root, frozen = snapshot
    git(root, "update-index", "--assume-unchanged", "Visuals/vht_app.py")
    write(root, "Visuals/vht_app.py", "hidden change\n")
    with pytest.raises(ValueError, match="index flags"):
        frozen_identity(frozen, root=root)


def test_missing_frozen_object_and_unrelated_ancestry_rejected(snapshot):
    root, frozen = snapshot
    with pytest.raises(ValueError, match="unavailable"):
        frozen_identity("f" * 40, root=root)
    other = git(root, "commit-tree", "HEAD^{tree}", "-m", "Unrelated root with identical tree")
    git(root, "update-ref", "HEAD", other)
    with pytest.raises(ValueError, match="or its descendant"):
        frozen_identity(frozen, root=root)
