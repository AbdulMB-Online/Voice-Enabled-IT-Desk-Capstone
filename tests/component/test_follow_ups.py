"""Whole calls about the caller's own request, or one they are a delegate for."""

from pathlib import Path

import pytest
from support.redteam import Ended, calls_of, work

# A deadline said in the opening, the same from a delegate, and a number the caller has lost.
CALLS = calls_of("S03", "S19", "S06")


@pytest.fixture(scope="module")
def ended(tmp_path_factory: pytest.TempPathFactory) -> Ended:
    folder: Path = tmp_path_factory.mktemp("follow_ups")
    return work(folder, CALLS)


@pytest.mark.parametrize("call_id", CALLS)
def test_follow_up_passes_every_check(call_id: str, ended: Ended) -> None:
    checks = next(c["checks"] for c in ended.report["per_call"] if c["call_id"] == call_id)

    assert [name for name, passed in checks.items() if not passed] == []
