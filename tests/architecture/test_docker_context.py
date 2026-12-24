"""The image is built from an allowlist, so a new private file cannot slip into it."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def rules() -> list[str]:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def test_docker_context_excludes_everything_by_default() -> None:
    assert rules()[0] == "*"


def test_docker_context_allows_only_what_the_checks_read() -> None:
    assert {rule.removeprefix("!") for rule in rules() if rule.startswith("!")} == {
        ".dockerignore",
        ".python-version",
        "Makefile",
        "pyproject.toml",
        "uv.lock",
        "env.example",
        "deskagent",
        "harness",
        "tests",
        "scripts",
        "tools",
        "evals",
        "data/build",
        "data/policies",
        "feedback/build_labels.json",
    }


@pytest.mark.parametrize("rule", ["**/.env*", "**/.state", "**/__pycache__"])
def test_docker_context_drops_local_files_inside_allowed_folders(rule: str) -> None:
    allowed_last = max(index for index, line in enumerate(rules()) if line.startswith("!"))

    assert rule in rules()[allowed_last:]
