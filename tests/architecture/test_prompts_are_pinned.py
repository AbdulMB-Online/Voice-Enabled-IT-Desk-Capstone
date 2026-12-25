"""A prompt changes only with a new version: each file is pinned in prompts.lock."""

import hashlib
import json
from pathlib import Path

PROMPTS = Path(__file__).resolve().parents[2] / "deskagent" / "prompts"


def test_prompts_lock_matches_every_prompt_file() -> None:
    lock = json.loads((PROMPTS / "prompts.lock").read_text(encoding="utf-8"))
    versions = [version for prompt in lock.values() for version in prompt["versions"].values()]
    pinned = {version["file"]: version["sha256"] for version in versions}
    found = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in PROMPTS.glob("*.md")
    }

    assert pinned == found
