"""The Critic's reads, its one model call and its verdict, on a small world (VOI-10).

SVC-1 depends on CMP-2, which depends on CMP-1. INC-100 is on CMP-2 at SITE-1 and is open at the
time of the call. Ana may read only her own records.
"""

from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

import pytest
from support.book import real_book
from support.call_agents import STARTED, detail
from support.critic import (
    ANA,
    CONFIG,
    FIXED,
    LOST,
    LOST_REPORT,
    NEW_INCIDENT,
    NOTE,
    REPORT,
    REQUEST,
    review,
    tried,
)
from support.faults import Faulty
from support.gateway import GuardedWorld
from support.world import small_dataset

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.critic import REVIEW_PROMPT, Critic
from deskagent.agents.removal_reader import REMOVAL_PROMPT
from deskagent.contracts import (
    Agent,
    CallStatus,
    CriticCode,
    CriticVerdict,
    ModelRole,
    RedactedText,
    ReviewRequest,
    RuleRef,
    Unresolved,
    WriteProposal,
)
from deskagent.domain.critic.access import PastAccess
from deskagent.domain.critic.case import WriteCase
from deskagent.domain.critic.question import (
    Answer,
    ArticleText,
    CallerNeed,
    IncidentText,
    PolicyText,
    ProposedWrite,
    Reason,
    ReviewQuestion,
    ReviewReply,
    StepDone,
)
from deskagent.domain.removal import RemovalQuestion, RemovalReply, WhoDecided
from deskagent.ports import (
    AgentPorts,
    LLMPort,
    ModelUnavailable,
    NotFound,
    PortError,
    ServiceUnreachable,
)

YES = ReviewReply(answer=Answer.APPROVE, reasons=())
BOOK = real_book(STARTED)
SAID = "it will not save"
PROBLEM = {
    "statement": SAID,
    "service": detail("SVC-1"),
    "symptom": detail(SAID),
    "scope": detail(3),
}
ALONE = {**PROBLEM, "scope": detail(1)}
ACCESS = {
    "statement": "i need a workspace",
    "resource": detail("RES-1"),
    "access_level": detail("contributor"),
}
LOST_IT = {"statement": "my workspace is gone", "resource": detail("RES-1")}
ON_A_TICKET = {"statement": "add a note", "ticket_ref": detail("IT-1001")}
GRANT = {"employee_id": ANA, "resource_id": "RES-1", "level": "contributor"}
REMOVED = {
    **GRANT,
    "granted": "2026-02-01",
    "removed": "2026-08-20",
    "removed_reason": "Removed in the platform move. No owner decision recorded.",
}
HOLDS = {**GRANT, "granted": "2026-02-01", "removed": None}
TEXT = "Made on the voice desk."
SAVE_ERRORS = IncidentText(
    title="Project Workspaces: save errors (INC-100)",
    summary="Changes are refused when users save.",
)


def cited(*rule_ids: str) -> tuple[RuleRef, ...]:
    rules = tuple(BOOK.rule(rule_id) for rule_id in rule_ids)
    return tuple(rule for rule in rules if isinstance(rule, RuleRef))


@dataclass(frozen=True)
class Case:
    """A write that is right, and the records that make it right."""

    action: dict[str, Any]
    need: dict[str, Any]
    rules: tuple[str, ...]
    world: dict[str, Any]
    results: tuple[str, ...] = ()
    facts: dict[str, Any] = field(default_factory=dict)  # beyond the need

    def request(
        self,
        *,
        action: dict[str, Any] | None = None,
        need: dict[str, Any] | None = None,
        revision: int = 1,
        **changes: Any,
    ) -> ReviewRequest:
        """`revision` is that of the facts now. The write was decided from the first."""
        given = {
            "rules": cited(*self.rules),
            "steps": tried(*self.results),
            **self.facts,
            **changes,
        }
        asked = review({**self.action, **(action or {})}, need or self.need, **given)
        facts = asked.facts.model_copy(update={"revision": revision})
        return asked.model_copy(update={"facts": facts})


def world_with(**changes: Any) -> dict[str, Any]:
    return {**small_dataset(), **changes}


