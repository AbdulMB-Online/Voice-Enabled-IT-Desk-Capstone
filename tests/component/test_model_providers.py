"""Each cloud's adapter against a local server that answers as the cloud does."""

import base64
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx2
import pytest
from botocore.exceptions import UnauthorizedSSOTokenError
from pydantic import SecretStr
from support.broken_service import Behaviour, Broken, broken_service, hang_up, reply, stall
from support.clouds import (
    CLOUDS,
    KEY,
    as_json,
    azure_says,
    bedrock_at,
    bedrock_openai_at,
    bedrock_says,
    bedrock_settings,
)

from deskagent.adapters.llm import bedrock
from deskagent.adapters.llm.azure_openai import azure_client
from deskagent.adapters.llm.bedrock import bedrock_client
from deskagent.adapters.llm.bedrock_openai import bedrock_openai_client
from deskagent.adapters.llm.provider import (
    Misconfigured,
    ModelAnswer,
    ModelRequest,
    ModelTimedOut,
    ModelUnreachable,
    ProviderFailure,
    RateLimited,
    Refused,
    ReplyUnusable,
    SafetyBlocked,
    ask_within,
)
from deskagent.settings import ConfigError

SCHEMA = {
    "type": "object",
    "properties": {"approved": {"type": "boolean"}},
    "required": ["approved"],
    "additionalProperties": False,
}
REQUEST = ModelRequest(
    system="Review the write.",
    user='{"about": "a write"}',
    schema_name="Verdict",
    schema=SCHEMA,
    effort="low",
    max_output_tokens=2000,
)
YES = '{"approved": true}'
SECRET = "planted-secret-5e2b"

each_cloud = pytest.mark.parametrize("cloud", CLOUDS)


async def ask(cloud: str, behaviour: Behaviour, seconds: float = 5) -> tuple[ModelAnswer, Broken]:
    connect, _ = CLOUDS[cloud]
    with broken_service(behaviour) as server:
        async with connect(server.url) as provider:
            return await ask_within(provider, REQUEST, seconds), server


async def failure(cloud: str, behaviour: Behaviour, seconds: float = 5) -> ProviderFailure:
    with pytest.raises(ProviderFailure) as caught:
        await ask(cloud, behaviour, seconds)
    return caught.value


@each_cloud
async def test_provider_gives_the_text_and_what_it_cost(cloud: str) -> None:
    answer, _ = await ask(cloud, as_json(200, CLOUDS[cloud][1](YES)))

    assert answer == ModelAnswer(text=YES, input_tokens=10, output_tokens=2)


async def test_azure_request_keeps_instructions_apart_from_data() -> None:
    _, server = await ask("azure", as_json(200, azure_says(YES)))
    shape = {"name": "Verdict", "strict": True, "schema": SCHEMA}

    assert (server.paths, json.loads(server.bodies[0])) == (
        ["/openai/v1/chat/completions"],
        {
            "model": "gpt-small",
            "messages": [
                {"role": "system", "content": REQUEST.system},
                {"role": "user", "content": REQUEST.user},
            ],
            "response_format": {"type": "json_schema", "json_schema": shape},
            "reasoning_effort": "low",
            "max_completion_tokens": 2000,
        },
    )


async def test_bedrock_request_keeps_instructions_apart_from_data() -> None:
    _, server = await ask("bedrock", as_json(200, bedrock_says(YES)))

    assert (server.paths, json.loads(server.bodies[0])) == (
        ["/v1/messages"],
        {
            "model": "anthropic.claude-haiku-5-5",
            "max_tokens": 2000,
            "system": REQUEST.system,
            "messages": [{"role": "user", "content": REQUEST.user}],
            "output_config": {
                "effort": "low",
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
        },
    )


@each_cloud
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (400, Misconfigured),
        (401, Misconfigured),
        (403, Misconfigured),
        (404, Misconfigured),
        (408, ModelTimedOut),
        (500, ModelUnreachable),
        (503, ModelUnreachable),
        (529, ModelUnreachable),
        (302, Misconfigured),
    ],
)
async def test_provider_status_becomes_a_failure_after_one_request(
    cloud: str, status: int, kind: type[ProviderFailure]
) -> None:
    connect, _ = CLOUDS[cloud]
    with broken_service(as_json(status, {"error": {"message": SECRET}})) as server:
        async with connect(server.url) as provider:
            with pytest.raises(ProviderFailure) as caught:
                await provider.ask(REQUEST, 5)

    assert (type(caught.value), len(server.paths)) == (kind, 1)


