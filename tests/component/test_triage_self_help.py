"""Triage for a problem only the caller has, on a small world (VOI-23).

Ana has one Harbor laptop, DEV-1. KB-1 is the current Harbor article for SVC-1 and describes
save errors.
"""

from typing import Any

import pytest
from support.book import real_book
from support.loader import load_world
from support.triage import CONFIG
from support.unread import KeptUnread
from support.world import ANA, BEN, small_dataset

from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.agents.triage import COMPARE_PROMPT, Triage, TriagePorts
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    CaseType,
    Decision,
    DetailWanted,
    EmployeeId,
    HandOff,
    HandoffReason,
    ModelRole,
    NeedMore,
    NoteAction,
    Outcome,
    Proceed,
    Slot,
    StepWanted,
    TicketAction,
    Unresolved,
)
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.triage.symptom import SymptomReply
from deskagent.ports import LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT


class SaveFailure:
    """A model that reads every description as a save error."""

    async def complete(self, context, role: ModelRole, prompt, data, reply: type[ReplyT]) -> ReplyT:
        return reply.model_validate(SymptomReply(code="save_failure"))


class CannotPlace:
    """A model that fits the caller's words to no code, reads the article as a save error, and
    cannot tell whether the two are the same."""

    async def complete(self, context, role: ModelRole, prompt, data, reply: type[ReplyT]) -> ReplyT:
        if prompt == COMPARE_PROMPT:
            return reply.model_validate({"answer": "unsure"})
        code = "other" if data.text == "it will not save" else "save_failure"
        return reply.model_validate(SymptomReply(code=code))


class Listening:
    """A model that reads everything as a save error, and keeps what it was asked to sort."""

    def __init__(self) -> None:
        self.sorted: list[str] = []

    async def complete(self, context, role: ModelRole, prompt, data, reply: type[ReplyT]) -> ReplyT:
        self.sorted.append(data.text)
        return reply.model_validate(SymptomReply(code="save_failure"))


class Down:
    async def complete(self, context, role: ModelRole, prompt, data, reply: type[ReplyT]) -> ReplyT:
        raise ModelUnavailable


def article(ref: str = "KB-1", **change: object) -> dict[str, Any]:
    return {
        "kb_id": ref,
        "title": "Project Workspaces: save errors",
        "service_id": "SVC-1",
        "status": "current",
        "text": "Applies to: laptops on the Harbor image.\nSymptom: changes are refused.\n"
        "Steps:\n1. Reset the cache.\n",
    } | change


def facts(
    *,
    deadline: DetailStatus | None = None,
    device: str | None = None,
    device_status: DetailStatus = DetailStatus.CONFIRMED,
    principal: str | None = None,
    principal_status: DetailStatus = DetailStatus.CONFIRMED,
) -> CallFacts:
    def detail(value: object, status: DetailStatus = DetailStatus.CONFIRMED) -> dict[str, object]:
        return {"value": value, "status": status, "turn": 1}

    need: dict[str, object] = {
        "number": 1,
        "statement": "it will not save",
        "service": detail("SVC-1"),
        "symptom": detail("it will not save"),
        "scope": detail(1),
    }
    if deadline is not None:
        need["deadline"] = detail("16:00", deadline)
    if device is not None:
        need["device"] = detail(device, device_status)
    if principal is not None:
        need["principal"] = detail(principal, principal_status)
    return CallFacts.model_validate(
        {
            "call_id": "CALL-APP",
            "revision": 2,
            "channel": "app",
            "started_at": "2026-09-03T13:04",
            "needs": [need],
        }
    )


def world(*articles: dict[str, Any], laptops: int = 1, ticket: str | None = None) -> dict[str, Any]:
    data = small_dataset()
    data["articles"] = {found["kb_id"]: found for found in articles or (article(),)}
    if laptops == 2:
        data["devices"]["DEV-2"] = {
            "device_id": "DEV-2",
            "owner_id": ANA,
            "model": "Calder X2",
            "image": "Classic",
        }
        data["employees"][ANA]["device_ids"].append("DEV-2")
    if laptops == 0:
        data["devices"], data["employees"][ANA]["device_ids"] = {}, []
    if ticket is not None:
        data["tickets"]["IT-1001"] |= {
            "type": "incident",
            "subject_id": ticket,
            "state": "open",
            "access_level": None,
            "approver_id": None,
        }
    return data


