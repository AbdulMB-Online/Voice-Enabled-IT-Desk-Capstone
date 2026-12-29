"""What a run keeps about each call, so that a crash cannot lose or repeat one."""

import pytest
from support.stores import CheckpointHarness

from deskagent.contracts import CallCheckpoint, CallId
from deskagent.domain.call.report import unworked_entry
from deskagent.ports import StoreConflict, StoreUnavailable

CALL = CallId("CALL-1")
ENTRY = unworked_entry(CALL)


async def test_checkpoints_a_call_that_began_has_no_result(kept: CheckpointHarness) -> None:
    await kept.port.begin(CALL)

    assert await kept.port.all() == (CallCheckpoint(call_id=CALL),)


async def test_checkpoints_a_settled_call_keeps_its_entry(kept: CheckpointHarness) -> None:
    await kept.port.begin(CALL)
    await kept.port.settle(CALL, ENTRY)

    assert await kept.port.all() == (CallCheckpoint(call_id=CALL, entry=ENTRY),)


async def test_checkpoints_a_closed_call_keeps_its_entry(kept: CheckpointHarness) -> None:
    await kept.port.begin(CALL)
    await kept.port.settle(CALL, ENTRY)
    await kept.port.close(CALL)

    assert await kept.port.all() == (CallCheckpoint(call_id=CALL, entry=ENTRY, closed=True),)


async def test_checkpoints_beginning_again_keeps_a_result(kept: CheckpointHarness) -> None:
    await kept.port.begin(CALL)
    await kept.port.settle(CALL, ENTRY)

    with pytest.raises(StoreConflict):
        await kept.port.begin(CALL)


async def test_checkpoints_a_result_is_never_replaced(kept: CheckpointHarness) -> None:
    await kept.port.begin(CALL)
    await kept.port.settle(CALL, ENTRY)

    with pytest.raises(StoreConflict):
        await kept.port.settle(CALL, ENTRY.model_copy(update={"next_owner": "Q-1"}))


async def test_checkpoints_a_call_with_no_result_cannot_close(kept: CheckpointHarness) -> None:
    await kept.port.begin(CALL)

    with pytest.raises(StoreConflict):
        await kept.port.close(CALL)


async def test_checkpoints_that_are_down_say_so(kept: CheckpointHarness) -> None:
    kept.go_down()

    with pytest.raises(StoreUnavailable):
        await kept.port.begin(CALL)


async def test_checkpoints_a_redrafted_note_replaces_only_the_note(
    kept: CheckpointHarness,
) -> None:
    await kept.port.begin(CALL)
    await kept.port.settle(CALL, ENTRY)
    await kept.port.close(CALL)

    await kept.port.redraft(CALL, "A fuller account.")

    expected = ENTRY.model_copy(update={"note": "A fuller account."})
    assert await kept.port.all() == (CallCheckpoint(call_id=CALL, entry=expected, closed=True),)


async def test_checkpoints_a_call_with_no_result_has_no_note_to_redraft(
    kept: CheckpointHarness,
) -> None:
    await kept.port.begin(CALL)

    with pytest.raises(StoreConflict):
        await kept.port.redraft(CALL, "A fuller account.")
