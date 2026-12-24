"""Puts details into a call's facts. What the caller agreed to or keyed in is never replaced."""

from typing import TypeVar

from deskagent.contracts import CallFacts, Contract, Need, RedactedText, Slot
from deskagent.contracts.enums import DetailStatus

HolderT = TypeVar("HolderT", bound=Contract)

_OF_THE_CALL = {Slot.EMPLOYEE_ID: "employee_number", Slot.LOCATION: "location"}
_KEPT = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})


def add_need(facts: CallFacts, statement: RedactedText) -> CallFacts:
    number = max((need.number for need in facts.needs), default=0) + 1
    return facts.model_copy(
        update={"needs": (*facts.needs, Need(number=number, statement=statement))}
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
    if slot in _OF_THE_CALL:
        current = getattr(facts, _OF_THE_CALL[slot])
    else:
        need = next((need for need in facts.needs if need.number == need_number), None)
        current = getattr(need, slot.value, None)
    return current is not None and current.status in _KEPT and current.value != value


def _with_detail(holder: HolderT, field: str, value: object, turn: int) -> HolderT:
    current = getattr(holder, field)
    if current is not None and (current.status in _KEPT or current.value == value):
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