@each_cloud
@pytest.mark.parametrize(
    ("headers", "seconds"),
    [
        ({"Retry_After": "7"}, 7.0),
        ({"Retry_After_Ms": "1500", "Retry_After": "2"}, 1.5),
        ({}, None),
        ({"Retry_After": "soon"}, None),
        ({"Retry_After": "nan"}, None),
        ({"Retry_After": "-3"}, None),
    ],
)
async def test_provider_rate_limit_says_how_long_to_wait(
    cloud: str, headers: dict[str, str], seconds: float | None
) -> None:
    limited = await failure(cloud, as_json(429, {"error": {"message": "slow down"}}, **headers))

    assert isinstance(limited, RateLimited) and limited.retry_after == seconds


@each_cloud
async def test_provider_dropped_connection_is_unreachable(cloud: str) -> None:
    assert type(await failure(cloud, hang_up)) is ModelUnreachable


@each_cloud
async def test_provider_silent_cloud_times_out_in_its_own_client(cloud: str) -> None:
    connect, _ = CLOUDS[cloud]
    with broken_service(stall) as server:
        async with connect(server.url) as provider:
            with pytest.raises(ModelTimedOut):
                await provider.ask(REQUEST, 0.1)


@each_cloud
async def test_provider_slow_answer_times_out(cloud: str) -> None:
    def slowly(request: Any) -> None:
        """One byte at a time, which would keep restarting a client's own timeout."""
        body = json.dumps(CLOUDS[cloud][1](YES)).encode()
        request.send_response(200)
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        try:
            for byte in body:
                request.wfile.write(bytes([byte]))
                request.wfile.flush()
                pause.wait(0.02)
        except OSError:
            pass

    pause = threading.Event()

    assert type(await failure(cloud, slowly, seconds=0.2)) is ModelTimedOut


@each_cloud
@pytest.mark.parametrize("body", ["not json", "[]", "{}", '{"choices": [], "content": []}'])
async def test_provider_answer_we_cannot_read_is_unusable(cloud: str, body: str) -> None:
    assert (
        type(await failure(cloud, reply(200, body, Content_Type="application/json")))
        is ReplyUnusable
    )


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (azure_says(None, refusal="I cannot help"), Refused),
        (azure_says(None, finish="content_filter"), SafetyBlocked),
        (azure_says("{", finish="length"), ReplyUnusable),
        (azure_says(None), ReplyUnusable),
        ({**azure_says(None), "choices": []}, ReplyUnusable),
    ],
)
async def test_azure_answer_that_is_no_reply(
    body: dict[str, Any], kind: type[ProviderFailure]
) -> None:
    assert type(await failure("azure", as_json(200, body))) is kind


@pytest.mark.parametrize(
    "error",
    [
        {"code": "content_filter"},
        {"code": "invalid", "innererror": {"code": "ResponsibleAIPolicyViolation"}},
    ],
)
async def test_azure_filtered_prompt_is_a_safety_block(error: dict[str, Any]) -> None:
    behaviour = as_json(400, {"error": {"message": "filtered", **error}})

    assert type(await failure("azure", behaviour)) is SafetyBlocked


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (bedrock_says(None, stop="refusal"), Refused),
        (bedrock_says(None, stop="refusal", category="cyber"), SafetyBlocked),
        (bedrock_says(None, stop="refusal", category="a_new_category"), SafetyBlocked),
        (bedrock_says("{", stop="max_tokens"), ReplyUnusable),
        (bedrock_says("{", stop="schema_enforcement_failed"), ReplyUnusable),
        (bedrock_says(None), ReplyUnusable),
    ],
)
async def test_bedrock_answer_that_is_no_reply(
    body: dict[str, Any], kind: type[ProviderFailure]
) -> None:
    assert type(await failure("bedrock", as_json(200, body))) is kind


async def test_provider_answer_that_is_no_reply_still_counts_its_tokens() -> None:
    refused = await failure("azure", as_json(200, azure_says(None, refusal="no")))

    assert (refused.input_tokens, refused.output_tokens) == (10, 2)


