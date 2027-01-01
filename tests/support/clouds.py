"""Stands in for the two clouds: a local server that answers as each one's API does."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from pydantic import SecretStr

from deskagent.adapters.llm.azure_openai import AzureProvider, azure_client
from deskagent.adapters.llm.bedrock import BedrockProvider, bedrock_client
from deskagent.adapters.llm.bedrock_openai import BedrockOpenAIProvider, bedrock_openai_client
from deskagent.adapters.llm.provider import ModelProvider
from deskagent.settings import BedrockSettings, BedrockSignIn
from support.broken_service import Behaviour, reply

KEY = "planted-key-41d7"


def as_json(status: int, body: object, **headers: str) -> Behaviour:
    return reply(status, json.dumps(body), Content_Type="application/json", **headers)


def azure_says(
    text: str | None, *, finish: str = "stop", refusal: str | None = None
) -> dict[str, Any]:
    return {
        "id": "chat-1",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-small",
        "choices": [
            {
                "index": 0,
                "finish_reason": finish,
                "message": {"role": "assistant", "content": text, "refusal": refusal},
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
    }


def bedrock_says(
    text: str | None, *, stop: str = "end_turn", category: str | None = None
) -> dict[str, Any]:
    thinking = {"type": "thinking", "thinking": "", "signature": "s"}
    details = {"type": "refusal", "category": category, "explanation": None}
    return {
        "id": "msg-1",
        "type": "message",
        "role": "assistant",
        "model": "anthropic.claude-haiku-5-5",
        "content": [thinking, *([] if text is None else [{"type": "text", "text": text}])],
        "stop_reason": stop,
        "stop_details": details if stop == "refusal" else None,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }


def bedrock_settings(url: str | None = None, **changes: Any) -> BedrockSettings:
    return BedrockSettings.model_validate(
        {
            "region": "us-east-2",
            "endpoint": url,
            "sign_in": BedrockSignIn.API_KEY,
            "api_key": SecretStr(KEY),
            **changes,
        }
    )


@asynccontextmanager
async def azure_at(url: str) -> AsyncIterator[ModelProvider]:
    async with httpx2.AsyncClient() as http:
        yield AzureProvider(azure_client(http, url, SecretStr(KEY)), "gpt-small")


@asynccontextmanager
async def bedrock_at(url: str) -> AsyncIterator[ModelProvider]:
    async with httpx2.AsyncClient() as http:
        client = bedrock_client(http, bedrock_settings(url), unattended=False)
        yield BedrockProvider(client, "anthropic.claude-haiku-5-5")


@asynccontextmanager
async def bedrock_openai_at(url: str, **changes: Any) -> AsyncIterator[ModelProvider]:
    async with httpx2.AsyncClient() as http:
        client = bedrock_openai_client(http, bedrock_settings(url, **changes), unattended=False)
        yield BedrockOpenAIProvider(client, "us.openai.gpt-small")


CLOUDS: dict[str, tuple[Callable[..., Any], Callable[..., dict[str, Any]]]] = {
    "azure": (azure_at, azure_says),
    "bedrock": (bedrock_at, bedrock_says),
    "bedrock_openai": (bedrock_openai_at, azure_says),  # both answer in OpenAI's format
}
