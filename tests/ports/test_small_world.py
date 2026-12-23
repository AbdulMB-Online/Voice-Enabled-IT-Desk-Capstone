"""The contract-test world must stay servable by the mock service, for VOI-27."""

import json
import sys
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from support.world import small_dataset

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from runtime import create_server


@pytest.fixture
def base_url(tmp_path: Path) -> Iterator[str]:
    (tmp_path / "dataset.json").write_text(json.dumps(small_dataset()), encoding="utf-8")
    server = create_server(tmp_path, tmp_path / "state.sqlite", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join()


def test_mock_service_serves_the_contract_test_world(base_url: str) -> None:
    with urllib.request.urlopen(f"{base_url}/v1/resources/RES-1", timeout=10) as reply:
        record = json.load(reply)

    assert record == small_dataset()["resources"]["RES-1"]


def post(url: str, body: dict[str, object]) -> int:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    with urllib.request.urlopen(request, timeout=10) as reply:
        return reply.status


@pytest.mark.parametrize(
    "turn",
    [
        {"act": "ask", "slot": "resource"},
        {"act": "confirm", "slot": "resource", "value": "RES-1"},
        {"act": "confirm", "slot": "action", "value": {"action": "add_note", "target": "IT-1001"}},
        {"act": "offer_channel", "channel": "keypad", "slot": "employee_id"},
        {"act": "instruct", "article_id": "KB-1", "step": 1},
        {"act": "inform"},
        {"act": "hold"},
        {"act": "close"},
    ],
    ids=["ask", "confirm", "confirm action", "offer", "instruct", "inform", "hold", "close"],
)
def test_mock_service_can_answer_every_kind_of_turn(base_url: str, turn: dict[str, object]) -> None:
    post(f"{base_url}/v1/calls/CALL-APP/start", {"start": True})

    assert post(f"{base_url}/v1/calls/CALL-APP/turns", {**turn, "say": "Testing."}) == 200