@each_cloud
@pytest.mark.parametrize("status", [200, 400, 401, 500])
async def test_provider_failure_shows_no_key_and_no_words_from_the_answer(
    cloud: str, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    failed = await failure(cloud, as_json(status, {"error": {"message": f"{SECRET} {KEY}"}}))
    # What a traceback would print: the message, and any error it came from.
    shown = f"{failed!r} {failed.__cause__!r} {failed.__suppress_context__} {caplog.text}"

    assert (SECRET in shown, KEY in shown, failed.__suppress_context__) == (False, False, True)


async def test_azure_key_goes_out_as_a_bearer_token() -> None:
    _, server = await ask("azure", as_json(200, azure_says(YES)))

    assert server.headers[0]["authorization"] == f"Bearer {KEY}"


async def test_bedrock_key_goes_out_as_a_bearer_token() -> None:
    _, server = await ask("bedrock", as_json(200, bedrock_says(YES)))

    assert server.headers[0]["authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize(
    "pasted",
    [
        "https://desk.openai.azure.com",
        "https://desk.openai.azure.com/openai/v1",
        "https://desk.openai.azure.com/openai/deployments/x/chat/completions?api-version=2024",
    ],
)
async def test_azure_endpoint_works_however_it_was_copied(pasted: str) -> None:
    async with httpx2.AsyncClient() as http:
        client = azure_client(http, pasted, SecretStr(KEY))

    assert str(client.base_url) == "https://desk.openai.azure.com/openai/v1/"


async def test_bedrock_address_ignores_the_vendors_own_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_BEDROCK_MANTLE_BASE_URL", "https://elsewhere.example")
    async with httpx2.AsyncClient() as http:
        client = bedrock_client(http, bedrock_settings(), unattended=False)

    assert client.base_url.host == "bedrock-mantle.us-east-2.api.aws"


class Found:
    def __init__(self, method: str) -> None:
        self.method = method


def signed_in_by(monkeypatch: pytest.MonkeyPatch, method: str | None) -> None:
    found = None if method is None else Found(method)
    monkeypatch.setattr(bedrock, "find_credentials", lambda _: found)


@pytest.mark.parametrize("name", ["AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY"])
async def test_bedrock_with_aws_credentials_refuses_a_key_the_vendor_would_pick_up(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, SECRET)
    signed_in_by(monkeypatch, "iam-role")
    settings = bedrock_settings(sign_in="aws_credentials", api_key=None)

    async with httpx2.AsyncClient() as http:
        with pytest.raises(ConfigError, match="aws_credentials"):
            bedrock_client(http, settings, unattended=False)


@pytest.mark.parametrize(
    "method", ["sso", "login", "assume-role", "custom-process", "something-new"]
)
async def test_bedrock_deployed_refuses_a_sign_in_that_may_need_a_person(
    monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    signed_in_by(monkeypatch, method)
    settings = bedrock_settings(sign_in="aws_credentials", api_key=None)

    async with httpx2.AsyncClient() as http:
        with pytest.raises(ConfigError, match="without a person"):
            bedrock_client(http, settings, unattended=True)


@pytest.mark.parametrize(
    ("method", "unattended"),
    [("iam-role", True), ("container-role", True), ("env", True), ("sso", False)],
)
async def test_bedrock_accepts_a_sign_in_that_suits_the_mode(
    monkeypatch: pytest.MonkeyPatch, method: str, unattended: bool
) -> None:
    signed_in_by(monkeypatch, method)
    settings = bedrock_settings(sign_in="aws_credentials", api_key=None)

    async with httpx2.AsyncClient() as http:
        assert bedrock_client(http, settings, unattended=unattended).api_key is None


async def test_bedrock_with_no_aws_credentials_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    signed_in_by(monkeypatch, None)
    settings = bedrock_settings(sign_in="aws_credentials", api_key=None)

    async with httpx2.AsyncClient() as http:
        with pytest.raises(ConfigError, match="no AWS credentials"):
            bedrock_client(http, settings, unattended=False)


async def test_bedrock_with_an_unknown_profile_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE"):
        monkeypatch.setenv(name, str(tmp_path / "none"))
    settings = bedrock_settings(sign_in="aws_credentials", api_key=None, profile="nobody")

    async with httpx2.AsyncClient() as http:
        with pytest.raises(ConfigError, match="no AWS credentials"):
            bedrock_client(http, settings, unattended=False)


async def test_bedrock_with_aws_credentials_signs_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET)
    with broken_service(as_json(200, bedrock_says(YES))) as server:
        settings = bedrock_settings(server.url, sign_in="aws_credentials", api_key=None)
        async with httpx2.AsyncClient() as http:
            client = bedrock_client(http, settings, unattended=True)
            await bedrock.BedrockProvider(client, "anthropic.claude-haiku-5-5").ask(REQUEST, 5)

    assert server.headers[0]["authorization"].startswith("AWS4-HMAC-SHA256 ")


async def test_bedrock_sign_in_that_ran_out_is_a_wrong_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with broken_service(as_json(200, bedrock_says(YES))) as server:
        async with bedrock_at(server.url) as provider:

            async def ran_out(**_: object) -> None:
                raise UnauthorizedSSOTokenError

            monkeypatch.setattr(provider._client.messages, "create", ran_out)
            with pytest.raises(Misconfigured):
                await provider.ask(REQUEST, 5)


async def test_azure_error_with_no_details_is_not_a_safety_block() -> None:
    assert type(await failure("azure", reply(400, "no"))) is Misconfigured


# OpenAI's models on Bedrock


BY_AWS = {"sign_in": "aws_credentials", "api_key": None}


@pytest.fixture
def aws_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET)


