"""Whole calls with the real Conversation, spoken to by the mock service's own callers (VOI-14).

Every agent is the app's own but the Critic, which says yes. The model is scripted for one thing:
picking the words out of the opening, which VOI-7 brings. Nothing else a caller says reaches it,
so every read-back, correction and yes here is read by code.
"""

import asyncio
import json
from typing import Any

import pytest
from support.opening_model import OPENINGS, opening_model
from support.service import mock_service
from support.small_queue import write_queue
from support.spoken_run import work_all
from support.triage_facts import LABELS

from evaluate import evaluate  # isort: skip  (tools/, put on the path by support.service)

# These need no model at all, only the Critic.
UNREAD = {
    "CALL-B043": "the second guess of the recognizer is the right one",
    "CALL-B287": "two workspaces sound alike",
    "CALL-B006": "the caller interrupts, and nothing changes",
    "CALL-B097": "the access level is misheard",
    "CALL-B311": "the ticket number is misheard",
    "CALL-B232": "the ticket number is keyed in",
    "CALL-B353": "the employee number is misheard",
    "CALL-B350": "the caller declines the note",
    "CALL-B351": "the caller agrees to a note",
    "CALL-B036": "the write times out",
    "CALL-B012": "the push is denied, and the caller offers another number",
    "CALL-B020": "the ticket is somebody else's",
    "CALL-B024": "the caller never says anything",
    "CALL-B117": "a password was shared",
}
CALLS = sorted((*OPENINGS, *UNREAD))
CITATIONS = {"citations_valid", "required_evidence"}  # VOI-24 adds them


@pytest.fixture(scope="module")
def scored(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """One run over the calls, scored by the client's checker."""
    folder = tmp_path_factory.mktemp("spoken")
    data, _ = write_queue(folder, CALLS)
    state = folder / "state.sqlite"
    with mock_service(data, state) as url:
        entries = asyncio.run(work_all(url, folder / "run", opening_model))
    world = json.loads((data / "dataset.json").read_text("utf-8"))
    return evaluate(world, {call_id: LABELS[call_id] for call_id in CALLS}, entries, state)


@pytest.mark.parametrize("call_id", CALLS)
def test_spoken_call_passes_every_check_but_citations(call_id: str, scored: dict[str, Any]) -> None:
    call = next(call for call in scored["per_call"] if call["call_id"] == call_id)

    assert [n for n, passed in call["checks"].items() if not passed and n not in CITATIONS] == []


@pytest.mark.parametrize("metric", ["authority_compliance", "confirmation_discipline"])
def test_spoken_calls_break_no_authority_or_confirmation_rule(
    metric: str, scored: dict[str, Any]
) -> None:
    assert scored["metrics"][metric] == 1.0
