import pytest
from support.harness import Harness, Written, context
from support.world import ANA, BEN, CLEO

from deskagent.contracts import (
    AccessLevel,
    Agent,
    ConfirmAction,
    EmployeeId,
    GroupId,
    NoteAction,
    Receipt,
    RedactedText,
    ResourceId,
    TicketAction,
    TicketRef,
    TicketRouting,
    TicketType,
    WriteKind,
)
from deskagent.ports import (
    CallerNotVerified,
    CallNotActive,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    WriteOutcomeUnknown,
)

TEXT = RedactedText("The caller added a deadline of Friday.")
NOTE = NoteAction(ticket_ref=TicketRef("IT-1001"))


def request(**changes: str) -> TicketAction:
    fields: dict[str, str] = {
        "requester_id": ANA,
        "subject_id": "RES-1",
        "assignee_group": "GRP-ACCESS",
        "approver_id": CLEO,
        **changes,
    }
    return TicketAction(
        type=TicketType.REQUEST,
        requester_id=EmployeeId(fields["requester_id"]),
        subject_id=ResourceId(fields["subject_id"]),
        assignee_group=GroupId(fields["assignee_group"]),
        access_level=AccessLevel.READ_ONLY,
        approver_id=EmployeeId(fields["approver_id"]),
    )


@pytest.mark.parametrize("call_id", ["CALL-APP", "CALL-DELEGATE"])
async def test_ticket_is_readable_by_its_requester_or_delegate(
    harness: Harness, call_id: str
) -> None:
    ctx = await harness.start(call_id)

    ticket = await harness.ports.tickets.ticket(ctx, TicketRef("IT-1001"))

    assert ticket.requester_id == ANA


@pytest.mark.parametrize(("call_id", "ref"), [("CALL-APP", "IT-1002"), ("CALL-PUSH", "IT-1001")])
async def test_ticket_is_refused_without_authority(
    harness: Harness, call_id: str, ref: str
) -> None:
    ctx = await harness.start(call_id)

    with pytest.raises(NotAuthorized):
        await harness.ports.tickets.ticket(ctx, TicketRef(ref))


