"""The list of handoffs no queue is known to have, for a person to check (VOI-11)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from support.stores import INFO

from deskagent.adapters.files import create_run, reopen_run
from deskagent.adapters.memory import MemoryUnconfirmed
from deskagent.contracts import CallId, CaseType, HandoffReason, QueueId
from deskagent.ports import (
    Delivery,
    RunFolderError,
    StoreUnavailable,
    UnconfirmedHandoff,
    UnconfirmedHandoffs,
)

QUEUE = QueueId("Q-APP-FOLLOWUP")
NOT_RECEIVED = UnconfirmedHandoff(
    call_id=CallId("CALL-1"),
    queue=QUEUE,
    reason=HandoffReason.NOT_AUTHORIZED,
    case_type=CaseType.STATUS_FOLLOWUP,
    delivery=Delivery.NOT_RECEIVED,
)
LATER = NOT_RECEIVED.model_copy(
    update={
        "reason": HandoffReason.DEPENDENCY_DOWN,
        "case_type": CaseType.SERVICE_REQUEST,
        "delivery": Delivery.MAY_HAVE_ARRIVED,
    }
)
Make = Callable[[Path], UnconfirmedHandoffs]


def in_files(folder: Path) -> UnconfirmedHandoffs:
    return create_run(folder / "run", INFO).unconfirmed


@pytest.fixture(params=[lambda _: MemoryUnconfirmed(), in_files], ids=["memory", "files"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> UnconfirmedHandoffs:
    make: Make = request.param
    return make(tmp_path)


async def test_unconfirmed_starts_empty(store: UnconfirmedHandoffs) -> None:
    assert await store.all() == ()


async def test_unconfirmed_handoff_is_listed(store: UnconfirmedHandoffs) -> None:
    await store.add(NOT_RECEIVED)

    assert await store.all() == (NOT_RECEIVED,)


async def test_unconfirmed_again_keeps_the_first_reason_and_the_worse_delivery(
    store: UnconfirmedHandoffs,
) -> None:
    await store.add(NOT_RECEIVED)
    await store.add(LATER)

    kept = NOT_RECEIVED.model_copy(update={"delivery": Delivery.MAY_HAVE_ARRIVED})
    assert await store.all() == (kept,)


async def test_unconfirmed_that_may_have_arrived_never_becomes_one_that_did_not(
    store: UnconfirmedHandoffs,
) -> None:
    await store.add(LATER)
    await store.add(NOT_RECEIVED)

    assert await store.all() == (LATER,)


async def test_unconfirmed_is_cleared_for_that_call_and_queue_only(
    store: UnconfirmedHandoffs,
) -> None:
    others = tuple(
        NOT_RECEIVED.model_copy(update=change)
        for change in ({"queue": QueueId("Q-SECOPS")}, {"call_id": CallId("CALL-2")})
    )
    for handoff in (NOT_RECEIVED, *others):
        await store.add(handoff)

    await store.clear(CallId("CALL-1"), QUEUE)

    assert await store.all() == others


async def test_unconfirmed_clearing_what_is_not_listed_changes_nothing(
    store: UnconfirmedHandoffs,
) -> None:
    await store.clear(CallId("CALL-1"), QUEUE)

    assert await store.all() == ()


async def test_unconfirmed_is_still_listed_after_a_crash(tmp_path: Path) -> None:
    await in_files(tmp_path).add(NOT_RECEIVED)

    assert await reopen_run(tmp_path / "run", INFO).unconfirmed.all() == (NOT_RECEIVED,)


async def test_unconfirmed_file_says_why_and_whether_it_may_have_arrived(tmp_path: Path) -> None:
    await in_files(tmp_path).add(NOT_RECEIVED)

    held = json.loads((tmp_path / "run" / "unconfirmed_handoffs.json").read_text("utf-8"))
    assert held == [
        {
            "call_id": "CALL-1",
            "queue": "Q-APP-FOLLOWUP",
            "reason": "not_authorized",
            "case_type": "status_followup",
            "delivery": "not_received",
        }
    ]


async def test_unconfirmed_that_cannot_be_written_is_reported_and_still_known(
    tmp_path: Path,
) -> None:
    store = in_files(tmp_path)
    shutil.rmtree(tmp_path / "run")

    with pytest.raises(StoreUnavailable):
        await store.add(NOT_RECEIVED)

    assert await store.all() == (NOT_RECEIVED,)


def test_unconfirmed_file_that_is_damaged_stops_a_recovery(tmp_path: Path) -> None:
    in_files(tmp_path)
    (tmp_path / "run" / "unconfirmed_handoffs.json").write_text("[{", "utf-8")

    with pytest.raises(RunFolderError):
        reopen_run(tmp_path / "run", INFO)
