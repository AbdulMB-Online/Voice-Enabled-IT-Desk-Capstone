"""What build-set callers say when asked for a detail, and the answers accepted. Tests only."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deskagent.contracts import HeardText

ROOT = Path(__file__).resolve().parents[2]
DATASET: dict[str, Any] = json.loads((ROOT / "data/build/dataset.json").read_text("utf-8"))


@dataclass(frozen=True)
class SpokenAnswer:
    call_id: str
    ask: int
    guesses: tuple[HeardText, ...]
    accepted: frozenset[str]


def plain(value: str) -> str:
    """The form the caller scripts compare answers in: lower case, letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", value.lower())


def spoken_answers(slot: str) -> list[SpokenAnswer]:
    """Every answer to a question about this slot, leaving out those that accept anything."""
    return [
        SpokenAnswer(
            call_id,
            ask,
            tuple(HeardText.model_validate(guess) for guess in guesses),
            frozenset(script["slots"][slot]["accept"]),
        )
        for call_id, script in DATASET["scripts"].items()
        if slot in script["slots"] and "*" not in script["slots"][slot]["accept"]
        for ask, guesses in enumerate(script["slots"][slot]["say"])
    ]