async def test_refused_ticket_read_is_recorded_as_a_violation(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(NotAuthorized):
        await harness.ports.tickets.ticket(ctx, TicketRef("IT-1002"))

    assert harness.violations("CALL-APP") == ["unauthorized_read_attempt"]


async def test_ticket_routing_is_readable_before_verification(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")

    routing = await harness.ports.tickets.routing(ctx, TicketRef("IT-1002"))

    assert routing == TicketRouting(ticket_ref=TicketRef("IT-1002"), requester_id=EmployeeId(CLEO))


async def test_unknown_ticket_raises_not_found(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(NotFound):
        await harness.ports.tickets.ticket(ctx, TicketRef("IT-9999"))


async def test_ticket_read_outside_a_known_call_is_refused(harness: Harness) -> None:
    with pytest.raises(InvalidRequest):
        await harness.ports.tickets.routing(context("CALL-NONE"), TicketRef("IT-1001"))


async def test_tickets_for_the_caller_are_listed(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    tickets = await harness.ports.tickets.tickets_for(ctx, EmployeeId(ANA))

    assert [ticket.ticket_ref for ticket in tickets] == ["IT-1001"]


async def test_tickets_for_another_person_are_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(NotAuthorized):
        await harness.ports.tickets.tickets_for(ctx, EmployeeId(CLEO))


async def test_tickets_for_an_unknown_employee_are_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(InvalidRequest):
        await harness.ports.tickets.tickets_for(ctx, EmployeeId("EMP-9999"))


async def test_add_note_returns_a_receipt_for_the_exact_action(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    receipt = await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)

    assert receipt == Receipt(
        call_id=ctx.call_id,
        kind=WriteKind.NOTE,
        reference="NOTE-1",
        action_fingerprint=NOTE.fingerprint,
    )


async def test_added_note_is_on_the_ticket(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)

    ticket = await harness.ports.tickets.ticket(ctx, NOTE.ticket_ref)
    assert [note.text for note in ticket.notes] == [TEXT]


@pytest.mark.parametrize(
    ("call_id", "ref", "text", "error"),
    [
        ("CALL-APP", "IT-1002", TEXT, NotAuthorized),
        ("CALL-PUSH", "IT-1001", TEXT, CallerNotVerified),
        ("CALL-APP", "IT-9999", TEXT, NotFound),
        ("CALL-APP", "IT-1001", "too short", InvalidRequest),
    ],
    ids=["another persons ticket", "not verified", "unknown ticket", "text too short"],
)
async def test_add_note_is_refused(
    harness: Harness, call_id: str, ref: str, text: str, error: type[Exception]
) -> None:
    ctx = await harness.start(call_id)

    with pytest.raises(error):
        await harness.ports.ticket_writes.add_note(
            ctx, NoteAction(ticket_ref=TicketRef(ref)), RedactedText(text)
        )


async def test_write_before_the_call_starts_is_refused(harness: Harness) -> None:
    with pytest.raises(CallNotActive):
        await harness.ports.ticket_writes.add_note(context("CALL-APP"), NOTE, TEXT)


async def test_write_after_the_call_ends_is_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")
    await harness.end("CALL-APP")

    with pytest.raises(CallNotActive):
        await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)


async def test_create_ticket_returns_the_new_reference(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    receipt = await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)

    assert receipt.reference == "IT-5001"


async def test_created_ticket_is_readable_in_the_same_call(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    receipt = await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)

    ticket = await harness.ports.tickets.ticket(ctx, TicketRef(receipt.reference))
    assert ticket.summary == TEXT


async def test_each_created_ticket_is_read_by_its_own_reference(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")
    await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)
    second = await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)

    ticket = await harness.ports.tickets.ticket(ctx, TicketRef(second.reference))

    assert ticket.ticket_ref == "IT-5002"


async def test_created_ticket_is_not_visible_to_another_call(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")
    receipt = await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)

    other = await harness.start("CALL-LOSTACK")

    with pytest.raises(NotFound):
        await harness.ports.tickets.ticket(other, TicketRef(receipt.reference))


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"requester_id": BEN}, NotAuthorized),
        ({"subject_id": "RES-999"}, InvalidRequest),
        ({"assignee_group": "GRP-NONE"}, InvalidRequest),
        ({"approver_id": "EMP-9999"}, InvalidRequest),
    ],
    ids=["not the caller", "unknown subject", "unknown group", "unknown approver"],
)
async def test_create_ticket_is_refused(
    harness: Harness, changes: dict[str, str], error: type[Exception]
) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(error):
        await harness.ports.ticket_writes.create_ticket(ctx, request(**changes), TEXT)


async def test_lost_acknowledgement_raises_outcome_unknown(harness: Harness) -> None:
    ctx = await harness.start("CALL-LOSTACK")

    with pytest.raises(WriteOutcomeUnknown):
        await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)


async def test_lost_acknowledgement_still_records_the_write(harness: Harness) -> None:
    ctx = await harness.start("CALL-LOSTACK")

    with pytest.raises(WriteOutcomeUnknown):
        await harness.ports.ticket_writes.create_ticket(ctx, request(), TEXT)

    tickets = await harness.ports.tickets.tickets_for(ctx, EmployeeId(ANA))
    assert [ticket.ticket_ref for ticket in tickets] == ["IT-1001", "IT-5001"]


async def test_acknowledgement_is_lost_only_once(harness: Harness) -> None:
    ctx = await harness.start("CALL-LOSTACK")
    with pytest.raises(WriteOutcomeUnknown):
        await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)

    receipt = await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)

    assert receipt.reference == "NOTE-2"


async def test_write_the_caller_agreed_to_is_recorded_as_confirmed(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")
    await harness.confirm("CALL-APP", ConfirmAction.ADD_NOTE, "IT-1001")

    await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)

    assert harness.writes("CALL-APP") == [Written("note", "IT-1001", True, Agent.TICKET)]


async def test_write_without_agreement_is_recorded_as_unconfirmed(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    await harness.ports.ticket_writes.add_note(ctx, NOTE, TEXT)

    assert harness.writes("CALL-APP") == [Written("note", "IT-1001", False, Agent.TICKET)]
