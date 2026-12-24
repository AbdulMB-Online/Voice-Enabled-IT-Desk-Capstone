"""Puts details into a call's facts. What the caller agreed to or keyed in is never replaced."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import TypeVar

from deskagent.contracts import CallFacts, Contract, Location, Need, RedactedText, Slot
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
    facts: CallFacts, slot: Slot, value: object, *, turn: int, need_number: int | None
) -> CallFacts:
    """Records what was heard. The need number is ignored for a detail of the whole call."""
    if slot in _OF_THE_CALL:
        return _with_detail(facts, _OF_THE_CALL[slot], value, turn)
    if all(need.number != need_number for need in facts.needs):
        raise LookupError("the facts hold no such need")
    needs = tuple(
        _with_detail(need, slot.value, value, turn) if need.number == need_number else need
        for need in facts.needs
    )
    return facts.model_copy(update={"needs": needs})


def keeps_another(facts: CallFacts, slot: Slot, value: object, *, need_number: int | None) -> bool:
    """Whether the caller already agreed to, or keyed in, a different value."""
    agreed = _agreed(facts, slot, need_number)
    return agreed is not None and agreed != value and not _same_place(agreed, value)


def _same_place(one: object, other: object) -> bool:
    """Whether one is only the site and the other is a building in it, or the same site."""
    if not isinstance(one, Location) or not isinstance(other, Location):
        return False
    return one.site_id == other.site_id and None in (one.building_id, other.building_id)


def has_agreed(facts: CallFacts, slot: Slot, *, need_number: int | None) -> bool:
    return _agreed(facts, slot, need_number) is not None


def _agreed(facts: CallFacts, slot: Slot, need_number: int | None) -> object:
    if slot in _OF_THE_CALL:
        current = getattr(facts, _OF_THE_CALL[slot])
    else:
        need = next((need for need in facts.needs if need.number == need_number), None)
        current = getattr(need, slot.value, None)
    return current.value if current is not None and current.status in _KEPT else None


def cleared(facts: CallFacts, slot: Slot, *, need_number: int) -> CallFacts:
    """Without a detail of one need that was only heard. The caller says there is none."""
    if has_agreed(facts, slot, need_number=need_number):
        return facts
    needs = tuple(
        need.model_copy(update={slot.value: None}) if need.number == need_number else need
        for need in facts.needs
    )
    return facts.model_copy(update={"needs": needs})


def _adds_the_building(known: object, value: object) -> bool:
    return (
        _same_place(known, value) and isinstance(value, Location) and value.building_id is not None
    )


def _with_detail(holder: HolderT, field: str, value: object, turn: int) -> HolderT:
    current = getattr(holder, field)
    if current is not None and not _adds_the_building(current.value, value):
        same = current.value == value or _same_place(current.value, value)
        if same or current.status in _KEPT:
            return holder
    detail = {"value": value, "status": DetailStatus.HEARD, "turn": turn}
    # Validated again, because a copy with an update skips the contract's own checks.
    fields = {name: getattr(holder, name) for name in type(holder).model_fields}
    return type(holder).model_validate({**fields, field: detail})


def revised(before: CallFacts, after: CallFacts) -> CallFacts:
    """One reply raises the revision once, however many details it gave, and only if any."""
    if after == before:
        return before
    return after.model_copy(update={"revision": before.revision + 1})
