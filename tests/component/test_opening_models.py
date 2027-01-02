"""What each mode answers with, and the check made before a live or deployed run."""

import json
import time
from collections.abc import Awaitable, Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
from support.broken_service import Behaviour, Broken, broken_service, in_turn, stall
from support.clouds import KEY, as_json, azure_says, bedrock_says
from support.models import CTX, NOW
from support.models_config import URL
from support.resilience import Heard

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.llm.opening import (
    ModelsNotReady,
    check_models,
    open_models,
    open_one_model,
)
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import ModelRole, RedactedText
from deskagent.domain.triage.symptom import SymptomQuestion, SymptomReply
from deskagent.observability.model_report import ModelReport
from deskagent.ports import LLMPort, ModelInputBlocked, ModelUnavailable
from deskagent.settings import ConfigError, Settings, load_settings

READY = '{"ready": true}'
AZURE_UP = as_json(200, azure_says(READY))
BEDROCK_UP = as_json(200, azure_says(READY))
DOWN = as_json(503, {})
BAD_KEY = as_json(401, {})
LUNA, TERRA, SOL = "azure.gpt-6-luna", "azure.gpt-6.1-terra", "azure.gpt-6.2-sol"
LUNA_TOO, TERRA_TOO, SOL_TOO = (
    f"bedrock.us.openai.gpt-{name}" for name in ("6-luna", "6.1-terra", "6.2-sol")
)

QUESTION = SymptomQuestion(text=RedactedText("the screen stays blank"), codes=("display", "sound"))
ANSWER = {"code": "display"}

Load = Callable[..., Settings]


@pytest.fixture
def load(monkeypatch: pytest.MonkeyPatch) -> Load:
    """The shipped settings, pointed at local servers."""

    def start(azure: str, bedrock: str, mode: str = "live") -> Settings:
        monkeypatch.setenv("DESK_AZURE__ENDPOINT", azure)
        monkeypatch.setenv("DESK_AZURE__API_KEY", KEY)
        monkeypatch.setenv("DESK_BEDROCK__ENDPOINT", bedrock)
        monkeypatch.setenv("DESK_BEDROCK__API_KEY", KEY)
        monkeypatch.setenv("DESK_BEDROCK__SIGN_IN", "api_key")
        return load_settings(mode=mode, service_url=URL)

    return start


def new_report() -> ModelReport:
    return ModelReport(MemoryStores().ports().traces, FixedClock(NOW))


async def with_clouds(
    load: Load,
    azure: Behaviour,
    bedrock: Behaviour,
    work: Callable[[Settings], Awaitable[object]],
) -> tuple[object, Broken, Broken]:
    with broken_service(azure) as one, broken_service(bedrock) as two:
        return await work(load(one.url, two.url)), one, two


async def only_open(settings: Settings) -> None:
    async with open_models(settings, new_report(), Heard()):
        pass


async def ask(llm: LLMPort) -> SymptomReply:
    return await llm.complete(CTX, ModelRole.TRIAGE, "symptom", QUESTION, SymptomReply)


async def test_check_models_asks_each_model_once(load: Load) -> None:
    checked, azure, bedrock = await with_clouds(load, AZURE_UP, BEDROCK_UP, check_models)

    assert (dict(checked.problems), len(azure.paths), len(bedrock.paths)) == (
        dict.fromkeys((LUNA, TERRA, SOL, LUNA_TOO, TERRA_TOO, SOL_TOO)),
        3,
        3,
    )


async def test_check_models_says_what_is_wrong_with_each(load: Load) -> None:
    checked, _, _ = await with_clouds(load, BAD_KEY, BEDROCK_UP, check_models)

    assert (checked.problems[SOL], checked.problems[SOL_TOO]) == ("misconfigured", None)


async def test_opening_models_warns_about_one_that_does_not_answer(
    load: Load, caplog: pytest.LogCaptureFixture
) -> None:
    await with_clouds(load, DOWN, BEDROCK_UP, only_open)

    assert sorted(record.getMessage() for record in caplog.records) == [
        f"{name} did not pass the startup check: unreachable" for name in (LUNA, TERRA, SOL)
    ]


async def test_opening_models_stops_when_a_role_has_none(load: Load) -> None:
    with pytest.raises(ModelsNotReady) as caught:
        await with_clouds(load, DOWN, BAD_KEY, only_open)

    message = str(caught.value)
    assert ("critic" in message, f"{SOL}: unreachable" in message, KEY in message) == (
        True,
        True,
        False,
    )


async def test_opening_models_offline_contacts_nobody(load: Load) -> None:
    with broken_service(AZURE_UP) as azure, broken_service(BEDROCK_UP) as bedrock:
        await only_open(load(azure.url, bedrock.url, mode="offline"))

    assert (azure.paths, bedrock.paths) == ([], [])


async def test_opening_models_offline_has_no_answer_that_was_not_recorded(load: Load) -> None:
    async with open_models(load(URL, URL, mode="offline"), new_report(), Heard()) as llm:
        with pytest.raises(ModelUnavailable):
            await ask(llm)


