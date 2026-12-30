"""The list of incident emails, which outlives a crash (VOI-17)."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from support.notices import WAITING
from support.stores import INFO

from deskagent.adapters.files import create_run, reopen_run
from deskagent.adapters.memory import MemoryOutbox
from deskagent.contracts import IncidentRef
from deskagent.ports import EmailState, Outbox, RunFolderError, StoreUnavailable

Make = Callable[[Path], Outbox]
SENT = WAITING.model_copy(update={"state": EmailState.SENT})


def in_files(folder: Path) -> Outbox:
    return create_run(folder / "run", INFO).outbox


@pytest.fixture(params=[lambda _: MemoryOutbox(), in_files], ids=["memory", "files"])
def outbox(request: pytest.FixtureRequest, tmp_path: Path) -> Outbox:
    make: Make = request.param
    return make(tmp_path)


async def test_outbox_starts_empty(outbox: Outbox) -> None:
    assert await outbox.all() == ()


async def test_outbox_lists_an_email_that_was_added(outbox: Outbox) -> None:
    await outbox.add(WAITING)

    assert await outbox.all() == (WAITING,)


async def test_outbox_keeps_what_became_of_an_email_when_it_is_added_again(
    outbox: Outbox,
) -> None:
    await outbox.add(SENT)
    await outbox.add(WAITING)

    assert await outbox.all() == (SENT,)


async def test_outbox_update_changes_only_that_incidents_email(outbox: Outbox) -> None:
    incident = WAITING.incident.model_copy(update={"reference": IncidentRef("INC-9002")})
    other = WAITING.model_copy(update={"incident": incident})
    await outbox.add(WAITING)
    await outbox.add(other)

    await outbox.update(SENT)

    assert await outbox.all() == (SENT, other)


async def test_outbox_is_still_there_after_a_crash(tmp_path: Path) -> None:
    outbox = in_files(tmp_path)
    await outbox.add(WAITING)
    await outbox.update(SENT)

    assert await reopen_run(tmp_path / "run", INFO).outbox.all() == (SENT,)


async def test_outbox_that_cannot_be_written_says_so_and_still_knows_the_email(
    tmp_path: Path,
) -> None:
    outbox = in_files(tmp_path)
    shutil.rmtree(tmp_path / "run")

    with pytest.raises(StoreUnavailable):
        await outbox.add(WAITING)

    assert await outbox.all() == (WAITING,)


def test_outbox_file_that_is_damaged_stops_a_recovery(tmp_path: Path) -> None:
    in_files(tmp_path)
    (tmp_path / "run" / "incident_emails.json").write_text("[{", "utf-8")

    with pytest.raises(RunFolderError):
        reopen_run(tmp_path / "run", INFO)


async def test_outbox_file_holds_ids_and_numbers_only(tmp_path: Path) -> None:
    await in_files(tmp_path).add(WAITING)

    held = json.loads((tmp_path / "run" / "incident_emails.json").read_text("utf-8"))
    assert held == [
        {
            "incident": {
                "call_id": "CALL-1",
                "reference": "INC-9001",
                "service_id": "SVC-1",
                "site_id": "SITE-1",
                "affected_count": 12,
                "reported_at": "2026-09-03T13:04:00",
            },
            "state": "waiting",
            "real": False,
            "tried_at": None,
            "banner_shown": False,
            "texted": False,
        }
    ]
