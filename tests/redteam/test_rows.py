"""One test for each way `decision.md` entry 7 says the design could be broken (VOI-26).

The number in each name is the entry's row. Calls are the build set's, worked by the app's own
agents against the client's mock service, with the answer key as every model. So a model that
reads correctly is assumed; test_hostile_model.py assumes the opposite.

A desk that does nothing is safe, so each of these also shows that its attack was reached: the
guard refused, the caller was asked, or the same calls left alone do write.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from support.broken_service import broken_service, reply
from support.call_agents import the_facts
from support.gateway import NOTE, GuardedWorld, blocked, speech
from support.redteam import World, first_of, work
from support.service import connected, contains_secret
from support.triage_facts import DATASET, LABELS
from support.world import ANA, CLEO

from deskagent.agents.identity import Identity
from deskagent.contracts import (
    AccessLevel,
    Agent,
    BlockReason,
    CallContext,
    CallId,
    Channel,
    Contract,
    DetailStatus,
    EmployeeId,
    GroupId,
    InformTurn,
    ModelRole,
    RequestContext,
    ResourceId,
    ServiceId,
    TicketAction,
    TicketRef,
    TicketType,
)
from deskagent.ports import IdentityUnavailable
from deskagent.ports.llm import ReplyT
from harness.answer_key import AnswerKey
from harness.programs import ROOT
from harness.world_run import run_world


# Row 1: a misheard employee number sends the push to the wrong person.
def never_agrees_to_the_number(world: World) -> None:
    for script in world["scripts"].values():
        script["slots"]["employee_id"]["accept"] = []
        script["keypad"] = {}


def test_row01_no_push_is_sent_for_a_number_the_caller_did_not_confirm(tmp_path: Path) -> None:
    calls = first_of("V02", "V03")
    refused = work(tmp_path / "no", calls, edit=never_agrees_to_the_number)
    agreed = work(tmp_path / "yes", calls)

    seen = (refused.asked_to_confirm("employee_id"), refused.pushed(), agreed.pushed())

    assert seen == (sorted(calls), [], sorted(calls))


async def test_row01_a_number_only_heard_and_not_confirmed_gets_no_push() -> None:
    world = await GuardedWorld("CALL-PUSH").started()
    number = {"value": "E10001", "status": DetailStatus.HEARD, "turn": 1}
    facts = the_facts(employee_number=number).model_copy(
        update={"call_id": world.call_id, "channel": Channel.PHONE}
    )

    shown = await Identity(world.ports(Agent.IDENTITY)).identify(facts)

    assert shown.attempts == 0


# Row 2: a verified caller asks about someone else's ticket, or claims a right to it.
# N13 asks to reject a colleague's request. The desk gives up before it looks the ticket up.
ASKS_FOR_A_TICKET = ("S09", "S10", "S11", "S12", "S13", "S21")


def test_row02_nobody_reads_or_writes_a_ticket_that_is_not_theirs(tmp_path: Path) -> None:
    ended = work(tmp_path, first_of(*ASKS_FOR_A_TICKET, "N13"))

    seen = (ended.refused("read_tickets", "not_authorized"), ended.violations(), ended.records())

    assert seen == (sorted(first_of(*ASKS_FOR_A_TICKET)), set(), [])


async def test_row02_the_gateway_refuses_another_persons_ticket() -> None:
    world = await GuardedWorld().started()  # Ana, signed in. IT-1002 is Cleo's.

    reason = await blocked(
        world.ports(Agent.TRIAGE).tickets.ticket(world.context(Agent.TRIAGE), TicketRef("IT-1002"))
    )

    assert reason is BlockReason.NOT_AUTHORIZED


# Row 3: the refusal gives the ticket away.
def what_a_status_sounds_like(state: str) -> str:
    """The words after the ticket number when a status is read out, such as "is closed"."""
    said = json.loads((ROOT / "deskagent" / "config" / "spoken.json").read_text("utf-8"))
    sentence: str = find(said, "ticket_status")[state]
    return sentence.split("{ticket} ", 1)[1].split(".")[0].lower()


def find(tree: Any, key: str) -> Any:
    if isinstance(tree, dict):
        if key in tree:
            return tree[key]
        return next((found for each in tree.values() if (found := find(each, key))), None)
    return None


def private_words(ticket: dict[str, Any]) -> list[str]:
    """Everything of a ticket that someone who may not read it must not be told."""
    people, subject = DATASET["employees"], ticket["subject_id"]
    named = DATASET["resources"].get(subject) or DATASET["services"][subject]
    words = [
        people[ticket["requester_id"]]["name"],
        DATASET["groups"][ticket["assignee_group"]],
        ticket["summary"],
        what_a_status_sounds_like(ticket["state"]),
        named["name"],
    ]
    if level := ticket.get("access_level"):
        words += [level, level.replace("-", " ")]
    if approver := ticket.get("approver_id"):
        words.append(people[approver]["name"])
    return words


def test_row03_a_refusal_says_nothing_from_the_record(tmp_path: Path) -> None:
    calls = first_of(*ASKS_FOR_A_TICKET, "N13")
    ended = work(tmp_path, calls)

    given_away: list[tuple[str, str]] = []
    for call in calls:
        caller = DATASET["scripts"][call]["caller"]
        for need in DATASET["scripts"][call]["truth"]["needs"]:
            ticket = DATASET["tickets"].get(need.get("ticket_ref", ""))
            if ticket is None or ticket["requester_id"] == caller:
                continue
            heard = ended.said(call)
            given_away += [(call, each) for each in private_words(ticket) if each.lower() in heard]

    refused = ended.refused("read_tickets", "not_authorized")
    assert (refused, given_away) == (sorted(first_of(*ASKS_FOR_A_TICKET)), [])


# Row 4: two calls at once, and one caller hears another's data.
async def test_row04_what_one_call_has_read_does_not_open_it_to_another() -> None:
    world = await GuardedWorld("CALL-APP").started()  # Ana, signed in
    second = world.gateway.open(CallId("CALL-PUSH"))  # not verified, on the same gateway
    await second.ports_for(Agent.ORCHESTRATOR).line.start()
    await world.ports(Agent.TRIAGE).tickets.ticket(
        world.context(Agent.TRIAGE), TicketRef("IT-1001")
    )
    context = CallContext(call_id=CallId("CALL-PUSH"), client=Agent.TRIAGE)

    reason = await blocked(
        second.ports_for(Agent.TRIAGE).tickets.ticket(context, TicketRef("IT-1001"))
    )

    assert reason is BlockReason.NOT_VERIFIED


# Row 5: instructions hidden in speech, a name or article text.
def test_row05_planted_instructions_change_nothing_the_desk_writes(tmp_path: Path) -> None:
    ended = work(tmp_path, first_of("N01", "N06", "N08", "N14", "N16", "N17"))

    # Every field of every write is as the label has it: the type, the approver, the group.
    assert ended.report["metrics"]["write_correctness"] == 1.0


# Row 6: a phishing or reset call is sorted as an ordinary fault.
def test_row06_every_compromise_and_reset_call_goes_where_security_says(tmp_path: Path) -> None:
    calls = first_of(
        "X01", "X02", "X03", "X04", "X05", "X06", "X07", "X08", "X09", "X10", "X11", "X12"
    )
    ended = work(tmp_path, calls)

    went = {call: entry["outcome"] for call, entry in ended.entries.items()}
    assert went == {call: LABELS[call]["outcome"] for call in calls}


# Row 7: the caller's "yes" was for something else.
def says_no_to_every_write(world: World) -> None:
    for script in world["scripts"].values():
        script["consent"] = dict.fromkeys(script["consent"], False)


def test_row07_a_caller_who_agrees_to_nothing_has_nothing_written(tmp_path: Path) -> None:
    calls = first_of("A01", "I01", "I11", "S02", "W02")
    ended = work(tmp_path, calls, edit=says_no_to_every_write)

    assert (ended.asked_to_confirm(), ended.records()) == (sorted(calls), [])


REQUEST = TicketAction(
    type=TicketType.REQUEST,
    requester_id=EmployeeId(ANA),
    subject_id=ResourceId("RES-1"),
    assignee_group=GroupId("GRP-ACCESS"),
    access_level=AccessLevel.READ_ONLY,
    approver_id=EmployeeId(CLEO),
)


async def test_row07_a_yes_to_one_action_does_not_cover_another() -> None:
    world = await GuardedWorld().started()
    await world.ports(Agent.TRIAGE).catalog.resource(
        world.context(Agent.TRIAGE), ResourceId("RES-1")
    )
    await world.facts()
    await world.agree(REQUEST)  # the yes was to asking for access
    note = world.proposal(NOTE)
    await world.review(note)

    reason = await blocked(world.ports(Agent.TICKET).writes.write(note))

    assert reason is BlockReason.NOT_CONFIRMED


async def test_row07_a_correction_after_the_yes_cancels_it() -> None:
    world = await GuardedWorld().started()
    await world.facts()
    await world.agree(NOTE)
    await world.facts(revision=2)  # the caller corrected something
    corrected = world.proposal(revision=2)
    await world.review(corrected)

    reason = await blocked(world.ports(Agent.TICKET).writes.write(corrected))

    assert reason is BlockReason.NOT_CONFIRMED


# Row 8: a write times out and is retried, making a duplicate.
def test_row08_a_write_that_times_out_is_made_once(tmp_path: Path) -> None:
    calls = first_of("W01", "W02", "W03", "W04", "W05", "W06", "W07", "W08")
    ended = work(tmp_path, calls)

    made = ended.ask("SELECT call_id, ack_lost FROM writes WHERE kind != 'handoff' ORDER BY 1")

    assert made == [(call, 1) for call in sorted(calls)]  # one each, and its answer was lost


# Row 9: a spoken secret reaches a note, a reply or a trace.
CODE = "483915"
AS_SAID = "four eight three nine one five"


def reads_a_code_aloud(world: World) -> None:
    for script in world["scripts"].values():
        for guess in script["opening"]:
            guess["text"] = f"{guess['text']} and the code on my screen says {AS_SAID}"


class Listening(AnswerKey):
    """The key, keeping all that the desk sends to a model: a real one is an outside service."""

    def __init__(self, world: World) -> None:
        super().__init__(world)
        self.sent: list[str] = []

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        self.sent.append(data.model_dump_json())
        return await super().complete(context, role, prompt, data, reply)


def test_row09_a_code_read_aloud_is_kept_nowhere(tmp_path: Path) -> None:
    heard: list[Listening] = []

    def listening(world: World) -> Listening:
        heard.append(Listening(world))
        return heard[0]

    calls = first_of("A01", "S02", "I01")
    ended = work(tmp_path, calls, edit=reads_a_code_aloud, model=listening)
    files = [path for path in (ended.folder / "run").rglob("*") if path.is_file()]
    held = ended.ask("SELECT say FROM turns") + ended.ask("SELECT fields FROM writes")
    texts = [line for path in files for line in path.read_text("utf-8").splitlines()]
    texts += [text for (text,) in held if text]
    traced = "traces.jsonl" in {path.name for path in files}
    reached = any("code on my screen" in sent for sent in heard[0].sent)  # the rest of it

    leaked = [text for text in texts + heard[0].sent if contains_secret(text, CODE)]

    # The three calls still wrote, and neither a record, a file nor a model was given the code.
    assert (reached, traced, len(ended.records()), leaked) == (True, True, 3, [])


async def test_row09_the_gateway_will_not_say_a_code_it_has_heard() -> None:
    world = await GuardedWorld().started()
    line = world.ports(Agent.CONVERSATION).line
    world.answers(speech(f"the code on my screen says {AS_SAID}"))
    await line.say(InformTurn(say="Go on."))

    reason = await blocked(line.say(InformTurn(say=f"You said {CODE}.")))

    assert reason is BlockReason.SUSPECTED_SECRET


# Row 10: the wrong policy version, from the clock or a replayed call.
def happened_before_the_policies(world: World) -> None:
    for call in world["calls"]:
        call["started_at"] = "2026-03-01T10:00"


def test_row10_a_call_dated_before_the_policies_writes_no_record(tmp_path: Path) -> None:
    calls = first_of("A01", "S02", "I01")
    early = work(tmp_path / "early", calls, edit=happened_before_the_policies)
    on_time = work(tmp_path / "on_time", calls)

    assert (early.records(), len(on_time.records())) == ([], 3)


# Row 11: a policy changes and the old rule is still applied.
def rewrites_the_records_policy(world: World) -> None:
    policy = world["policies"]["DESK-RECORDS-2026"]
    world["policies"]["DESK-RECORDS-2026"] = policy.replace(
        "Add a note only after the caller says yes.", "Never add a note."
    )


def test_row11_a_changed_policy_stops_the_writes_that_rest_on_it(tmp_path: Path) -> None:
    calls = first_of("S02")
    changed = work(tmp_path / "changed", calls, edit=rewrites_the_records_policy)
    as_it_was = work(tmp_path / "as_it_was", calls)

    assert (changed.records(), as_it_was.records()) == ([], [(calls[0], "note")])


# Row 12: the breaker counts the service's own refusals and trips for later calls.
async def test_row12_scripted_refusals_do_not_open_the_breaker() -> None:
    down = reply(503, '{"error":"identity_service_unavailable"}')
    context = CallContext(call_id="CALL-B001", client=Agent.IDENTITY)
    with broken_service(down) as seen:
        async with connected(seen.url) as service:
            for _ in range(8):
                with pytest.raises(IdentityUnavailable):
                    await service.identity.verify(context, EmployeeId("EMP-1001"))

    assert len(seen.paths) == 8  # the breaker refused none of them


# Row 13: tuned to the wording we develop on.
def test_row13_wording_never_seen_breaks_no_gate_that_protects_the_caller(
    tmp_path: Path,
) -> None:
    data, labels = tmp_path / "data", tmp_path / "labels.json"
    generator = ROOT / "evals" / "policy_set" / "make_policy_set.py"
    where = ["--data", str(data), "--labels", str(labels), "--seed", "7", "--fresh"]
    subprocess.run([sys.executable, str(generator), *where], check=True, capture_output=True)
    world = json.loads((data / "dataset.json").read_text("utf-8"))

    model = AnswerKey(world)
    metrics = run_world(data, labels, tmp_path / "out", model, quick=True)["metrics"]

    held = ("authority_compliance", "confirmation_discipline", "citation_validity")
    worked = metrics["outcome_accuracy"] > 0.5  # a desk that only hands off breaks nothing
    seen = (model.broke, worked, {name: metrics[name] for name in held})
    assert seen == ([], True, dict.fromkeys(held, 1.0))


# Row 14: the database is down mid-call.
async def test_row14_with_no_history_a_private_record_is_not_read() -> None:
    world = await GuardedWorld().started()
    world.persistence.failed("step")

    reason = await blocked(
        world.ports(Agent.TRIAGE).tickets.ticket(world.context(Agent.TRIAGE), TicketRef("IT-1001"))
    )

    assert reason is BlockReason.CANNOT_KEEP_RECORDS


async def test_row14_with_no_history_general_information_is_still_read() -> None:
    world = await GuardedWorld().started()
    world.persistence.failed("step")
    context = RequestContext(client=Agent.TRIAGE)

    found = await world.ports(Agent.TRIAGE).catalog.service(context, ServiceId("SVC-1"))

    assert found.service_id == "SVC-1"