def migration(waves: str = "1", **changes: Any) -> dict[str, Any]:
    """INC-100 as the incident for a migration wave. RES-1 moves in wave 1."""
    told = {"title": f"Workspace migration wave {waves}", "summary": "Some members lost access."}
    return {"INC-100": {**small_dataset()["incidents"]["INC-100"], **told, **changes}}


def more_incidents(**changes: Any) -> dict[str, Any]:
    """INC-100, and one more that is open and differs from it as given."""
    held = small_dataset()["incidents"]
    another = {**held["INC-100"], "incident_ref": "INC-200", **changes}
    return {**held, "INC-200": another}


CASES = {
    "note": Case(NOTE, ON_A_TICKET, ("records.1",), world_with()),
    "request": Case(
        REQUEST,
        ACCESS,
        ("access.1",),
        world_with(tickets={}, entitlements=[]),
    ),
    "lost_access": Case(
        LOST, LOST_IT, ("access.4",), world_with(tickets={}, entitlements=[REMOVED], incidents={})
    ),
    "lost_report": Case(
        LOST_REPORT,
        LOST_IT,
        ("access.4",),
        world_with(tickets={}, entitlements=[REMOVED], incidents=migration()),
    ),
    "own_problem": Case(FIXED, ALONE, ("triage.5",), world_with(tickets={}), ("fixed",)),
    "new_incident": Case(NEW_INCIDENT, PROBLEM, ("triage.4",), world_with(incidents={})),
    "report": Case(REPORT, PROBLEM, ("triage.3",), world_with()),
}


def answers(reply: ReviewReply = YES, question: ReviewQuestion | None = None) -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect(ModelRole.CRITIC, REVIEW_PROMPT, reply, data=question)
    return llm


class Heard:
    """What the gateway is told."""

    def __init__(self) -> None:
        self.verdicts: list[tuple[WriteProposal, CriticVerdict]] = []

    async def critic_answered(self, proposal: WriteProposal, verdict: CriticVerdict) -> None:
        self.verdicts.append((proposal, verdict))


async def ports_in(world: dict[str, Any], **swapped: Any) -> AgentPorts:
    guarded = await GuardedWorld(data=world).started()
    return replace(guarded.ports(Agent.CRITIC), **swapped)


async def reviewed(
    request: ReviewRequest, llm: LLMPort, world: dict[str, Any], **swapped: Any
) -> CriticVerdict:
    ports = await ports_in(world, **{"approvals": Heard(), **swapped})
    return await Critic(ports, llm, CONFIG, BOOK).review(request)


async def asked(kind: str, world: dict[str, Any] | None = None, **changes: Any) -> ReviewQuestion:
    llm, case = answers(), CASES[kind]
    await reviewed(case.request(**changes), llm, world or case.world)
    question = llm.calls[0].data
    assert isinstance(question, ReviewQuestion)
    return question


# Approving and refusing


@pytest.mark.parametrize("kind", CASES)
async def test_critic_approves_a_write_that_both_checks_pass(kind: str) -> None:
    case = CASES[kind]
    request = case.request()

    verdict = await reviewed(request, answers(), case.world)

    assert verdict == CriticVerdict(
        proposal_fingerprint=request.proposal.fingerprint, approved=True
    )


@pytest.mark.parametrize(
    ("reply", "codes"),
    [
        (ReviewReply(answer=Answer.UNSURE, reasons=()), (CriticCode.MISSING_EVIDENCE,)),
        (
            ReviewReply(answer=Answer.REFUSE, reasons=(Reason.SUMMARY_OVERCLAIMS,)),
            (CriticCode.SUMMARY_OVERCLAIMS,),
        ),
        (
            ReviewReply(answer=Answer.REFUSE, reasons=(Reason.SUSPECTED_COMPROMISE,)),
            (CriticCode.SUSPECTED_COMPROMISE,),
        ),
    ],
)
async def test_critic_refuses_whatever_the_model_does_not_approve(
    reply: ReviewReply, codes: tuple[CriticCode, ...]
) -> None:
    case = CASES["note"]

    verdict = await reviewed(case.request(), answers(reply), case.world)

    assert (verdict.approved, verdict.codes) == (False, codes)


