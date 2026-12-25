"""One model deployed in Azure OpenAI, through its v1 Chat Completions API.

Chat Completions, because the Responses API keeps each conversation unless told not to.
Errors are raised "from None": the originals hold the request and the provider's words.
"""

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx2
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, OpenAIError
from pydantic import BaseModel, SecretStr, ValidationError

from deskagent.adapters.llm.cloud import failure_for
from deskagent.adapters.llm.provider import (
    ModelAnswer,
    ModelRequest,
    ModelTimedOut,
    ModelUnreachable,
    Refused,
    ReplyUnusable,
    SafetyBlocked,
)

_FILTERED = frozenset({"content_filter", "ResponsibleAIPolicyViolation"})


def azure_client(http: httpx2.AsyncClient, endpoint: str, key: SecretStr) -> AsyncOpenAI:
    """Only the host is taken from the endpoint, so any address copied from Azure works."""
    where = urlsplit(endpoint)
    return AsyncOpenAI(
        base_url=f"{where.scheme}://{where.netloc}/openai/v1/",
        api_key=key.get_secret_value(),
        max_retries=0,
        http_client=http,
    )


class _Message(BaseModel):
    content: str | None = None
    refusal: str | None = None


class _Choice(BaseModel):
    finish_reason: str
    message: _Message


class _Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class _Completion(BaseModel):
    """The client does not check what it is given, so this does."""

    choices: list[_Choice]
    usage: _Usage | None = None


class AzureProvider:
    def __init__(self, client: AsyncOpenAI, deployment: str) -> None:
        self._client = client
        self._deployment = deployment

    async def ask(self, request: ModelRequest, seconds: float) -> ModelAnswer:
        try:
            completion = await self._client.chat.completions.create(
                **_body(self._deployment, request, seconds)
            )
        except APITimeoutError:
            raise ModelTimedOut from None
        except APIConnectionError:
            raise ModelUnreachable from None
        except APIStatusError as error:
            if error.status_code == 400 and _was_filtered(error.body):
                raise SafetyBlocked from None
            raise failure_for(error.status_code, error.response.headers) from None
        except (OpenAIError, ValueError):  # an answer that is not JSON
            raise ReplyUnusable from None
        try:
            return _answer(_Completion.model_validate(completion, from_attributes=True))
        except ValidationError:
            raise ReplyUnusable from None


def _body(deployment: str, request: ModelRequest, seconds: float) -> dict[str, Any]:
    shape = {"name": request.schema_name, "strict": True, "schema": dict(request.schema)}
    return {
        "model": deployment,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.user},
        ],
        "response_format": {"type": "json_schema", "json_schema": shape},
        "reasoning_effort": request.effort,
        "max_completion_tokens": request.max_output_tokens,
        "timeout": seconds,
    }


def _was_filtered(body: object) -> bool:
    """The client has already taken the body out of its "error" wrapper."""
    if not isinstance(body, Mapping):
        return False
    inner = body.get("innererror")
    codes = {body.get("code"), inner.get("code") if isinstance(inner, Mapping) else None}
    return bool(codes & _FILTERED)


def _answer(completion: _Completion) -> ModelAnswer:
    usage = completion.usage or _Usage()
    spent = (usage.prompt_tokens, usage.completion_tokens)
    if not completion.choices:
        raise ReplyUnusable(*spent)
    choice = completion.choices[0]
    if choice.finish_reason == "content_filter":
        raise SafetyBlocked(*spent)
    if choice.message.refusal:
        raise Refused(*spent)
    if choice.finish_reason != "stop" or not choice.message.content:
        raise ReplyUnusable(*spent)
    return ModelAnswer(choice.message.content, *spent)
