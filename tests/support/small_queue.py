"""Some calls of the build set, with every record kept, so a whole run is quick."""

import json
from pathlib import Path

from support.triage_facts import DATASET, LABELS


def write_small_queue(folder: Path, *prefixes: str) -> tuple[Path, Path]:
    """The data folder and the labels, holding the first call of each scenario named."""
    chosen = [
        next(i for i, label in sorted(LABELS.items()) if label["typology"].startswith(prefix))
        for prefix in prefixes
    ]
    return write_queue(folder, chosen)


def write_queue(folder: Path, chosen: list[str]) -> tuple[Path, Path]:
    data = folder / "data"
    data.mkdir()
    world = {
        **DATASET,
        "calls": [call for call in DATASET["calls"] if call["call_id"] in chosen],
        "scripts": {call: DATASET["scripts"][call] for call in chosen},
    }
    (data / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
    labels = folder / "labels.json"
    labels.write_text(json.dumps({call: LABELS[call] for call in chosen}), encoding="utf-8")
    return data, labels