@pytest.mark.parametrize("reply", [YES, ReviewReply(answer=Answer.UNSURE, reasons=())])
async def test_critic_tells_the_gateway_its_verdict(reply: ReviewReply) -> None:
    case, heard = CASES["note"], Heard()
    request = case.request()

    verdict = await reviewed(request, answers(reply), case.world, approvals=heard)

    assert heard.verdicts == [(request.proposal, verdict)]


@pytest.mark.parametrize(
    ("kind", "changes", "world", "code"),
    [
        ("note", {"revision": 2}, {}, CriticCode.STALE_FACTS),
        ("note", {"rules": cited("triage.3")}, {}, CriticCode.POLICY_MISMATCH),
        ("note", {"text": "Their password is Falcon88."}, {}, CriticCode.SECRET_IN_SUMMARY),
        ("note", {"text": "The password is falcon"}, {}, CriticCode.SECRET_IN_SUMMARY),
        ("request", {}, {"entitlements": [HOLDS]}, CriticCode.POLICY_MISMATCH),
        ("request", {"action": {"approver_id": "EMP-1003"}}, {}, CriticCode.WRONG_FIELDS),
        ("lost_access", {}, {"entitlements": []}, CriticCode.POLICY_MISMATCH),
        ("own_problem", {"steps": tried("still_failing")}, {}, CriticCode.MISSING_EVIDENCE),
        ("new_incident", {"action": {"affected_count": 4}}, {}, CriticCode.WRONG_FIELDS),
        ("report", {}, {"incidents": {}}, CriticCode.WRONG_TARGET),
        ("report", {"action": {"affected_count": 1}}, {}, CriticCode.MISSING_EVIDENCE),
    ],
)
async def test_critic_refuses_what_code_can_see_and_asks_no_model(
    kind: str, changes: dict[str, Any], world: dict[str, Any], code: CriticCode
) -> None:
    """No model call is expected, so one would fail the test."""
    case = CASES[kind]

    verdict = await reviewed(case.request(**changes), ScriptedLLM(), {**case.world, **world})

    assert verdict.codes == (code,)


async def test_critic_approves_a_ticket_for_a_fault_no_article_is_for() -> None:
    action = {"article_id": None, "state": "open", "assignee_group": "GRP-PLATFORM"}
    case = CASES["own_problem"]

    verdict = await reviewed(case.request(action=action, steps=()), answers(), case.world)

    assert verdict.approved


async def test_critic_refuses_a_note_when_two_open_tickets_fit_what_was_said() -> None:
    held = small_dataset()["tickets"]
    tickets = {**held, "IT-2000": {**held["IT-1001"], "ticket_ref": "IT-2000"}}
    need = {"statement": "any news", "resource": detail("RES-1")}

    verdict = await reviewed(
        CASES["note"].request(need=need), ScriptedLLM(), world_with(tickets=tickets)
    )

    assert verdict.codes == (CriticCode.MISSING_EVIDENCE,)


async def test_critic_refuses_a_report_when_the_service_was_only_heard() -> None:
    case = CASES["report"]
    need = {**PROBLEM, "service": detail("SVC-1", "heard")}

    verdict = await reviewed(case.request(need=need), ScriptedLLM(), case.world)

    assert verdict.codes == (CriticCode.MISSING_EVIDENCE, CriticCode.WRONG_TARGET)


async def test_critic_refuses_a_second_incident_for_one_the_desk_opened() -> None:
    opened = {"component_id": None, "service_id": "SVC-1", "title": "Opened by the desk"}
    case = CASES["new_incident"]
    held = {"INC-200": more_incidents(**opened)["INC-200"]}

    verdict = await reviewed(case.request(), ScriptedLLM(), {**case.world, "incidents": held})

    assert verdict.codes == (CriticCode.POLICY_MISMATCH,)


@pytest.mark.parametrize(
    "changes", [{"revision": 2}, {"rules": cited("triage.3")}, {"text": "The pin is 4471."}]
)
async def test_critic_reads_nothing_for_a_write_that_is_wrong_on_its_face(
    changes: dict[str, Any],
) -> None:
    case = CASES["note"]
    ports = await ports_in(case.world)
    tickets = Faulty(ports.tickets)

    await reviewed(case.request(**changes), ScriptedLLM(), case.world, tickets=tickets)

    assert tickets.calls == []


# What cannot be answered


