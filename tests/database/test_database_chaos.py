"""A chaos run that takes the database away, on a few calls (VOI-26)."""

import subprocess
import sys
from pathlib import Path

import pytest
from support.postgres import login

from harness.programs import ROOT

pytestmark = pytest.mark.database


@pytest.mark.parametrize("kind", ["down", "flaky"])
def test_chaos_command_with_the_database_broken_holds(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, who in (("URL", "app"), ("TRACE_READER_URL", "reader"), ("ADMIN_URL", "admin")):
        address = login(f"deskagent_{who}").get_secret_value()
        monkeypatch.setenv(f"DESK_DATABASE__{name}", address)
    options = ["--dependency", "database", "--kind", kind, "--calls", "12"]

    done = subprocess.run(
        [sys.executable, "-m", "harness", "chaos", "--out", str(tmp_path / "out"), *options],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
