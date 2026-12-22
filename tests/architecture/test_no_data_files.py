"""The service has no bulk export, so the app never reads a dataset or label file."""

from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "deskagent"
SOURCES = sorted(PACKAGE.rglob("*.py"))


@pytest.mark.parametrize("forbidden", ["data/build", "dataset.json", "build_labels", "support."])
def test_app_code_does_not_reach_for_test_data(forbidden: str) -> None:
    found = [path.name for path in SOURCES if forbidden in path.read_text(encoding="utf-8")]

    assert found == []
