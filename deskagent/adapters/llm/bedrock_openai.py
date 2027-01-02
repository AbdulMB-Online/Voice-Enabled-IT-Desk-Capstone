"""One OpenAI model on Amazon Bedrock, through the same Chat Completions API as on Azure.

With AWS credentials, each request goes out with a key made for it from them. The key lasts a few
minutes, so nothing has to be renewed during a run, and the credentials never leave the machine.
"""

import asyncio
import base64
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

import httpx2
from botocore.auth import SigV4QueryAuth  # type: ignore[import-untyped]
from botocore.awsrequest import AWSRequest  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError  # type: ignore[import-untyped]
from openai import AsyncOpenAI

from deskagent.adapters.llm.azure_openai import AzureProvider
from deskagent.adapters.llm.bedrock import check_credentials
from deskagent.adapters.llm.provider import Misconfigured, ModelAnswer, ModelRequest
from deskagent.settings import BedrockSettings, BedrockSignIn

_KEY_LASTS_SECONDS = 900
_SIGNER = "bedrock.amazonaws.com"  # the same in every region


def is_openai(model: str) -> bool:
    """Bedrock's names carry the vendor: "openai.gpt-6-luna", "us.openai.gpt-6-luna"."""
    return "openai" in model.split(".")


def bedrock_openai_client(
    http: httpx2.AsyncClient, settings: BedrockSettings, *, unattended: bool
) -> AsyncOpenAI:
    """Raises ConfigError when the sign-in named in the settings cannot be used.

    The address is always given, because the client would otherwise take one from a variable
    of its own.
    """
    key: str | Callable[[], Awaitable[str]]
    if settings.sign_in is BedrockSignIn.API_KEY:
        key = settings.api_key.get_secret_value() if settings.api_key is not None else ""
    else:
        key = _key_maker(
            check_credentials(settings.profile, unattended=unattended), settings.region
        )
    return AsyncOpenAI(base_url=_address(settings), api_key=key, max_retries=0, http_client=http)


class BedrockOpenAIProvider(AzureProvider):
    async def ask(self, request: ModelRequest, seconds: float) -> ModelAnswer:
        try:
            return await super().ask(request, seconds)
        except (BotoCoreError, RuntimeError):  # the sign-in ran out, or is no longer there
            raise Misconfigured from None


def _address(settings: BedrockSettings) -> str:
    """Only the host is taken from a private endpoint."""
    if settings.endpoint is None:
        return f"https://bedrock-runtime.{settings.region}.amazonaws.com/openai/v1/"
    where = urlsplit(str(settings.endpoint))
    return f"{where.scheme}://{where.netloc}/openai/v1/"


def _key_maker(credentials: Any, region: str) -> Callable[[], Awaitable[str]]:
    async def make() -> str:
        # Credentials that have run out are renewed here, which may wait on a network.
        return await asyncio.to_thread(_short_lived_key, credentials, region)

    return make


def _short_lived_key(credentials: Any, region: str) -> str:
    """What AWS's own key generator makes: a signed address, which only this signer can make."""
    asked = AWSRequest(
        "POST",
        f"https://{_SIGNER}/",
        headers={"host": _SIGNER},
        params={"Action": "CallWithBearerToken"},
    )
    signer = SigV4QueryAuth(
        credentials.get_frozen_credentials(), "bedrock", region, expires=_KEY_LASTS_SECONDS
    )
    signer.add_auth(asked)
    signed = f"{asked.url.removeprefix('https://')}&Version=1"
    return "bedrock-api-key-" + base64.b64encode(signed.encode()).decode()
