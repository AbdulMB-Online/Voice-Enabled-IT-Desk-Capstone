"""Triage says which records it could not read, by their ID and never their words (VOI-37)."""

from typing import Any

import pytest
from component.test_triage_agent import STARTED
from component.test_triage_agent import facts as access_facts
from component.test_triage_self_help import SaveFailure, article, facts, world
from support.book import real_book
from support.loader import load_world
from support.triage import CONFIG
from support.unread import KeptUnread
from support.world import ANA, small_dataset

from deskagent.adapters.fake import FakeDesk, ScriptedLLM, fake_ports
from deskagent.agents.removal_reader import REMOVAL_PROMPT
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    Decision,
    EmployeeId,
    HandOff,
    HandoffReason,
    ModelRole,
    StepWanted,
    UnreadPart,
    UnreadTrace,
)
from deskagent.domain.removal import RemovalReply, WhoDecided
from deskagent.ports import LLMPort, ModelUnavailable

HARBOR = "Applies to: laptops on the Harbor image.\n"
WANTS_ACCESS = access_facts("i need into larch field", resource="RES-1", access_level="contributor")


async def decide(
    data: dict[str, Any], given: CallFacts, llm: LLMPort
) -> tuple[Decision, list[UnreadTrace]]:
    """What Ana is told, and the records Triage says it could not read."""
    desk = FakeDesk(load_world(data))
    desk.set_caller(CallId("CALL-APP"), EmployeeId(ANA))
    desk.start_call(CallId("CALL-APP"))
    ports, unread = fake_ports(desk), KeptUnread()
    triage = Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ports.knowledge,
            llm,
            unread,
        ),
        CONFIG,
    )
    context = CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE)
    decision = await triage.decide(context, given, 1, real_book(STARTED), EmployeeId(ANA))
    return decision, unread.told


def kb(part: UnreadPart, ref: str = "KB-1") -> UnreadTrace:
    return UnreadTrace(record="kb", part=part, record_id=ref)


@pytest.mark.parametrize(
    ("text", "told"),
    [
        (f"{HARBOR}1. Reset the cache.\n", []),
        ("# Asking for a workspace\nGo to its owner.\n", [kb(UnreadPart.NO_STEPS_FOUND)]),
        ("Applies to: Harbor laptops.\n1. Reset the cache.\n", [kb(UnreadPart.CONDITIONS)]),
        (f"{HARBOR}1) Reset the cache.\n", [kb(UnreadPart.STEPS)]),
        (f"{HARBOR}1. Close it.\n\n2. Open it.\n", [kb(UnreadPart.STEPS)]),
        ("1) Reset the cache.\n", [kb(UnreadPart.CONDITIONS), kb(UnreadPart.STEPS)]),
    ],
    ids=["read", "explains", "conditions", "steps", "a-broken-list", "both"],
)
async def test_decide_names_each_part_of_an_article_it_could_not_read(
    text: str, told: list[UnreadTrace]
) -> None:
    _, unread = await decide(world(article(text=text)), facts(), SaveFailure())

    assert unread == told


@pytest.mark.parametrize(
    "text",
    [f"{HARBOR}1) Reset the cache.\n", f"{HARBOR}- Reset the cache.\n", "Step 1: Reset it.\n"],
    ids=["a-bracket", "a-bullet", "no-condition"],
)
async def test_decide_an_article_whose_steps_cannot_be_read_hands_off(text: str) -> None:
    """It is there, so the caller is not offered a ticket as if it were not."""
    decision, _ = await decide(world(article(text=text)), facts(), SaveFailure())

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


async def test_decide_an_unreadable_list_for_another_laptop_stops_nothing() -> None:
    other = article("KB-2", text="Applies to: laptops on the Classic image.\n1) No.\n")

    decision, _ = await decide(world(article(), other), facts(), SaveFailure())

    assert getattr(decision, "wanted", None) == StepWanted(article_id="KB-1", step=1)


def removed(reason: str) -> dict[str, Any]:
    """Ana's one grant on RES-1 was removed for `reason`, and she has no ticket."""
    data: dict[str, Any] = {**small_dataset(), "tickets": {}}
    data["entitlements"][0] |= {"removed": "2026-09-01", "removed_reason": reason}
    return data


REMOVAL = UnreadTrace(record="entitlements", part=UnreadPart.REMOVED_REASON, record_id="RES-1")


@pytest.mark.parametrize(
    ("answer", "told"), [(WhoDecided.UNCLEAR, [REMOVAL]), (WhoDecided.OWNER, [])]
)
async def test_decide_names_a_removal_the_model_could_not_settle(
    answer: WhoDecided, told: list[UnreadTrace]
) -> None:
    llm = ScriptedLLM()
    llm.expect(ModelRole.TRIAGE, REMOVAL_PROMPT, RemovalReply(answer=answer, words="tidied away"))

    _, unread = await decide(removed("Dropped as groups were tidied away"), WANTS_ACCESS, llm)

    assert unread == told


async def test_decide_names_a_removal_no_model_was_there_to_read() -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.TRIAGE, REMOVAL_PROMPT, RemovalReply, ModelUnavailable())

    _, unread = await decide(removed("Dropped as groups were tidied away"), WANTS_ACCESS, llm)

    assert unread == [REMOVAL]


@pytest.mark.parametrize(
    ("title", "told"),
    [
        ("Migration wave 2 and later: access lost", ["INC-1"]),
        ("Migration wave 2: access lost", []),
    ],
    ids=["unread", "read"],
)
async def test_decide_names_an_incident_whose_waves_it_could_not_read(
    title: str, told: list[str]
) -> None:
    data = removed("Removed by a nightly cleanup job")
    service = data["services"][data["resources"]["RES-1"]["service_id"]]
    held = next(iter(data["incidents"].values()))
    data["incidents"] = {
        "INC-1": held
        | {
            "incident_ref": "INC-1",
            "title": title,
            "summary": "Some people are missing.",
            "component_id": service["depends_on"][0],
            "opened_at": "2026-07-01T08:00",
            "resolved_at": None,
        }
    }

    _, unread = await decide(data, WANTS_ACCESS, ScriptedLLM())

    assert unread == [
        UnreadTrace(record="incidents", part=UnreadPart.WAVES, record_id=ref) for ref in told
    ]