def triage_on(data: dict[str, Any], llm: LLMPort | None = None) -> Triage:
    desk = FakeDesk(load_world(data))
    desk.set_caller(CallId("CALL-APP"), EmployeeId(ANA))
    desk.start_call(CallId("CALL-APP"))
    ports = fake_ports(desk)
    return Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ports.knowledge,
            llm or SaveFailure(),
            KeptUnread(),
        ),
        CONFIG,
    )


async def decide(
    data: dict[str, Any],
    given: CallFacts | None = None,
    *,
    llm: LLMPort | None = None,
    said: str | None = None,
    declined: bool = False,
    triage: Triage | None = None,
) -> Decision:
    triage = triage or triage_on(data, llm)
    given = given or facts()
    return await triage.decide(
        CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE),
        given,
        1,
        real_book(given.started_at),
        EmployeeId(ANA),
        declined=declined,
        unresolved=None if said is None else Unresolved(slot=Slot.DEVICE, said=said),
    )


def reason(decision: Decision) -> HandoffReason:
    assert isinstance(decision, HandOff), decision
    return decision.reason


async def test_self_help_words_that_fit_no_code_and_cannot_be_compared_ask_what_goes_wrong() -> (
    None
):
    decision = await decide(world(), llm=CannotPlace())

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(slot=Slot.SYMPTOM)


async def test_self_help_the_same_words_after_asking_what_goes_wrong_hand_off() -> None:
    triage = triage_on(world(), CannotPlace())
    await decide(world(), triage=triage)

    decision = await decide(world(), triage=triage)

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


def described(statement: str, symptom: str) -> CallFacts:
    """A need whose symptom is these words, said in this sentence."""
    given = facts()
    need = given.needs[0].model_dump(mode="json") | {"statement": statement}
    need["symptom"] = need["symptom"] | {"value": symptom}
    return CallFacts.model_validate(given.model_dump(mode="json") | {"needs": [need]})


async def test_self_help_symptom_is_sorted_in_the_sentence_it_was_said_in() -> None:
    """Words copied out of a sentence can lose what they are about."""
    llm = Listening()

    await decide(
        world(), described("everything i send just stays there", "just stays there"), llm=llm
    )

    assert llm.sorted[0] == "everything i send just stays there"


async def test_self_help_symptom_that_is_not_part_of_the_statement_is_sorted_alone() -> None:
    """As when the caller was asked what goes wrong: the answer is not in what they first said."""
    llm = Listening()

    await decide(world(), described("something is broken", "it will not save"), llm=llm)

    assert llm.sorted[0] == "it will not save"


TITLED = (
    "# Project Workspaces refuse changes\n"
    "Applies to: laptops already moved to the Harbor build.\n"
    "On the Harbor build, the setting is under Accounts.\n"
    "1. Reset the cache.\n2. Sign in again.\n"
)


async def test_self_help_article_with_its_symptom_as_the_title_asks_for_its_first_step() -> None:
    """No "Symptom:" line and no "Steps:" heading: the title says what it is for."""
    decision = await decide(world(article(title="Project Workspaces refuse changes", text=TITLED)))

    assert isinstance(decision, NeedMore) and decision.wanted == StepWanted(
        article_id="KB-1", step=1
    )


async def test_self_help_article_with_no_steps_is_not_one_to_try() -> None:
    """An article that explains a policy has no condition line, and must not stop the search."""
    explainer = article("KB-9", title="Asking for a workspace", text="# Asking\nGo to its owner.\n")

    decision = await decide(world(article(), explainer))

    assert isinstance(decision, NeedMore) and decision.wanted == StepWanted(
        article_id="KB-1", step=1
    )


