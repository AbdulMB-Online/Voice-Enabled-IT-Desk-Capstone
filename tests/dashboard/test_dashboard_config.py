"""The prices and targets the dashboard judges a run by (VOI-18)."""

import json
from pathlib import Path
from typing import Any

import pytest

from deskagent.adapters.llm.opening import model_name
from deskagent.contracts import ModelRole
from deskagent.observability.dashboard import config
from deskagent.settings import load_settings

GOOD: dict[str, Any] = {
    "watch_seconds": 5,
    "speaking_words_per_minute": 150,
    "prices_checked": "2026-12-28",
    "prices": {"azure.small": {"input": 0.1, "output": 0.5, "source": "a price list"}},
    "targets": [
        {
            "measure": measure,
            "name": "A target",
            "baseline": "none",
            "unit": "count",
            "at_most": 0,
            "why_not_measured": "nothing was measured",
        }
        for measure in (
            "handle_time",
            "first_contact_resolution",
            "violations",
            "duplicate_tickets",
            "unlinked_reports",
            "absent_approver",
            "wrong_article",
            "reply_time_p50",
            "reply_time_p95",
            "turn_time_p95",
            "cost_per_call",
            "peak_load",
        )
    ],
}


def write(folder: Path, content: object) -> Path:
    file = folder / "dashboard.json"
    file.write_text(json.dumps(content), encoding="utf-8")
    return file


def test_dashboard_config_price_is_read_for_each_model(tmp_path: Path) -> None:
    held = config.load_dashboard_config(write(tmp_path, GOOD))

    assert held.prices["azure.small"].output == 0.5


@pytest.mark.parametrize(
    "change",
    [
        {"targets": GOOD["targets"][1:]},
        {"targets": [*GOOD["targets"], GOOD["targets"][0]]},
        {"targets": [{**GOOD["targets"][0], "at_least": 1}, *GOOD["targets"][1:]]},
        {"targets": [{**GOOD["targets"][0], "at_most": None}, *GOOD["targets"][1:]]},
        {"prices": {"azure.small": {"input": -1, "output": 1, "source": "a list"}}},
        {"extra": 1},
        {"watch_seconds": 0},
    ],
    ids=[
        "missing",
        "twice",
        "two limits",
        "no limit",
        "negative price",
        "unknown field",
        "no wait",
    ],
)
def test_dashboard_config_file_that_does_not_fit_is_refused(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    with pytest.raises(config.DashboardConfigError, match="does not fit"):
        config.load_dashboard_config(write(tmp_path, GOOD | change))


@pytest.mark.parametrize("content", [b"{", b"\xff\xfe"])
def test_dashboard_config_file_that_cannot_be_read_is_refused(
    tmp_path: Path, content: bytes
) -> None:
    (tmp_path / "dashboard.json").write_bytes(content)

    with pytest.raises(config.DashboardConfigError, match="cannot be read"):
        config.load_dashboard_config(tmp_path / "dashboard.json")


def test_dashboard_config_shipped_file_prices_every_model_a_role_may_use() -> None:
    settings = load_settings(mode="offline", service_url="http://127.0.0.1:1")
    names = {
        model_name(settings, choice.provider, choice.model)
        for role in ModelRole
        for choice in settings.models.roles.of(role).models
    }

    assert names <= set(config.load_dashboard_config().prices)