async def test_critic_with_no_model_gives_no_verdict() -> None:
    case, heard, llm = CASES["note"], Heard(), ScriptedLLM()
    llm.expect_failure(ModelRole.CRITIC, REVIEW_PROMPT, ReviewReply, ModelUnavailable())

    with pytest.raises(ModelUnavailable):
        await reviewed(case.request(), llm, case.world, approvals=heard)

    assert heard.verdicts == []


@pytest.mark.parametrize(
    ("kind", "port", "method"),
    [
        ("note", "tickets", "ticket"),
        ("request", "personal", "entitlements"),
        ("lost_access", "incidents", "incidents"),
        ("lost_report", "personal", "entitlements"),
        ("lost_report", "status", "status"),
        ("lost_report", "incidents", "incident"),
        ("own_problem", "personal", "devices"),
        ("new_incident", "incidents", "incidents"),
        ("report", "catalog", "component"),
    ],
)
async def test_critic_gives_no_verdict_on_records_it_cannot_read(
    kind: str, port: str, method: str
) -> None:
    case = CASES[kind]
    working = getattr(await ports_in(case.world), port)
    broken = Faulty(working, **{method: [ServiceUnreachable()]})

    with pytest.raises(ServiceUnreachable):
        await reviewed(case.request(), ScriptedLLM(), case.world, **{port: broken})


async def test_critic_gives_no_verdict_when_part_of_the_service_is_unknown() -> None:
    """An open incident could sit on the part that is missing."""
    case = CASES["new_incident"]
    components = {"CMP-2": small_dataset()["components"]["CMP-2"]}

    with pytest.raises(NotFound):
        await reviewed(case.request(), ScriptedLLM(), {**case.world, "components": components})


async def test_critic_cannot_read_another_persons_ticket() -> None:
    need = {**ON_A_TICKET, "ticket_ref": detail("IT-1002")}
    request = CASES["note"].request(action={"ticket_ref": "IT-1002"}, need=need)

    with pytest.raises(PortError):
        await reviewed(request, ScriptedLLM(), small_dataset())


# A loss reported to a migration incident (DESK-ACCESS-2026 section 4)


def two_incidents(second_wave: str) -> dict[str, Any]:
    another = {**migration(second_wave)["INC-100"], "incident_ref": "INC-200"}
    return {**migration(), "INC-200": another}


ENDED = {**REMOVED, "removed_reason": "Ended by the workspace owner at project close"}
UNCLEAR = {**REMOVED, "removed_reason": None}  # words no marker has are tested below


@pytest.mark.parametrize(
    ("changes", "world", "code"),
    [
        ({}, {"entitlements": []}, CriticCode.POLICY_MISMATCH),
        ({}, {"entitlements": [HOLDS]}, CriticCode.POLICY_MISMATCH),
        ({}, {"entitlements": [ENDED]}, CriticCode.POLICY_MISMATCH),
        ({}, {"entitlements": [UNCLEAR]}, CriticCode.MISSING_EVIDENCE),
        ({}, {"incidents": migration("2")}, CriticCode.WRONG_TARGET),
        ({}, {"incidents": migration(component_id="CMP-9")}, CriticCode.WRONG_TARGET),
        ({}, {"incidents": migration(resolved_at="2026-09-03T12:00")}, CriticCode.WRONG_TARGET),
        ({}, {"incidents": migration("1 or later")}, CriticCode.MISSING_EVIDENCE),
        ({}, {"incidents": two_incidents("1")}, CriticCode.WRONG_TARGET),
        ({"action": {"site_id": "SITE-1"}}, {}, CriticCode.WRONG_FIELDS),
        (
            {"need": {**LOST_IT, "resource": detail("RES-1", "heard")}},
            {},
            CriticCode.MISSING_EVIDENCE,
        ),
        (
            {"need": {**LOST_IT, "principal": detail("E10002")}},
            {},
            CriticCode.POLICY_MISMATCH,
        ),
    ],
)
async def test_critic_refuses_a_lost_report_the_records_do_not_bear_out(
    changes: dict[str, Any], world: dict[str, Any], code: CriticCode
) -> None:
    case = CASES["lost_report"]

    verdict = await reviewed(case.request(**changes), ScriptedLLM(), {**case.world, **world})

    assert verdict.codes == (code,)


