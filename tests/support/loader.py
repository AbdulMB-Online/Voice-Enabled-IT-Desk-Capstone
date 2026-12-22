"""Fills the fake service from a dataset file, for tests only.

The service gives records out one at a time and has no bulk export, so nothing in deskagent/
may read a data file. This loader takes only what the API serves: never the caller scripts,
the recognizer's wording or the labels.
"""

import json
from pathlib import Path
from typing import Any

from deskagent.adapters.fake import FakeWorld

ROOT = Path(__file__).resolve().parents[2]
BUILD_SET = ROOT / "data/build/dataset.json"


def load_world(dataset: dict[str, Any]) -> FakeWorld:
    def values(name: str) -> list[Any]:
        return list(dataset[name].values())

    return FakeWorld.model_validate(
        {
            "calls": dataset["calls"],
            "sites": values("sites"),
            "buildings": values("buildings"),
            "components": values("components"),
            "services": values("services"),
            "employees": values("employees"),
            "device_ids": {
                key: employee["device_ids"] for key, employee in dataset["employees"].items()
            },
            "devices": values("devices"),
            "resources": values("resources"),
            "entitlements": dataset["entitlements"],
            "tickets": values("tickets"),
            "incidents": values("incidents"),
            "articles": values("articles"),
            "groups": [{"group_id": key, "name": name} for key, name in dataset["groups"].items()],
            "queues": [{"queue_id": key, "name": name} for key, name in dataset["queues"].items()],
            "policies": [
                {"policy_id": key, "text": text} for key, text in dataset["policies"].items()
            ],
        },
        extra="ignore",
    )


def load_build_set() -> FakeWorld:
    return load_world(json.loads(BUILD_SET.read_text(encoding="utf-8")))