async def test_self_help_one_fitting_article_asks_for_its_first_step() -> None:
    decision = await decide(world())

    assert isinstance(decision, NeedMore)
    assert decision.wanted == StepWanted(article_id="KB-1", step=1)


@pytest.mark.parametrize("subject", ["SVC-1"])
async def test_self_help_open_ticket_for_the_service_gets_a_note(subject: str) -> None:
    decision = await decide(world(ticket=subject))

    assert isinstance(decision, Proceed)
    assert decision.write == NoteAction(ticket_ref="IT-1001")


async def test_self_help_declined_note_gives_the_status_only() -> None:
    decision = await decide(world(ticket="SVC-1"), declined=True)

    assert isinstance(decision, Proceed)
    assert (decision.outcome, decision.write) == (Outcome.STATUS_ONLY, None)


@pytest.mark.parametrize(
    "unfit",
    [
        article(status="archived"),
        article(text="Applies to: laptops on the Classic image.\nSymptom: x.\nSteps:\n1. No.\n"),
    ],
)
async def test_self_help_no_current_article_for_the_laptop_opens_a_ticket(
    unfit: dict[str, Any],
) -> None:
    decision = await decide(world(unfit))

    assert isinstance(decision, Proceed) and isinstance(decision.write, TicketAction)
    assert (decision.outcome, decision.write.article_id) == (Outcome.ROUTE_SPECIALIST, None)


async def test_self_help_two_articles_for_the_symptom_hand_off() -> None:
    """An article with no symptom line is no longer one of these: its title says what it is
    for (VOI-23, the service's own formats)."""
    decision = await decide(world(article("KB-1"), article("KB-2")))

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


async def test_self_help_with_no_model_hands_off() -> None:
    decision = await decide(world(), llm=Down())

    assert reason(decision) is HandoffReason.DEPENDENCY_DOWN


async def test_self_help_two_laptops_asks_which_one() -> None:
    decision = await decide(world(laptops=2))

    assert isinstance(decision, NeedMore)
    assert decision.wanted == DetailWanted(slot=Slot.DEVICE)


@pytest.mark.parametrize(
    ("given", "said"), [(facts(), "the northbay one"), (facts(device="DEV-9"), None)]
)
async def test_self_help_laptop_that_is_not_one_of_theirs_hands_off(
    given: CallFacts, said: str | None
) -> None:
    decision = await decide(world(laptops=2), given, said=said)

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


@pytest.mark.parametrize(
    ("given", "said"), [(facts(), "the vale 14"), (facts(device="DEV-1"), None)]
)
async def test_self_help_identified_laptop_gets_its_article(
    given: CallFacts, said: str | None
) -> None:
    decision = await decide(world(laptops=2), given, said=said)

    assert isinstance(decision, NeedMore)
    assert decision.wanted == StepWanted(article_id="KB-1", step=1)


async def test_self_help_with_no_laptop_on_record_hands_off() -> None:
    decision = await decide(world(laptops=0))

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


async def test_self_help_unconfirmed_deadline_is_read_back_first() -> None:
    decision = await decide(world(), facts(deadline=DetailStatus.HEARD))

    assert isinstance(decision, NeedMore)
    assert decision.wanted == DetailWanted(slot=Slot.DEADLINE)


async def test_self_help_for_a_colleague_is_refused() -> None:
    decision = await decide(world(), facts(principal="E10003"))

    assert reason(decision) is HandoffReason.NOT_AUTHORIZED


async def test_self_help_with_the_callers_own_number_as_principal_goes_on() -> None:
    decision = await decide(world(), facts(principal="E10001"))

    assert isinstance(decision, NeedMore)


async def test_self_help_principal_only_heard_is_read_back_first() -> None:
    decision = await decide(world(), facts(principal="E10003", principal_status=DetailStatus.HEARD))

    assert isinstance(decision, NeedMore)
    assert decision.wanted == DetailWanted(slot=Slot.PRINCIPAL)


async def test_self_help_two_laptops_and_one_only_heard_asks_which_one() -> None:
    given = facts(device="DEV-1", device_status=DetailStatus.HEARD)

    decision = await decide(world(laptops=2), given)

    assert isinstance(decision, NeedMore)
    assert decision.wanted == DetailWanted(slot=Slot.DEVICE)