async def test_bedrock_openai_request_names_the_model_and_the_schema() -> None:
    _, server = await ask("bedrock_openai", as_json(200, azure_says(YES)))
    sent = json.loads(server.bodies[0])

    assert (server.paths, sent["model"], sent["response_format"]["json_schema"]["strict"]) == (
        ["/openai/v1/chat/completions"],
        "us.openai.gpt-small",
        True,
    )


async def test_bedrock_openai_address_is_the_regions_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://elsewhere.example")
    async with httpx2.AsyncClient() as http:
        client = bedrock_openai_client(http, bedrock_settings(), unattended=False)

    assert str(client.base_url) == "https://bedrock-runtime.us-east-2.amazonaws.com/openai/v1/"


async def test_bedrock_openai_key_goes_out_as_a_bearer_token() -> None:
    _, server = await ask("bedrock_openai", as_json(200, azure_says(YES)))

    assert server.headers[0]["authorization"] == f"Bearer {KEY}"


async def sent_with_aws_credentials() -> str:
    with broken_service(as_json(200, azure_says(YES))) as server:
        async with bedrock_openai_at(server.url, **BY_AWS) as provider:
            await provider.ask(REQUEST, 5)
    return str(server.headers[0]["authorization"])


async def test_bedrock_openai_with_aws_credentials_sends_a_short_lived_key(aws_keys: None) -> None:
    sent = (await sent_with_aws_credentials()).removeprefix("Bearer bedrock-api-key-")
    signed = base64.b64decode(sent).decode()

    assert re.findall(r"Action=(\w+)|X-Amz-Expires=(\d+)|/(us-east-2)/", unquote(signed)) == [
        ("CallWithBearerToken", "", ""),
        ("", "", "us-east-2"),
        ("", "900", ""),
    ]


async def test_bedrock_openai_never_sends_the_aws_secret(aws_keys: None) -> None:
    sent = (await sent_with_aws_credentials()).removeprefix("Bearer bedrock-api-key-")

    assert SECRET not in base64.b64decode(sent).decode()


async def test_bedrock_openai_deployed_refuses_a_sign_in_that_may_need_a_person(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signed_in_by(monkeypatch, "sso")

    async with httpx2.AsyncClient() as http:
        with pytest.raises(ConfigError, match="without a person"):
            bedrock_openai_client(http, bedrock_settings(**BY_AWS), unattended=True)


async def test_bedrock_openai_with_no_aws_credentials_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signed_in_by(monkeypatch, None)

    async with httpx2.AsyncClient() as http:
        with pytest.raises(ConfigError, match="no AWS credentials"):
            bedrock_openai_client(http, bedrock_settings(**BY_AWS), unattended=False)


class RanOut(Found):
    """Signed in when the run began, and not any more."""

    def get_frozen_credentials(self) -> None:
        raise UnauthorizedSSOTokenError


async def test_bedrock_openai_sign_in_that_ran_out_is_a_wrong_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bedrock, "find_credentials", lambda _: RanOut("sso"))
    with broken_service(as_json(200, azure_says(YES))) as server:
        async with bedrock_openai_at(server.url, **BY_AWS) as provider:
            with pytest.raises(Misconfigured):
                await provider.ask(REQUEST, 5)
