"""Tests for records in other styles. Run: python -m pytest evals/policy_set/test_styles.py -q"""

from __future__ import annotations

import copy
import json
import random
import sys
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import styles  # noqa: E402

Json = dict[str, Any]
WORLD: Json = json.loads((ROOT / "data/build/dataset.json").read_text(encoding="utf-8"))
KNOWN = styles.load(styles.KNOWN)
STYLE = KNOWN["articles"][0]


def restyled() -> Json:
    world = copy.deepcopy(WORLD)
    styles.restyle(world, KNOWN, random.Random(1))
    return world


def test_restyle_leaves_every_other_record_and_call_as_it_was() -> None:
    now = restyled()
    changed = {name for name in WORLD if now[name] != WORLD[name]}

    assert changed == {"articles", "entitlements", "incidents"}


def test_restyle_keeps_the_worlds_own_words() -> None:
    assert restyled()["_own_words"] == {
        "articles": WORLD["articles"],
        "entitlements": WORLD["entitlements"],
    }


def test_restyle_rewrites_every_article() -> None:
    now = restyled()["articles"]

    assert not [ref for ref, was in WORLD["articles"].items() if now[ref]["text"] == was["text"]]


def test_restyle_keeps_every_step_of_every_article() -> None:
    now = restyled()["articles"]
    lost = [
        ref
        for ref, was in WORLD["articles"].items()
        for line in was["text"].splitlines()
        if line[:1].isdigit() and line.split(". ", 1)[1] not in now[ref]["text"]
    ]

    assert lost == []


def test_restyle_changes_nothing_of_an_incident_but_its_next_update() -> None:
    now = restyled()["incidents"]

    assert {ref: held | {"next_update": None} for ref, held in now.items()} == {
        ref: held | {"next_update": None} for ref, held in WORLD["incidents"].items()
    }


def test_written_numbers_the_steps_and_names_the_models() -> None:
    title, text = styles.written(
        STYLE, "Huddle", "no sound", "Video works.", "Harbor", "Vale 14", ["Close it.", "Open it."]
    )

    assert (title, text) == (
        "Huddle: no sound",
        "# Huddle: no sound\n\nApplies to: laptops still on the Harbor build, models Vale 14 only."
        "\n\n1. Close it.\n2. Open it.\n",
    )


@pytest.mark.parametrize("path", [styles.KNOWN, styles.UNSEEN], ids=["known", "unseen"])
def test_problems_finds_none_in_the_files_we_use(path: Path) -> None:
    assert styles.problems(json.loads(path.read_text(encoding="utf-8"))) == []


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"articles": [STYLE | {"condition": "All laptops."}]}, "condition must use ['image']"),
        ({"articles": [STYLE | {"text": "{condition}"}]}, "text must use"),
        ({"articles": [STYLE | {"title": "Help"} | {"text": "{condition}{steps}"}]}, "uses what"),
        ({"articles": [{"title": "{what}"}]}, "exactly these fields"),
        ({"explainers": [{"title": "{what}", "text": ""}]}, "may use only service"),
        ({"owner_removed": KNOWN["not_owner_removed"]}, "the same reason"),
        ({"update_times": ["%H:%M", "%H:%M"]}, "holds one twice"),
        ({"update_times": []}, "update_times is missing or empty"),
        ({"more": []}, "only these are allowed"),
    ],
)
def test_problems_names_what_is_wrong_with_a_style(change: Json, said: str) -> None:
    assert said in "\n".join(styles.problems(KNOWN | change))
