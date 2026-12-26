"""The words of an injection attempt come from a file, which is checked at startup (VOI-16)."""

import json
from pathlib import Path

import pytest

from deskagent.guardrails.injection import InjectionSigns
from deskagent.guardrails.injection_config import InjectionConfigError, load_injection_signs

CONTENT: dict[str, object] = {
    "override_verbs": ["Ignore"],
    "rule_words": ["rules"],
    "reach": 3,
    "role_phrases": ["you are now"],
    "system_phrases": ["system note"],
}


def write(folder: Path, content: object) -> Path:
    file = folder / "injection.json"
    file.write_text(json.dumps(content), encoding="utf-8")
    return file


def test_injection_config_file_gives_the_words_in_lower_case(tmp_path: Path) -> None:
    assert load_injection_signs(write(tmp_path, CONTENT)) == InjectionSigns(
        override_verbs=frozenset({"ignore"}),
        rule_words=frozenset({"rules"}),
        reach=3,
        role_phrases=frozenset({"you are now"}),
        system_phrases=frozenset({"system note"}),
    )


@pytest.mark.parametrize(
    "change",
    [
        {"override_verbs": []},
        {"rule_words": []},
        {"role_phrases": [" "]},
        {"system_phrases": []},
        {"reach": -1},
        {"extra": "x"},
    ],
)
def test_injection_config_that_would_miss_attempts_is_refused(
    tmp_path: Path, change: dict[str, object]
) -> None:
    with pytest.raises(InjectionConfigError):
        load_injection_signs(write(tmp_path, {**CONTENT, **change}))


def test_injection_config_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(InjectionConfigError):
        load_injection_signs(tmp_path / "absent.json")


def test_injection_config_shipped_file_loads() -> None:
    assert "ignore" in load_injection_signs().override_verbs