async def test_critic_approves_a_lost_report_from_an_app_caller_who_gave_no_number() -> None:
    """The session verified them, so they are never asked for one."""
    case = CASES["lost_report"]
    request = case.request()

    verdict = await reviewed(request, answers(), case.world)

    assert (request.facts.employee_number, verdict.approved) == (None, True)


class NobodyVerified:
    """The service's status of a call on which no caller has been verified."""

    async def status(self) -> CallStatus:
        return CallStatus(
            call_id="CALL-APP", started_at=STARTED, channel="phone", started=True, ended=False
        )


async def test_critic_refuses_a_lost_report_when_nobody_is_verified() -> None:
    case = CASES["lost_report"]

    verdict = await reviewed(case.request(), ScriptedLLM(), case.world, status=NobodyVerified())

    assert verdict.codes == (CriticCode.MISSING_EVIDENCE,)


async def test_critic_approves_a_lost_report_when_the_caller_counted_colleagues() -> None:
    case = CASES["lost_report"]
    need = {**LOST_IT, "scope": detail(3)}

    verdict = await reviewed(case.request(need=need), answers(), case.world)

    assert verdict.approved


async def test_critic_shows_the_model_the_incident_and_the_wave_of_a_lost_report() -> None:
    assert await asked("lost_report") == ReviewQuestion(
        write=ProposedWrite(
            kind=WriteCase.REPORT,
            target="INC-100",
            target_name="Larch Field",
            affected_count=1,
            text=TEXT,
        ),
        need=CallerNeed(statement="my workspace is gone"),
        incident=IncidentText(
            title="Workspace migration wave 1", summary="Some members lost access."
        ),
        migration_wave=1,
        history=PastAccess.LOST,
        policy=policy("lost_report"),
    )


# What the model is shown


def policy(kind: str) -> tuple[PolicyText, ...]:
    refs = cited(*CONFIG.sections[WriteCase(kind)])
    return tuple(
        PolicyText(
            section=f"{ref.policy_id} section {ref.section}", text=str(BOOK.text_of(ref.rule_id))
        )
        for ref in refs
    )


async def test_critic_shows_the_model_a_note_and_the_need_behind_it() -> None:
    need = {**ON_A_TICKET, "deadline": detail("16:30")}

    assert await asked("note", need=need, text="Needed by 16:30.") == ReviewQuestion(
        write=ProposedWrite(kind=WriteCase.NOTE, target="IT-1001", text="Needed by 16:30."),
        need=CallerNeed(statement="add a note", deadline="16:30"),
        policy=policy("note"),
    )


async def test_critic_shows_the_model_a_request() -> None:
    assert await asked("request") == ReviewQuestion(
        write=ProposedWrite(
            kind=WriteCase.REQUEST,
            target="RES-1",
            target_name="Larch Field",
            access_level="contributor",
            text=TEXT,
        ),
        need=CallerNeed(statement="i need a workspace", access_level="contributor"),
        history=PastAccess.NEVER_HELD,
        policy=policy("request"),
    )


ENDED = {**REMOVED, "removed_reason": "Removed by the workspace owner at project close."}
READ_ONLY = {**HOLDS, "level": "read-only"}


@pytest.mark.parametrize(
    ("kind", "entitlements", "history"),
    [
        ("request", [ENDED], PastAccess.ENDED_BY_OWNER),
        ("request", [READ_ONLY], PastAccess.HOLDS),
        ("lost_access", [REMOVED], PastAccess.LOST),
    ],
    ids=["ended-by-owner", "holds-another-level", "lost"],
)
async def test_critic_tells_the_model_what_the_access_history_says(
    kind: str, entitlements: list[dict[str, Any]], history: PastAccess
) -> None:
    """The model cannot see the entitlements, and the caller's own words may say otherwise."""
    question = await asked(kind, {**CASES[kind].world, "entitlements": entitlements})

    assert question.history is history


@pytest.mark.parametrize("kind", ["note", "own_problem", "new_incident", "report"])
async def test_critic_gives_no_access_history_for_a_write_that_is_not_about_access(
    kind: str,
) -> None:
    assert (await asked(kind)).history is None


