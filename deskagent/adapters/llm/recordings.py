"""Answers from real models, kept in files and replayed when no model may be called.

A recording is found by a hash of the prompt, the shape of the reply and the screened data, so it
stops being used as soon as any of them changes. The data itself is not kept.
"""

import json
import logging
from collections.abc import Mapping, MutableMapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from deskagent.adapters.llm.requests import Prepared, RequestBook, screen_values
from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.guardrails.model_input import SecretNotIsolated
from deskagent.observability.model_report import ModelReport
from deskagent.ports import LLMPort, ModelInputBlocked, ModelUnavailable
from deskagent.ports.llm import ReplyT
from deskagent.settings import ConfigError

_logger = logging.getLogger(__name__)


class NoRecording(Exception):
    """A test asked for an answer nobody has recorded. Not a PortError, so no agent catches it."""


class Recording(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    key: str
    prompt: str
    version: str
    model: str
    reply: dict[str, Any]


def load_recordings(folder: Path, *, model: str | None = None) -> Mapping[str, Recording]:
    """Every recording, or those of one model, by key. A later line replaces an earlier one."""
    held: dict[str, Recording] = {}
    for file in sorted(folder.glob("*.jsonl")):
        try:
            lines = file.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            raise ConfigError(f"cannot read the recordings in {file.name}") from None
        for number, line in enumerate(lines, start=1):
            try:
                recording = Recording.model_validate_json(line)
            except ValidationError:
                raise ConfigError(f"{file.name} line {number} is not a recording") from None
            if model in (None, recording.model):
                held[recording.key] = recording
    return MappingProxyType(held)


class Recorder:
    """Keeps answers that hold no suspected secret, one file for each prompt."""

    def __init__(self, folder: Path, held: MutableMapping[str, Recording] | None = None) -> None:
        self._folder = folder
        self._held = {} if held is None else held  # so what was just recorded can be replayed

    def keep(self, prepared: Prepared, model: str, reply: Contract) -> None:
        said = reply.model_dump(mode="json")
        if not _is_clean(said):
            _logger.warning("an answer to %s may hold a secret: not recorded", prepared.prompt.name)
            return
        recording = Recording(
            key=prepared.key,
            prompt=prepared.prompt.name,
            version=prepared.prompt.version,
            model=model,
            reply=said,
        )
        path = self._folder / f"{prepared.prompt.name}.jsonl"
        try:
            with path.open("a", encoding="utf-8") as file:
                file.write(recording.model_dump_json() + "\n")
            self._held[recording.key] = recording
        except OSError:  # the call that asked still has its answer
            _logger.error("an answer to %s could not be recorded", prepared.prompt.name)


class RecordedLLM:
    """Answers only from recordings, and needs no credentials.

    With no recording it counts the gap and acts as if no model answered. A strict one, for
    tests, fails instead.
    """

    def __init__(
        self,
        requests: RequestBook,
        recordings: Mapping[str, Recording],
        report: ModelReport,
        *,
        strict: bool = False,
    ) -> None:
        self._requests = requests
        self._recordings = recordings
        self._report = report
        self._strict = strict

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        try:
            prepared = self._requests.prepare(role, prompt, data, reply)
        except ModelInputBlocked:
            await self._report.blocked(context)
            raise
        recording = self._recordings.get(prepared.key)
        answer = _replayed(recording, reply)
        if recording is None or answer is None:
            self._report.not_recorded()
            await self._report.finished(context, prepared.trace(None))
            if self._strict:
                raise NoRecording(f"{prompt} v{prepared.prompt.version} for {role.value}")
            raise ModelUnavailable
        await self._report.finished(context, prepared.trace(recording.model))
        return answer


class RecordingLLM:
    """Asks a model only for what is not recorded yet, so a run that was cut short goes on."""

    def __init__(
        self,
        requests: RequestBook,
        held: Mapping[str, Recording],
        replay: LLMPort,
        asked: LLMPort,
    ) -> None:
        self._requests = requests
        self._held = held
        self._replay = replay
        self._asked = asked

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        try:
            recorded = self._requests.prepare(role, prompt, data, reply).key in self._held
        except ModelInputBlocked:
            recorded = False  # the other one refuses it too, and reports it
        answering = self._replay if recorded else self._asked
        return await answering.complete(context, role, prompt, data, reply)


def _replayed(recording: Recording | None, reply: type[ReplyT]) -> ReplyT | None:
    if recording is None:
        return None
    try:
        return reply.model_validate_json(json.dumps(recording.reply))
    except ValidationError:
        return None


def _is_clean(said: object) -> bool:
    try:
        return bool(screen_values(said) == said)
    except SecretNotIsolated:
        return False
