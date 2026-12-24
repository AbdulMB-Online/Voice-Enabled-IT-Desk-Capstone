"""Only one process at a time may work a run folder."""

from pathlib import Path

import pytest

from deskagent.adapters.files import run_lock
from deskagent.ports import RunFolderError


def test_run_lock_held_by_another_run_is_refused(tmp_path: Path) -> None:
    with run_lock(tmp_path), pytest.raises(RunFolderError), run_lock(tmp_path):
        pass


def test_run_lock_is_free_again_after_a_run_that_failed(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError), run_lock(tmp_path):
        raise ZeroDivisionError

    with run_lock(tmp_path):
        pass


def test_run_lock_leaves_nothing_in_the_folder(tmp_path: Path) -> None:
    with run_lock(tmp_path):
        assert list(tmp_path.iterdir()) == []


def test_run_lock_of_a_folder_that_is_missing_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RunFolderError), run_lock(tmp_path / "missing"):
        pass


def test_run_lock_can_make_the_folder_of_a_new_run(tmp_path: Path) -> None:
    with run_lock(tmp_path / "new" / "run", create=True):
        assert (tmp_path / "new" / "run").is_dir()


def test_run_lock_a_folder_that_cannot_be_made_is_refused(tmp_path: Path) -> None:
    (tmp_path / "run").write_text("a file, not a folder", encoding="utf-8")

    with pytest.raises(RunFolderError), run_lock(tmp_path / "run", create=True):
        pass