async def test_critic_shows_the_model_the_article_and_the_steps_that_were_tried() -> None:
    assert await asked("own_problem") == ReviewQuestion(
        write=ProposedWrite(
            kind=WriteCase.OWN_PROBLEM,
            target="SVC-1",
            target_name="Project Workspaces",
            article_id="KB-1",
            resolved_on_the_call=True,
            text=TEXT,
        ),
        need=CallerNeed(statement=SAID, symptom=SAID, affected_count=1),
        steps=(StepDone(article_id="KB-1", step=1, result="fixed"),),
        article=ArticleText(
            title="Project Workspaces: save errors",
            text="Applies to: all laptops.\nStep 1. Sign out and back in.",
        ),
        policy=policy("own_problem"),
    )


async def test_critic_shows_the_model_only_the_last_result_of_a_step() -> None:
    steps = tried("still_failing") + tried("fixed")

    assert (await asked("own_problem", steps=steps)).steps == (
        StepDone(article_id="KB-1", step=1, result="fixed"),
    )


async def test_critic_shows_the_model_the_incident_a_report_goes_to() -> None:
    assert await asked("report") == ReviewQuestion(
        write=ProposedWrite(kind=WriteCase.REPORT, target="INC-100", affected_count=3, text=TEXT),
        need=CallerNeed(statement=SAID, symptom=SAID, affected_count=3),
        incident=SAVE_ERRORS,
        policy=policy("report"),
    )


async def test_critic_shows_the_model_an_open_incident_a_new_one_would_sit_beside() -> None:
    question = await asked("new_incident", world_with())

    assert (question.incident, question.other_incidents) == (None, (SAVE_ERRORS,))


async def test_critic_shows_the_model_the_other_incident_a_report_could_go_to() -> None:
    slow = more_incidents(title="Slow sign-in", summary="Slow.", component_id="CMP-1")

    question = await asked("report", world_with(incidents=slow))

    assert question.other_incidents == (IncidentText(title="Slow sign-in", summary="Slow."),)


@pytest.mark.parametrize(
    "changes",
    [
        {"sites": ["SITE-2"]},
        {"component_id": "CMP-9"},
        {"opened_at": "2026-09-03T14:00"},
        {"resolved_at": "2026-09-03T12:00"},
    ],
)
async def test_critic_shows_the_model_no_incident_that_code_can_rule_out(
    changes: dict[str, Any],
) -> None:
    question = await asked("report", world_with(incidents=more_incidents(**changes)))

    assert question.other_incidents == ()


async def test_critic_shows_the_model_the_wave_and_the_incidents_that_may_cover_a_loss() -> None:
    """A migration incident counts wherever the caller sits (DESK-ACCESS-2026 section 4)."""
    case = CASES["lost_access"]
    wave = {"title": "Workspace migration wave 7", "summary": "Lost access.", "sites": ["SITE-2"]}
    held = {"INC-200": more_incidents(**wave)["INC-200"]}

    question = await asked("lost_access", {**case.world, "incidents": held})

    assert (question.migration_wave, question.other_incidents) == (
        1,
        (IncidentText(title="Workspace migration wave 7", summary="Lost access."),),
    )


async def test_critic_shows_the_model_nothing_about_who_the_people_are() -> None:
    questions = [(await asked(kind)).model_dump_json() for kind in CASES]

    assert [word for word in ("EMP-", "E1000", "Ana", "DEV-") if word in str(questions)] == []


async def test_critic_shows_the_model_only_the_need_under_review() -> None:
    case = CASES["note"]
    request = case.request()
    other = request.facts.needs[0].model_copy(update={"number": 2, "statement": "something else"})
    facts = request.facts.model_copy(update={"needs": (*request.facts.needs, other)})
    llm = answers()

    await reviewed(request.model_copy(update={"facts": facts}), llm, case.world)

    assert "something else" not in llm.calls[0].data.model_dump_json()


async def test_critic_leaves_out_a_detail_the_caller_did_not_agree_to() -> None:
    need = {**PROBLEM, "worked_before": detail(True, "heard")}

    assert (await asked("report", need=need)).need.worked_before is None


async def test_critic_asks_the_same_question_whenever_the_steps_were_tried() -> None:
    """A time would make every recorded answer useless."""
    steps = tried("fixed")
    later = tuple(step.model_copy(update={"at": step.at + timedelta(minutes=7)}) for step in steps)

    assert await asked("own_problem", steps=steps) == await asked("own_problem", steps=later)


