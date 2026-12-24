from pathlib import Path

import pytest
from support.stores import FileJournalHarness, MemoryHarness, StoreHarness

from deskagent.contracts import CallId, JournalEntry, JournalState, WriteKind
from deskagent.ports import StoreConflict, StoreUnavailable

CALL = CallId("CALL-1")


@pytest.fixture(params=["memory", "files"])
def stores(request: pytest.FixtureRequest, tmp_path: Path) -> StoreHarness:
    """The run folder keeps a journal of its own, so a crash cannot lose it."""
    return MemoryHarness() if request.param == "memory" else FileJournalHarness(tmp_path)


PENDING = JournalEntry(call_id=CALL, key="key-1", kind=WriteKind.TICKET, target="RES-1")

COMMITTED, UNKNOWN, NOT_RECORDED = (
    JournalState.COMMITTED,
    JournalState.UNKNOWN,
    JournalState.NOT_RECORDED,
)


async def begin(stores: StoreHarness) -> None:
    await stores.ports.journal.begin(CALL, "key-1", WriteKind.TICKET, "RES-1")


async def settle(stores: StoreHarness, state: JournalState, reference: str = "IT-1") -> None:
    given = reference if state is COMMITTED else None
    await stores.ports.journal.settle(CALL, "key-1", state, given)


async def test_journal_holds_a_write_before_it_is_sent(stores: StoreHarness) -> None:
    await begin(stores)

    assert await stores.ports.journal.entries(CALL) == (PENDING,)


async def test_journal_keeps_the_reference_of_a_committed_write(stores: StoreHarness) -> None:
    await begin(stores)

    await settle(stores, COMMITTED)

    assert await stores.ports.journal.entries(CALL) == (
        PENDING.model_copy(update={"state": COMMITTED, "reference": "IT-1"}),
    )


@pytest.mark.parametrize("settled", [None, COMMITTED, UNKNOWN])
async def test_journal_refuses_to_begin_a_write_that_may_have_landed(
    stores: StoreHarness, settled: JournalState | None
) -> None:
    await begin(stores)
    if settled is not None:
        await settle(stores, settled)

    with pytest.raises(StoreConflict):
        await begin(stores)


async def test_journal_lets_a_write_begin_again_once_proved_not_recorded(
    stores: StoreHarness,
) -> None:
    await begin(stores)
    await settle(stores, UNKNOWN)
    await settle(stores, NOT_RECORDED)

    await begin(stores)

    assert await stores.ports.journal.entries(CALL) == (PENDING,)


async def test_journal_settles_an_unknown_write_once_it_is_found(stores: StoreHarness) -> None:
    await begin(stores)
    await settle(stores, UNKNOWN)

    await settle(stores, COMMITTED)

    assert [entry.state for entry in await stores.ports.journal.entries(CALL)] == [COMMITTED]


@pytest.mark.parametrize("state", [UNKNOWN, NOT_RECORDED, JournalState.PENDING])
async def test_journal_never_takes_back_a_committed_write(
    stores: StoreHarness, state: JournalState
) -> None:
    await begin(stores)
    await settle(stores, COMMITTED)

    with pytest.raises(StoreConflict):
        await settle(stores, state)


async def test_journal_refuses_a_second_reference_for_one_write(stores: StoreHarness) -> None:
    await begin(stores)
    await settle(stores, COMMITTED)

    with pytest.raises(StoreConflict):
        await settle(stores, COMMITTED, "IT-2")


async def test_journal_accepts_the_same_result_twice(stores: StoreHarness) -> None:
    await begin(stores)
    await settle(stores, COMMITTED)

    await settle(stores, COMMITTED)

    assert len(await stores.ports.journal.entries(CALL)) == 1


async def test_journal_refuses_to_settle_a_write_that_never_began(stores: StoreHarness) -> None:
    with pytest.raises(StoreConflict):
        await settle(stores, COMMITTED)


async def test_journal_keeps_two_calls_apart(stores: StoreHarness) -> None:
    await begin(stores)

    await stores.ports.journal.begin(CallId("CALL-2"), "key-1", WriteKind.TICKET, "RES-1")

    assert await stores.ports.journal.entries(CALL) == (PENDING,)


async def test_journal_that_is_down_raises_store_unavailable(stores: StoreHarness) -> None:
    stores.go_down()

    with pytest.raises(StoreUnavailable):
        await begin(stores)