async def test_self_help_words_identify_the_laptop_over_one_only_heard() -> None:
    given = facts(device="DEV-2", device_status=DetailStatus.HEARD)

    decision = await decide(world(laptops=2), given, said="the vale 14")

    assert isinstance(decision, NeedMore)
    assert decision.wanted == StepWanted(article_id="KB-1", step=1)


class Counted(SaveFailure):
    """Remembers each question, and stops answering once it is told to."""

    def __init__(self) -> None:
        self.asked: list[object] = []
        self.down = False

    async def complete(self, context, role: ModelRole, prompt, data, reply: type[ReplyT]) -> ReplyT:
        if self.down:
            raise ModelUnavailable
        self.asked.append(data)
        return await super().complete(context, role, prompt, data, reply)


async def decide_twice(llm: Counted, *, then_down: bool = False) -> Decision:
    """The same call deciding again, as after a step the caller tried."""
    data = world()
    desk = FakeDesk(load_world(data))
    desk.set_caller(CallId("CALL-APP"), EmployeeId(ANA))
    desk.start_call(CallId("CALL-APP"))
    ports = fake_ports(desk)
    triage = Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ports.knowledge,
            llm,
            KeptUnread(),
        ),
        CONFIG,
    )
    given = facts()
    context = CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE)
    book = real_book(given.started_at)
    await triage.decide(context, given, 1, book, EmployeeId(ANA))
    llm.down = then_down
    return await triage.decide(context, given, 1, book, EmployeeId(ANA))


async def test_self_help_asks_the_model_about_the_same_words_once_a_call() -> None:
    llm = Counted()

    await decide_twice(llm)

    assert len(llm.asked) == len(set(map(str, llm.asked)))


async def test_self_help_keeps_its_article_when_the_model_goes_down_mid_call() -> None:
    decision = await decide_twice(Counted(), then_down=True)

    assert isinstance(decision, NeedMore)


async def test_self_help_an_article_with_a_condition_it_cannot_read_hands_off() -> None:
    unread = article(text="Applies to: laptops bought after 2025.\nSymptom: x.\nSteps:\n1. No.\n")

    decision = await decide(world(article(), unread | {"kb_id": "KB-2"}))

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


def about_a_workspace() -> CallFacts:
    given = facts()
    need = given.needs[0].model_dump(mode="json") | {
        "resource": {"value": "RES-1", "status": "confirmed", "turn": 1}
    }
    return CallFacts.model_validate(given.model_dump(mode="json") | {"needs": [need]})


async def test_self_help_a_named_workspace_with_a_service_ticket_hands_off() -> None:
    """The Critic would refuse a note on the service's ticket, and a second ticket beside it."""
    decision = await decide(world(ticket="SVC-1"), about_a_workspace())

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


async def test_self_help_a_named_workspace_with_its_own_ticket_gets_a_note() -> None:
    decision = await decide(world(ticket="RES-1"), about_a_workspace())

    assert isinstance(decision, Proceed)
    assert decision.write == NoteAction(ticket_ref="IT-1001")


@pytest.mark.parametrize(("subject", "given"), [("RES-1", about_a_workspace()), ("SVC-1", None)])
async def test_self_help_an_open_request_beside_the_ticket_hands_off(
    subject: str, given: CallFacts | None
) -> None:
    """The Critic refuses a note when another open ticket could be the one meant."""
    data = world(ticket=subject)
    request = {"ticket_ref": "IT-1002", "type": "request"}
    data["tickets"]["IT-1002"] = data["tickets"]["IT-1001"] | request

    decision = await decide(data, given)

    assert reason(decision) is HandoffReason.CANNOT_DECIDE


def saying(statement: str, *, resource: str | None = None) -> CallFacts:
    given = facts()
    need = given.needs[0].model_dump(mode="json") | {"statement": statement}
    need["symptom"] = need["symptom"] | {"value": statement}
    if resource is not None:
        need["resource"] = {"value": resource, "status": "confirmed", "turn": 1}
    return CallFacts.model_validate(given.model_dump(mode="json") | {"needs": [need]})