async def test_opening_models_offline_cannot_record(load: Load, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="offline"):
        async with open_models(
            load(URL, URL, mode="offline"), new_report(), Heard(), record_to=tmp_path
        ):
            pass


async def test_opening_models_live_falls_back_and_records_for_offline(
    load: Load, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = json.dumps(ANSWER)
    azure = in_turn(AZURE_UP, AZURE_UP, AZURE_UP, as_json(400, {}))
    bedrock = in_turn(BEDROCK_UP, BEDROCK_UP, BEDROCK_UP, as_json(200, azure_says(said)))
    live, replayed = new_report(), new_report()

    async def record(settings: Settings) -> None:
        async with open_models(settings, live, Heard(), record_to=tmp_path / "kept") as llm:
            await ask(llm)

    await with_clouds(load, azure, bedrock, record)
    monkeypatch.setenv("DESK_MODELS__RECORDINGS_FOLDER", str(tmp_path / "kept"))
    async with open_models(load(URL, URL, mode="offline"), replayed, Heard()) as llm:
        reply = await ask(llm)

    assert (
        reply.model_dump(mode="json"),
        dict(live.use.answered),
        dict(replayed.use.answered),
    ) == (
        ANSWER,
        {TERRA_TOO: 1},
        {TERRA_TOO: 1},
    )


async def test_opening_models_reply_that_does_not_fit_fails_the_check(load: Load) -> None:
    wrong = as_json(200, azure_says('{"ready": "perhaps"}'))
    checked, _, _ = await with_clouds(load, wrong, BEDROCK_UP, check_models)

    assert checked.problems[SOL] == "did_not_fit"


async def test_opening_models_folder_for_recordings_must_be_writable(
    load: Load, tmp_path: Path
) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")

    with pytest.raises(ConfigError, match="recordings"):
        async with open_models(
            load(URL, URL), new_report(), Heard(), record_to=tmp_path / "file" / "kept"
        ):
            pass


async def test_opening_models_on_one_cloud_needs_no_sign_in_to_the_other(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    only_azure = [
        {"provider": "azure", "model": size, "effort": "low"} for size in ("small", "medium")
    ]
    for role in ModelRole:
        monkeypatch.setenv(f"DESK_MODELS__ROLES__{role.name}__MODELS", json.dumps(only_azure))
    checked, _, _ = await with_clouds(load, AZURE_UP, DOWN, check_models)

    assert dict(checked.problems) == {LUNA: None, TERRA: None}


async def test_check_models_on_bedrock_asks_each_vendors_model_in_its_own_format(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude answers at one path and OpenAI's models at another."""
    both = [
        {"provider": "bedrock", "model": name, "effort": "low"}
        for name in ("anthropic.claude-haiku-5-5", "us.openai.gpt-6-luna")
    ]
    for role in ModelRole:
        monkeypatch.setenv(f"DESK_MODELS__ROLES__{role.name}__MODELS", json.dumps(both))

    def answer(request: BaseHTTPRequestHandler) -> None:
        says = bedrock_says if request.path == "/v1/messages" else azure_says
        as_json(200, says(READY))(request)

    checked, _, _ = await with_clouds(load, DOWN, answer, check_models)

    assert list(checked.problems.values()) == [None, None]


async def test_opening_models_conversation_does_not_wait_for_a_slow_first_model_to_fail(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_MODELS__ROLES__CONVERSATION__NEXT_MODEL_AFTER_SECONDS", "0.1")
    azure = in_turn(AZURE_UP, AZURE_UP, AZURE_UP, stall)
    backup = in_turn(*[BEDROCK_UP] * 3, as_json(200, azure_says(json.dumps(ANSWER))))
    report = new_report()

    async def work(settings: Settings) -> None:
        async with open_models(settings, report, Heard()) as llm:
            await llm.complete(CTX, ModelRole.CONVERSATION, "symptom", QUESTION, SymptomReply)

    await with_clouds(load, azure, backup, work)

    assert dict(report.use.answered) == {TERRA_TOO: 1}


async def test_opening_models_critics_first_model_stops_in_time_for_its_backup(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first model never answers, and the backup needs longer than another role's reserve."""
    monkeypatch.setenv("DESK_MODELS__ROLES__CRITIC__DEADLINE_SECONDS", "1.8")
    monkeypatch.setenv("DESK_MODELS__ROLES__CRITIC__FALLBACK_RESERVE_SECONDS", "1.2")
    azure = in_turn(AZURE_UP, AZURE_UP, AZURE_UP, stall)
    backup = as_json(200, azure_says(json.dumps(ANSWER)))
    report = new_report()

    def slow_backup(request: BaseHTTPRequestHandler) -> None:
        time.sleep(0.6)
        backup(request)

    async def work(settings: Settings) -> None:
        async with open_models(settings, report, Heard()) as llm:
            await llm.complete(CTX, ModelRole.CRITIC, "symptom", QUESTION, SymptomReply)

    await with_clouds(load, azure, in_turn(*[BEDROCK_UP] * 3, slow_backup), work)

    assert dict(report.use.answered) == {SOL_TOO: 1}


FIRST, BACKUP = 0, 1  # their places in the role's list


def backup_answers() -> Behaviour:
    """The check first, and then every question."""
    return in_turn(BEDROCK_UP, as_json(200, azure_says(json.dumps(ANSWER))))


async def ask_one(
    settings: Settings, report: ModelReport, folder: Path, times: int = 1, place: int = BACKUP
) -> SymptomReply:
    """Asks one model of the conversation role on its own."""
    async with open_one_model(
        settings, ModelRole.CONVERSATION, place, report, Heard(), folder
    ) as llm:
        for _ in range(times):
            said = await llm.complete(
                CTX, ModelRole.CONVERSATION, "symptom", QUESTION, SymptomReply
            )
    return said


async def test_opening_one_model_asks_only_that_one(load: Load, tmp_path: Path) -> None:
    report = new_report()
    _, azure, _ = await with_clouds(
        load,
        AZURE_UP,
        backup_answers(),
        lambda settings: ask_one(settings, report, tmp_path),
    )

    assert (dict(report.use.answered), azure.paths) == ({TERRA_TOO: 1}, [])


async def test_opening_one_model_does_not_ask_for_what_is_recorded(
    load: Load, tmp_path: Path
) -> None:
    _, _, bedrock = await with_clouds(
        load,
        AZURE_UP,
        backup_answers(),
        lambda settings: ask_one(settings, new_report(), tmp_path, times=2),
    )

    assert len(bedrock.paths) == 2  # the check, and one question


async def test_opening_one_model_offline_replays_its_folder(load: Load, tmp_path: Path) -> None:
    await with_clouds(
        load,
        AZURE_UP,
        backup_answers(),
        lambda settings: ask_one(settings, new_report(), tmp_path),
    )

    said = await ask_one(load(URL, URL, mode="offline"), new_report(), tmp_path)

    assert said.model_dump(mode="json") == ANSWER


async def test_opening_one_model_keeps_an_answer_too_slow_for_a_call(
    load: Load, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_MODELS__ROLES__CONVERSATION__DEADLINE_SECONDS", "1.2")
    monkeypatch.setenv("DESK_MODELS__ROLES__CONVERSATION__NEXT_MODEL_AFTER_SECONDS", "0.6")
    answer = as_json(200, azure_says(json.dumps(ANSWER)))

    def slow(request: BaseHTTPRequestHandler) -> None:
        time.sleep(1.3)
        answer(request)

    said, _, _ = await with_clouds(
        load,
        AZURE_UP,
        in_turn(BEDROCK_UP, slow),
        lambda settings: ask_one(settings, new_report(), tmp_path),
    )

    assert said == SymptomReply.model_validate(ANSWER)


async def test_opening_one_model_that_does_not_answer_stops_before_the_first_question(
    load: Load, tmp_path: Path
) -> None:
    with pytest.raises(ModelsNotReady, match=TERRA_TOO):
        await with_clouds(
            load,
            AZURE_UP,
            BAD_KEY,
            lambda settings: ask_one(settings, new_report(), tmp_path),
        )


async def test_opening_one_model_is_not_sent_a_suspected_secret(load: Load, tmp_path: Path) -> None:
    report = new_report()
    secret = QUESTION.model_copy(update={"text": RedactedText("the password is falcon")})

    async def work(settings: Settings) -> None:
        async with open_one_model(
            settings, ModelRole.CONVERSATION, BACKUP, report, Heard(), tmp_path
        ) as llm:
            with pytest.raises(ModelInputBlocked):
                await llm.complete(CTX, ModelRole.CONVERSATION, "symptom", secret, SymptomReply)

    _, _, bedrock = await with_clouds(load, AZURE_UP, BEDROCK_UP, work)

    assert (len(bedrock.paths), report.use.unanswered) == (1, 1)  # only the check was sent


async def backup_recorded(load: Load, folder: Path) -> None:
    await with_clouds(
        load,
        AZURE_UP,
        backup_answers(),
        lambda settings: ask_one(settings, new_report(), folder),
    )


async def test_opening_one_model_offline_does_not_replay_another_model(
    load: Load, tmp_path: Path
) -> None:
    await backup_recorded(load, tmp_path)

    with pytest.raises(ModelUnavailable):
        await ask_one(load(URL, URL, mode="offline"), new_report(), tmp_path, place=FIRST)


async def test_opening_one_model_live_asks_although_another_model_is_recorded(
    load: Load, tmp_path: Path
) -> None:
    await backup_recorded(load, tmp_path)
    report = new_report()
    azure = in_turn(AZURE_UP, as_json(200, azure_says(json.dumps(ANSWER))))
    await with_clouds(
        load,
        azure,
        BEDROCK_UP,
        lambda settings: ask_one(settings, report, tmp_path, place=FIRST),
    )

    assert dict(report.use.answered) == {TERRA: 1}
