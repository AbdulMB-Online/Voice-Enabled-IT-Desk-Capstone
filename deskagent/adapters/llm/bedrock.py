"""One Claude model on Amazon Bedrock, through the Messages API.

Errors are raised "from None": the originals hold the request and the provider's words.
"""

from typing import Any

import boto3  # type: ignore[import-untyped]
import httpx2
from anthropic import (
    AnthropicError,
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncAnthropicBedrockMantle,
)
from botocore.exceptions import BotoCoreError  # type: ignore[import-untyped]
from pydantic import BaseModel, ValidationError

from deskagent.adapters.llm.cloud import failure_for
from deskagent.adapters.llm.provider import (
    Misconfigured,
    ModelAnswer,
    ModelRequest,
    ModelTimedOut,
    ModelUnreachable,
    Refused,
    ReplyUnusable,
    SafetyBlocked,
)
from deskagent.settings import BedrockSettings, BedrockSignIn, ConfigError

# How the AWS SDK names the sources that last, or renew themselves, with nobody signing in.
# assume-role is left out: the role it starts from may itself come from single sign-on.
_UNATTENDED = frozenset(
    {
        "assume-role-with-web-identity",
        "container-role",
        "env",
        "iam-role",
        "shared-credentials-file",
    }
)


def bedrock_client(
    http: httpx2.AsyncClient, settings: BedrockSettings, *, unattended: bool
) -> AsyncAnthropicBedrockMantle:
    """Raises ConfigError when the sign-in named in the settings cannot be used.

    The address is always given, because the client would otherwise take one from a variable
    of its own.
    """
    by_key = settings.sign_in is BedrockSignIn.API_KEY
    if not by_key:
        check_credentials(settings.profile, unattended=unattended)
    key = settings.api_key if by_key else None
    client = AsyncAnthropicBedrockMantle(
        aws_region=settings.region,
        aws_profile=None if by_key else settings.profile,
        api_key=key.get_secret_value() if key is not None else None,
        base_url=_address(settings),
        max_retries=0,
        http_client=http,
        open_telemetry=False,  # its content setting would put whole requests into spans
    )
    if not by_key and client.api_key is not None:
        # The client prefers a key in a variable of its own to the credentials we chose.
        raise ConfigError(
            "bedrock.sign_in is aws_credentials, but a Bedrock key is also set: remove"
            " AWS_BEARER_TOKEN_BEDROCK and ANTHROPIC_AWS_API_KEY"
        )
    return client


def _address(settings: BedrockSettings) -> str:
    if settings.endpoint is not None:
        return str(settings.endpoint)
    return f"https://bedrock-mantle.{settings.region}.api.aws/anthropic"


def check_credentials(profile: str | None, *, unattended: bool) -> Any:
    """The AWS credentials, which renew themselves. Raises ConfigError if they will not do."""
    try:
        found = find_credentials(profile)
    except BotoCoreError:
        found = None
    if found is None:
        raise ConfigError("no AWS credentials: sign in, name a profile or use a Bedrock key")
    if unattended and found.method not in _UNATTENDED:
        raise ConfigError(
            "a deployed run must sign in to AWS without a person: use a role, a web identity,"
            " access keys or a Bedrock key"
        )
    return found


def find_credentials(profile: str | None) -> Any:
    return boto3.Session(profile_name=profile).get_credentials()


class _Block(BaseModel):
    type: str
    text: str | None = None


class _StopDetails(BaseModel):
    category: str | None = None


class _Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class _Message(BaseModel):
    """The client does not check what it is given, so this does."""

    content: list[_Block]
    stop_reason: str
    stop_details: _StopDetails | None = None
    usage: _Usage


class BedrockProvider:
    def __init__(self, client: AsyncAnthropicBedrockMantle, model: str) -> None:
        self._client = client
        self._model = model

    async def ask(self, request: ModelRequest, seconds: float) -> ModelAnswer:
        try:
            message = await self._client.messages.create(
                model=self._model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user}],
                output_config={
                    "effort": request.effort,
                    "format": {"type": "json_schema", "schema": dict(request.schema)},
                },
                timeout=seconds,
            )
        except APITimeoutError:
            raise ModelTimedOut from None
        except APIConnectionError:
            raise ModelUnreachable from None
        except APIStatusError as error:
            raise failure_for(error.status_code, error.response.headers) from None
        except (BotoCoreError, RuntimeError):  # the sign-in ran out, or is no longer there
            raise Misconfigured from None
        except (AnthropicError, ValueError):  # an answer that is not JSON
            raise ReplyUnusable from None
        try:
            return _answer(_Message.model_validate(message, from_attributes=True))
        except ValidationError:
            raise ReplyUnusable from None


def _answer(message: _Message) -> ModelAnswer:
    spent = (message.usage.input_tokens, message.usage.output_tokens)
    if message.stop_reason == "refusal":
        named = message.stop_details is not None and message.stop_details.category is not None
        raise SafetyBlocked(*spent) if named else Refused(*spent)
    text = "".join(block.text or "" for block in message.content if block.type == "text")
    if message.stop_reason != "end_turn" or not text:
        raise ReplyUnusable(*spent)
    return ModelAnswer(text, *spent)
