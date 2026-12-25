"""The prompts, read once at startup and only exactly as prompts.lock pins them."""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, RootModel, ValidationError

from deskagent.settings import ConfigError

PROMPTS_FOLDER = Path(__file__).resolve().parents[2] / "prompts"
LOCK = "prompts.lock"

_BLANK = re.compile(r"\{\w+\}")  # text put into one would sit among our own instructions


class UnknownPrompt(Exception):
    """Our own code asked for a prompt that does not exist."""


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    sha256: str
    text: str


class _Pinned(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str
    sha256: str


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current: int
    versions: dict[str, _Pinned]


class _Lock(RootModel[dict[str, _Entry]]):
    pass


class PromptBook:
    def __init__(self, prompts: Mapping[str, Prompt]) -> None:
        self._prompts = dict(prompts)

    @classmethod
    def load(cls, folder: Path = PROMPTS_FOLDER) -> "PromptBook":
        """Raises ConfigError if any version kept is missing or has changed."""
        try:
            lock = _Lock.model_validate_json((folder / LOCK).read_text(encoding="utf-8")).root
        except (OSError, UnicodeDecodeError, ValidationError):
            raise ConfigError(f"{LOCK} cannot be read") from None
        return cls({name: _current(folder, name, entry) for name, entry in lock.items()})

    def get(self, name: str) -> Prompt:
        if name not in self._prompts:
            raise UnknownPrompt(name)
        return self._prompts[name]


def _current(folder: Path, name: str, entry: _Entry) -> Prompt:
    texts = {version: _pinned_text(folder, pinned) for version, pinned in entry.versions.items()}
    version = str(entry.current)
    if version not in texts:
        raise ConfigError(f"{LOCK}: the version of {name} in use is not one of those kept")
    if _BLANK.search(texts[version]):
        raise ConfigError(f"{entry.versions[version].file} has a blank: send data apart from it")
    return Prompt(name, version, entry.versions[version].sha256, texts[version])


def _pinned_text(folder: Path, pinned: _Pinned) -> str:
    try:
        content = (folder / pinned.file).read_bytes()
        text = content.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise ConfigError(f"cannot read the prompt {pinned.file}") from None
    if hashlib.sha256(content).hexdigest() != pinned.sha256:
        raise ConfigError(f"{pinned.file} is not as {LOCK} pins it: add a new version instead")
    return text
