"""A model's summary is used only when every sentence rests on the log. Otherwise the template."""

from collections.abc import Callable
from pathlib import Path

import pytest

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.citation_config import CitationConfigError, load_citation_wording
from deskagent.agents.summary import (
    SUMMARY_PROMPT,
    SummaryConfigError,
    SummaryReply,
    SummarySentence,
    SummaryWriter,
    load_summary_config,
)
from deskagent.contracts import CallId, ModelRole
from deskagent.domain.call.summary import LogLine
from deskagent.ports import ModelUnavailable

LINES = (
    LogLine(number=1, text="Confirmed the service: SVC-1."),
    LogLine(number=2, text="Recorded a note: IT-1001."),
)
GOOD = (
    "The caller confirmed that the matter concerns service SVC-1, after it was read back to them.",
    "A note was then recorded on ticket IT-1001 at their request, and the desk changed no access.",
)


def reply(*sentences: tuple[str, tuple[int, ...]]) -> SummaryReply:
    return SummaryReply(sentences=tuple(SummarySentence(text=t, steps=s) for t, s in sentences))


async def draft(answer: SummaryReply) -> str | None:
    llm = ScriptedLLM()
    llm.expect(ModelRole.SUMMARY, SUMMARY_PROMPT, answer)
    return await SummaryWriter(llm, load_summary_config()).draft(CallId("CALL-1"), LINES)


async def test_summary_that_rests_on_the_log_is_used() -> None:
    assert await draft(reply((GOOD[0], (1,)), (GOOD[1], (2,)))) == " ".join(GOOD)


@pytest.mark.parametrize(
    "second",
    [
        (GOOD[1], (9,)),
        (GOOD[1], ()),
        ("A note was recorded on ticket IT-2002 at the request of the caller today.", (2,)),
        ("A note was recorded on the ticket, and 4 other people were said to be hit too.", (2,)),
        ("A note was recorded on ticket IT-1001 and the access was granted to the caller.", (2,)),
        ("A note was recorded on ticket IT-1001 and their password was reset for them.", (2,)),
        ("A note was recorded on ticket IT-1001. My password is Blueharbor9 they said.", (2,)),
    ],
    ids=["no_such_step", "no_step", "other_id", "number", "granted", "reset", "secret"],
)
async def test_summary_with_one_bad_sentence_is_not_used(
    second: tuple[str, tuple[int, ...]],
) -> None:
    assert await draft(reply((GOOD[0], (1,)), second)) is None


@pytest.mark.parametrize(
    "answer",
    [reply(("Too short.", (1,))), reply(*[(GOOD[0], (1,))] * 20), reply()],
    ids=["short", "long", "empty"],
)
async def test_summary_of_the_wrong_length_is_not_used(answer: SummaryReply) -> None:
    assert await draft(answer) is None


async def test_summary_with_every_summary_model_down_is_not_used() -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.SUMMARY, SUMMARY_PROMPT, SummaryReply, ModelUnavailable())
    writer = SummaryWriter(llm, load_summary_config())

    assert await writer.draft(CallId("CALL-1"), LINES) is None


async def test_summary_with_no_log_asks_no_model() -> None:
    writer = SummaryWriter(ScriptedLLM(), load_summary_config())

    assert await writer.draft(CallId("CALL-1"), ()) is None


@pytest.mark.parametrize(
    ("load", "error"),
    [(load_summary_config, SummaryConfigError), (load_citation_wording, CitationConfigError)],
    ids=["summary", "citations"],
)
def test_config_file_that_cannot_be_used_is_refused(
    tmp_path: Path, load: Callable[[Path], object], error: type[Exception]
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")

    with pytest.raises(error):
        load(bad)


@pytest.mark.parametrize(
    "claim",
    [
        "The desk approved the request for the caller.",
        "Access was given to the caller during the call.",
        "The caller has been given access to the workspace.",
        "The desk gave the caller access to the workspace.",
        "Their access has now been restored by the desk.",
        "The desk has reset the sign-in for the caller.",
        "The desk will reset the password for the caller.",
        "We reset their second factor during the call.",
        "The password reset was completed during the call.",
        "The reset was completed during the call.",
        "The caller can now access the workspace.",
        "The desk added the caller to the workspace.",
        "The request was authorised during the call.",
    ],
)
async def test_summary_claiming_what_the_desk_never_does_is_not_used(claim: str) -> None:
    # The two good sentences are long enough on their own, so only the claim can sink the draft.
    assert await draft(reply((GOOD[0], (1,)), (GOOD[1], (2,)), (claim, (2,)))) is None


@pytest.mark.parametrize(
    "truth",
    [
        "The caller approved a verification push before anything private was read.",
        "The caller asked for a password reset, and the desk changed nothing at all.",
        "The caller's report was added to an incident that was already open.",
    ],
)
async def test_summary_saying_what_did_happen_is_used(truth: str) -> None:
    assert await draft(reply((GOOD[0], (1,)), (truth, (2,)))) == f"{GOOD[0]} {truth}"


def test_summary_prompt_asks_for_the_length_the_check_allows() -> None:
    config = load_summary_config()
    prompt = Path("deskagent/prompts/summary.v1.md").read_text(encoding="utf-8").replace(",", "")

    assert f"between {config.min_chars} and {config.max_chars} characters" in prompt
