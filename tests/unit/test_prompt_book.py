"""Prompts are loaded once at startup, and only exactly as they were pinned."""

import hashlib
import json
from pathlib import Path

import pytest

from deskagent.adapters.llm.prompt_book import PROMPTS_FOLDER, PromptBook, UnknownPrompt
from deskagent.agents.caller_reading import PROMPT as READ_CALLER
from deskagent.agents.critic import REVIEW_PROMPT
from deskagent.agents.triage import COMPARE_PROMPT, COMPROMISE_PROMPT, SYMPTOM_PROMPT
from deskagent.settings import ConfigError

TEXT = "Sort the fault.\n"


def folder(tmp_path: Path, text: str = TEXT, **entry: object) -> Path:
    (tmp_path / "sort.v1.md").write_text(text, encoding="utf-8")
    pinned = {"file": "sort.v1.md", "sha256": hashlib.sha256(text.encode()).hexdigest()}
    lock = {"sort": {"current": 1, "versions": {"1": pinned}, **entry}}
    (tmp_path / "prompts.lock").write_text(json.dumps(lock), encoding="utf-8")
    return tmp_path


def test_prompt_book_gives_the_text_with_its_version(tmp_path: Path) -> None:
    prompt = PromptBook.load(folder(tmp_path)).get("sort")

    assert (prompt.text, prompt.version) == (TEXT, "1")


def test_prompt_book_changed_file_is_refused(tmp_path: Path) -> None:
    where = folder(tmp_path)
    (where / "sort.v1.md").write_text("Sort it another way.\n", encoding="utf-8")

    with pytest.raises(ConfigError, match=r"sort\.v1\.md"):
        PromptBook.load(where)


def test_prompt_book_changed_older_version_is_refused(tmp_path: Path) -> None:
    where = folder(tmp_path)
    lock = json.loads((where / "prompts.lock").read_text("utf-8"))
    lock["sort"]["versions"]["0"] = {"file": "sort.v0.md", "sha256": "0" * 64}
    (where / "sort.v0.md").write_text("old", encoding="utf-8")
    (where / "prompts.lock").write_text(json.dumps(lock), encoding="utf-8")

    with pytest.raises(ConfigError, match=r"sort\.v0\.md"):
        PromptBook.load(where)


def test_prompt_book_prompt_in_use_with_a_blank_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="blank"):
        PromptBook.load(folder(tmp_path, "Sort this: {text}\n"))


def test_prompt_book_current_version_that_is_not_kept_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="sort"):
        PromptBook.load(folder(tmp_path, current=2))


@pytest.mark.parametrize("lock", ["{", "[]", '{"sort": {}}'])
def test_prompt_book_broken_lock_is_refused(tmp_path: Path, lock: str) -> None:
    where = folder(tmp_path)
    (where / "prompts.lock").write_text(lock, encoding="utf-8")

    with pytest.raises(ConfigError, match=r"prompts\.lock"):
        PromptBook.load(where)


def test_prompt_book_missing_file_is_refused(tmp_path: Path) -> None:
    where = folder(tmp_path)
    (where / "sort.v1.md").unlink()

    with pytest.raises(ConfigError, match=r"sort\.v1\.md"):
        PromptBook.load(where)


def test_prompt_book_unknown_prompt_is_a_mistake_in_our_code(tmp_path: Path) -> None:
    with pytest.raises(UnknownPrompt):
        PromptBook.load(folder(tmp_path)).get("guess")


@pytest.mark.parametrize(
    ("name", "version"),
    [
        (SYMPTOM_PROMPT, "3"),
        (COMPARE_PROMPT, "2"),
        (COMPROMISE_PROMPT, "3"),
        (READ_CALLER, "1"),
        (REVIEW_PROMPT, "5"),
    ],
)
def test_prompt_book_has_every_prompt_an_agent_asks_for(name: str, version: str) -> None:
    assert PromptBook.load(PROMPTS_FOLDER).get(name).version == version
