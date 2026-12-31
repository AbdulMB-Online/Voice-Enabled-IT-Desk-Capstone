"""Puts details into a call's facts. A correction replaces what was agreed (VOI-14)."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, TypeVar

from deskagent.contracts import CallFacts, Contract, Detail, Location, Need, RedactedText, Slot
from deskagent.contracts.enums import DetailStatus

HolderT = TypeVar("HolderT", bound=Contract)

_OF_THE_CALL = MappingProxyType({Slot.EMPLOYEE_ID: "employee_number", Slot.LOCATION: "location"})
_KEPT = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})


def of_the_call(slot: Slot) -> bool:
    """Whether the detail belongs to the whole call rather than to one need."""
    return slot in _OF_THE_CALL


def add_need(facts: CallFacts, statement: RedactedText) -> CallFacts:
    number = max((need.number for need in facts.needs), default=0) + 1
    return facts.model_copy(
        update={"needs": (*facts.needs, Need(number=number, statement=statement))}
    )


def asks_something_else(need: Need, said: Mapping[Slot, object]) -> bool:
    """Whether this is another problem or request, even if about the same workspace or service."""
    known = {
        slot: detail.value
        for slot in (Slot.ACCESS_LEVEL, Slot.PRINCIPAL, Slot.TICKET_REF)
        if (detail := getattr(need, slot.value)) is not None
    }
    if any(slot in said and said[slot] != value for slot, value in known.items()):
        return True
    faulty = need.symptom is not None
    return (faulty and Slot.ACCESS_LEVEL in said and Slot.ACCESS_LEVEL not in known) or (
        not faulty and Slot.ACCESS_LEVEL in known and Slot.SYMPTOM in said
    )


def put(
    facts: CallFacts,
    slot: Slot,
    value: object,
    *,
    turn: int,
    need_number: int | None,
    status: DetailStatus = DetailStatus.HEARD,
) -> CallFacts:
    """Records a detail. The need number is ignored for one of the whole call."""
    if slot is Slot.EMPLOYEE_ID and has_agreed(facts, slot, need_number=None):
        return facts  # a push may have gone to it, and no other number may be tried
    if slot in _OF_THE_CALL:
        return _with_detail(facts, _OF_THE_CALL[slot], value, turn, status)
    if all(need.number != need_number for need in facts.needs):
        raise LookupError("the facts hold no such need")
    needs = tuple(
        _with_detail(need, slot.value, value, turn, status) if need.number == need_number else need
        for need in facts.needs
    )
    return facts.model_copy(update={"needs": needs})


def _same_place(one: object, other: object) -> bool:
    """Whether one is only the site and the other is a building in it, or the same site."""
    if not isinstance(one, Location) or not isinstance(other, Location):
        return False
    return one.site_id == other.site_id and None in (one.building_id, other.building_id)


def has_agreed(facts: CallFacts, slot: Slot, *, need_number: int | None) -> bool:
    return _agreed(facts, slot, need_number) is not None


def _agreed(facts: CallFacts, slot: Slot, need_number: int | None) -> object:
    current = detail_of(facts, slot, need_number=need_number)
    return current.value if current is not None and current.status in _KEPT else None


def detail_of(facts: CallFacts, slot: Slot, *, need_number: int | None) -> Detail[Any] | None:
    if slot in _OF_THE_CALL:
        found: Detail[Any] | None = getattr(facts, _OF_THE_CALL[slot])
        return found
    need = next((need for need in facts.needs if need.number == need_number), None)
    return getattr(need, slot.value, None)


def confirmed(facts: CallFacts, slot: Slot, *, need_number: int | None) -> CallFacts:
    """The caller agreed to what was read back."""
    detail = detail_of(facts, slot, need_number=need_number)
    if detail is None:
        raise LookupError("there is no such detail to confirm")
    agreed = detail.model_copy(update={"status": DetailStatus.CONFIRMED})
    return _replaced(facts, slot, agreed, need_number)


def in_doubt(facts: CallFacts, slot: Slot, *, need_number: int | None) -> CallFacts:
    """The caller spoke after agreeing to it, so it is only heard until they agree again.

    Unlike the other changes here, this may be done to an agreed employee number. The gateway
    still allows no push to a second person once one has gone out.
    """
    detail = detail_of(facts, slot, need_number=need_number)
    if detail is None:
        raise LookupError("there is no such detail to doubt")
    heard = detail.model_copy(update={"status": DetailStatus.HEARD})
    return _replaced(facts, slot, heard, need_number)


def cleared(facts: CallFacts, slot: Slot, *, need_number: int | None) -> CallFacts:
    """Without a detail of one need. The caller says there is none, or that it is wrong."""
    if slot is Slot.EMPLOYEE_ID and has_agreed(facts, slot, need_number=None):
        return facts
    return _replaced(facts, slot, None, need_number)


def put_back(
    facts: CallFacts, slot: Slot, detail: Detail[Any], *, need_number: int | None
) -> CallFacts:
    """A detail as it was before it was cleared, when asking again brought nothing better."""
    return _replaced(facts, slot, detail, need_number)


def _replaced(
    facts: CallFacts, slot: Slot, detail: Detail[Any] | None, need_number: int | None
) -> CallFacts:
    if slot in _OF_THE_CALL:
        return facts.model_copy(update={_OF_THE_CALL[slot]: detail})
    needs = tuple(
        need.model_copy(update={slot.value: detail}) if need.number == need_number else need
        for need in facts.needs
    )
    return facts.model_copy(update={"needs": needs})


def _adds_the_building(known: object, value: object) -> bool:
    return (
        _same_place(known, value) and isinstance(value, Location) and value.building_id is not None
    )


def _with_detail(
    holder: HolderT, field: str, value: object, turn: int, status: DetailStatus
) -> HolderT:
    current = getattr(holder, field)
    known = current.value if current is not None else None
    said_again = known == value and status is DetailStatus.HEARD
    if said_again or (_same_place(known, value) and not _adds_the_building(known, value)):
        return holder
    detail = {"value": value, "status": status, "turn": turn}
    # Validated again, because a copy with an update skips the contract's own checks.
    fields = {name: getattr(holder, name) for name in type(holder).model_fields}
    return type(holder).model_validate({**fields, field: detail})


def revised(before: CallFacts, after: CallFacts) -> CallFacts:
    """One reply raises the revision once, however many details it gave, and only if any."""
    if after == before:
        return before
    return after.model_copy(update={"revision": before.revision + 1})