def held_until_removed(reason: str | None) -> dict[str, Any]:
    """Ana's grant on RES-1: never held, or else removed for this reason."""
    data = world()
    if reason is None:
        data["entitlements"] = []
    else:
        data["entitlements"][0] |= {"removed": "2026-08-01", "removed_reason": reason}
    return data


NOT_OWED = pytest.mark.parametrize(
    "removal", [None, "removed by the workspace owner"], ids=["never-held", "owner-removed"]
)
NO_ACCESS = "I cannot get into the workspace, no access"
# Nothing here is one of the configured access words.
OTHER_WORDS = "the workspace is down for me"


def wanting(given: CallFacts, level: str | None, status: str = "confirmed") -> CallFacts:
    """The same need, with this access level agreed or only heard, or with none."""
    need = given.needs[0].model_dump(mode="json")
    need["access_level"] = None if level is None else {"value": level, "status": status, "turn": 1}
    return CallFacts.model_validate(given.model_dump(mode="json") | {"needs": [need]})


def with_no_open_request(data: dict[str, Any]) -> dict[str, Any]:
    data["tickets"] = {}
    return data


@NOT_OWED
@pytest.mark.parametrize("statement", [NO_ACCESS, OTHER_WORDS], ids=["access-words", "other-words"])
async def test_self_help_access_the_caller_is_not_owed_asks_for_the_level(
    removal: str | None, statement: str
) -> None:
    """DESK-ACCESS-2026 sections 3 and 4: that takes a new request, whatever they call it."""
    given = saying(statement, resource="RES-1")

    decision = await decide(with_no_open_request(held_until_removed(removal)), given)

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(
        slot=Slot.ACCESS_LEVEL
    )


@NOT_OWED
@pytest.mark.parametrize("statement", [NO_ACCESS, OTHER_WORDS], ids=["access-words", "other-words"])
async def test_self_help_access_the_caller_is_not_owed_with_a_level_is_a_new_request(
    removal: str | None, statement: str
) -> None:
    given = wanting(saying(statement, resource="RES-1"), "contributor")

    decision = await decide(with_no_open_request(held_until_removed(removal)), given)

    assert isinstance(decision, Proceed) and (
        decision.outcome,
        decision.case_type,
        decision.write,
    ) == (Outcome.NEW_REQUEST, CaseType.SERVICE_REQUEST, request_for("contributor"))


def request_for(level: str) -> TicketAction:
    """Cleo owns RES-1 and is away on the day of the call, so her delegate Ben approves."""
    return TicketAction.model_validate(
        {
            "type": "request",
            "requester_id": ANA,
            "subject_id": "RES-1",
            "assignee_group": "GRP-ACCESS",
            "state": "open",
            "approver_id": BEN,
            "access_level": level,
        }
    )


@NOT_OWED
async def test_self_help_access_not_owed_with_a_level_only_heard_reads_it_back_first(
    removal: str | None,
) -> None:
    given = wanting(saying(OTHER_WORDS, resource="RES-1"), "contributor", "heard")

    decision = await decide(with_no_open_request(held_until_removed(removal)), given)

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(
        slot=Slot.ACCESS_LEVEL
    )


@NOT_OWED
async def test_self_help_access_not_owed_with_an_open_request_gets_a_note_on_it(
    removal: str | None,
) -> None:
    """DESK-ACCESS-2026 section 2: no second request."""
    given = wanting(saying(NO_ACCESS, resource="RES-1"), "contributor")

    decision = await decide(held_until_removed(removal), given)

    assert isinstance(decision, Proceed) and decision.write == NoteAction(ticket_ref="IT-1001")


async def test_self_help_another_level_than_the_one_held_is_a_new_request() -> None:
    """Ana holds read-only and nothing was taken away, so contributor is new access."""
    given = wanting(saying("I only have read-only", resource="RES-1"), "contributor")

    decision = await decide(with_no_open_request(world()), given)

    assert isinstance(decision, Proceed) and (decision.outcome, decision.write) == (
        Outcome.NEW_REQUEST,
        request_for("contributor"),
    )