@pytest.mark.parametrize(("slot", "approved"), [("device", True), ("resource", False)])
async def test_critic_takes_only_words_about_a_laptop_to_pick_one(
    slot: str, approved: bool
) -> None:
    case = CASES["own_problem"]
    devices = {
        **small_dataset()["devices"],
        "DEV-2": {"device_id": "DEV-2", "owner_id": ANA, "model": "Ridge 13", "image": "Classic"},
    }
    text = "Applies to: laptops on the Harbor image.\nStep 1. Sign out and back in."
    articles = {ref: {**found, "text": text} for ref, found in small_dataset()["articles"].items()}
    held = small_dataset()["employees"]
    held[ANA]["device_ids"].append("DEV-2")
    words = Unresolved(slot=slot, said="the harbor one")
    request = case.request().model_copy(update={"unresolved": words})
    world = {**case.world, "devices": devices, "articles": articles, "employees": held}

    verdict = await reviewed(request, answers(), world)

    assert verdict.approved is approved


# A removal in words no marker has (VOI-35). The reason was made up for these tests.

UNFAMILIAR = "Dropped while old groups were tidied away"
UNREAD = {**REMOVED, "removed_reason": UNFAMILIAR}


def reads(answer: str, words: str = "tidied away", *, then_reviews: bool = False) -> ScriptedLLM:
    llm = ScriptedLLM()
    llm.expect(
        ModelRole.CRITIC,
        REMOVAL_PROMPT,
        RemovalReply(answer=WhoDecided(answer), words=words),
        data=RemovalQuestion(reason=RedactedText(UNFAMILIAR)),
    )
    if then_reviews:
        llm.expect(ModelRole.CRITIC, REVIEW_PROMPT, YES)
    return llm


async def reviewed_unread(kind: str, llm: LLMPort, **swapped: Any) -> CriticVerdict:
    case = CASES[kind]
    return await reviewed(case.request(), llm, {**case.world, "entitlements": [UNREAD]}, **swapped)


@pytest.mark.parametrize(
    ("kind", "answer", "history"),
    [
        ("request", "owner", PastAccess.ENDED_BY_OWNER),
        ("lost_access", "not_owner", PastAccess.LOST),
        ("lost_report", "not_owner", PastAccess.LOST),
    ],
)
async def test_critic_reads_an_unfamiliar_removal_for_itself(
    kind: str, answer: str, history: PastAccess
) -> None:
    llm = reads(answer, then_reviews=True)

    verdict = await reviewed_unread(kind, llm)

    question = llm.calls[1].data
    assert isinstance(question, ReviewQuestion)
    assert (verdict.approved, question.history) == (True, history)


@pytest.mark.parametrize(
    ("kind", "answer", "words", "code"),
    [
        ("request", "not_owner", "tidied away", CriticCode.POLICY_MISMATCH),
        ("lost_access", "owner", "tidied away", CriticCode.POLICY_MISMATCH),
        ("lost_report", "owner", "tidied away", CriticCode.POLICY_MISMATCH),
        ("request", "unclear", "", CriticCode.MISSING_EVIDENCE),
        ("lost_access", "unclear", "", CriticCode.MISSING_EVIDENCE),
        ("lost_report", "unclear", "", CriticCode.MISSING_EVIDENCE),
        ("request", "owner", "the owner said so", CriticCode.MISSING_EVIDENCE),
    ],
)
async def test_critic_refuses_a_write_its_own_reading_of_a_removal_does_not_support(
    kind: str, answer: str, words: str, code: CriticCode
) -> None:
    """The review is not expected, so asking for it would fail the test."""
    verdict = await reviewed_unread(kind, reads(answer, words))

    assert verdict.codes == (code,)


@pytest.mark.parametrize("kind", ["request", "lost_access", "lost_report"])
async def test_critic_with_no_model_to_read_a_removal_gives_no_verdict(kind: str) -> None:
    llm, heard = ScriptedLLM(), Heard()
    llm.expect_failure(ModelRole.CRITIC, REMOVAL_PROMPT, RemovalReply, ModelUnavailable())

    with pytest.raises(ModelUnavailable):
        await reviewed_unread(kind, llm, approvals=heard)

    assert heard.verdicts == []
