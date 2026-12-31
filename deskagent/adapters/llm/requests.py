"""Prepares what every provider is sent: screened data, and instructions kept apart from it."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from deskagent.adapters.llm.prompt_book import Prompt, PromptBook
from deskagent.adapters.llm.provider import ModelRequest
from deskagent.adapters.llm.reply_schema import strict_schema
from deskagent.contracts import Contract, ModelRole, ModelTrace, SkippedModel
from deskagent.guardrails.model_input import SecretNotIsolated, screen_model_input
from deskagent.ports import ModelInputBlocked, ModelText
from deskagent.settings import Effort

NOT_SHOWN = "(not shown: the answer may hold a secret)"


@dataclass(frozen=True)
class Prepared:
    role: ModelRole
    prompt: Prompt
    user: str = field(repr=False)
    schema_name: str
    schema: Mapping[str, Any] = field(repr=False)

    @property
    def key(self) -> str:
        """The same for the same question, and different once the prompt or the shape changes."""
        parts = [self.role.value, self.prompt.name, self.prompt.version, self.prompt.sha256]
        whole = json.dumps([*parts, self.schema, self.user], sort_keys=True)
        return hashlib.sha256(whole.encode()).hexdigest()

    def request(self, *, effort: Effort, max_output_tokens: int) -> ModelRequest:
        return ModelRequest(
            system=self.prompt.text,
            user=self.user,
            schema_name=self.schema_name,
            schema=self.schema,
            effort=effort,
            max_output_tokens=max_output_tokens,
        )

    def text(self, answer: Contract | None) -> ModelText:
        """What was sent, as it was sent, and the answer unless it may hold a secret."""
        if answer is None:
            return ModelText(system=self.prompt.text, user=self.user)
        said = answer.model_dump(mode="json")
        shown = json.dumps(said, ensure_ascii=False) if is_clean(said) else NOT_SHOWN
        return ModelText(system=self.prompt.text, user=self.user, answer=shown)

    def trace(
        self,
        model: str | None,
        skipped: tuple[SkippedModel, ...] = (),
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> ModelTrace:
        return ModelTrace(
            role=self.role,
            prompt=self.prompt.name,
            prompt_version=self.prompt.version,
            prompt_hash=self.prompt.sha256,
            model=model,
            skipped=skipped,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )


class RequestBook:
    """The one way a request is made, so no provider can be sent text that was not screened."""

    def __init__(self, prompts: PromptBook) -> None:
        self._prompts = prompts

    def prepare(
        self, role: ModelRole, prompt: str, data: Contract, reply: type[Contract]
    ) -> Prepared:
        """Raises ModelInputBlocked when a suspected secret cannot be cut out."""
        try:
            screened = screen_values(data.model_dump(mode="json"))
        except SecretNotIsolated:
            raise ModelInputBlocked from None
        return Prepared(
            role=role,
            prompt=self._prompts.get(prompt),
            user=json.dumps(screened, ensure_ascii=False),
            schema_name=reply.__name__,
            schema=strict_schema(reply),
        )


def is_clean(said: object) -> bool:
    """Whether the screen would leave an answer as it is."""
    try:
        return bool(screen_values(said) == said)
    except SecretNotIsolated:
        return False


def screen_values(value: Any) -> Any:
    """Every text in a JSON value, screened."""
    if isinstance(value, str):
        return screen_model_input(value)
    if isinstance(value, list):
        return [screen_values(item) for item in value]
    if isinstance(value, dict):
        if any(screen_model_input(name) != name for name in value):
            raise SecretNotIsolated  # hiding part of a name could make two of them the same
        return {name: screen_values(item) for name, item in value.items()}
    return value