async def test_self_help_a_fault_in_a_workspace_held_at_the_level_named_is_still_a_fault() -> None:
    given = wanting(saying("it will not save", resource="RES-1"), "read-only")

    decision = await decide(with_no_open_request(world()), given)

    assert isinstance(decision, NeedMore) and decision.wanted == StepWanted(
        article_id="KB-1", step=1
    )


async def test_self_help_a_fault_in_a_workspace_the_caller_holds_is_still_a_fault() -> None:
    given = saying(OTHER_WORDS, resource="RES-1")

    decision = await decide(with_no_open_request(world()), given)

    assert isinstance(decision, NeedMore) and decision.wanted == StepWanted(
        article_id="KB-1", step=1
    )


@pytest.mark.parametrize(
    "statement",
    [
        "I lost my access to a workspace",
        "I cannot get into the workspace",
        "my permissions have gone",
    ],
)
async def test_self_help_lost_access_to_an_unnamed_workspace_asks_which(statement: str) -> None:
    decision = await decide(world(), saying(statement))

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(slot=Slot.RESOURCE)


@pytest.mark.parametrize(
    "statement",
    ["the access gateway keeps dropping", "the workspace will not save"],
)
async def test_self_help_words_that_name_no_lost_workspace_ask_for_none(statement: str) -> None:
    decision = await decide(world(), saying(statement))

    assert not (
        isinstance(decision, NeedMore) and decision.wanted == DetailWanted(slot=Slot.RESOURCE)
    )


def counted(given: CallFacts, people: int | None) -> CallFacts:
    """The same words, with this many people affected at Ana's building, or no count yet."""
    need = given.needs[0].model_dump(mode="json")
    need["scope"] = None if people is None else need["scope"] | {"value": people}
    place = {"building_id": "BLD-1", "site_id": "SITE-1"}
    where = {"value": place, "status": "confirmed", "turn": 1}
    return CallFacts.model_validate(
        given.model_dump(mode="json") | {"needs": [need], "location": where}
    )


NOBODY = "nobody can get into the workspace"


async def test_shared_access_fault_with_no_workspace_named_links_the_open_incident() -> None:
    """DESK-TRIAGE-2026 section 3: a shared problem needs no workspace."""
    decision = await decide(world(), counted(saying(NOBODY), 12))

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.LINK_INCIDENT


@pytest.mark.parametrize(
    "removal", [None, "removed by the workspace owner"], ids=["never-held", "owner-removed"]
)
async def test_shared_access_fault_links_the_incident_whatever_the_callers_own_access(
    removal: str | None,
) -> None:
    given = counted(saying(NOBODY, resource="RES-1"), 12)

    decision = await decide(held_until_removed(removal), given)

    assert isinstance(decision, Proceed) and decision.outcome is Outcome.LINK_INCIDENT


async def test_access_fault_with_no_workspace_and_no_count_asks_how_many_first() -> None:
    given = counted(saying(NOBODY), None)

    decision = await decide(held_until_removed(None), given)

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(slot=Slot.SCOPE)


@NOT_OWED
async def test_access_not_owed_said_in_words_about_access_is_not_asked_how_many(
    removal: str | None,
) -> None:
    """A request is for the caller alone whatever the count, and a caller who only wants
    access may have no answer to "how many people are affected"."""
    given = counted(saying(NO_ACCESS, resource="RES-1"), None)

    decision = await decide(with_no_open_request(held_until_removed(removal)), given)

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(
        slot=Slot.ACCESS_LEVEL
    )


@NOT_OWED
async def test_access_not_owed_said_in_other_words_is_asked_how_many_first(
    removal: str | None,
) -> None:
    """It may be a fault that others share."""
    given = counted(saying(OTHER_WORDS, resource="RES-1"), None)

    decision = await decide(with_no_open_request(held_until_removed(removal)), given)

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(slot=Slot.SCOPE)
