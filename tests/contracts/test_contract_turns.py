from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import (
    AGENT_TURN,
    AskTurn,
    CloseTurn,
    ConfirmActionTurn,
    ConfirmDetailTurn,
    HoldTurn,
    InformTurn,
    InstructTurn,
    OfferChannelTurn,
)


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        ({"act": "ask", "slot": "resource"}, AskTurn),
        ({"act": "confirm", "slot": "resource", "value": "RES-451"}, ConfirmDetailTurn),
        (
            {
                "act": "confirm",
                "slot": "action",
                "value": {"action": "create_ticket", "target": "RES-451"},
            },
            ConfirmActionTurn,
        ),
        ({"act": "offer_channel", "channel": "keypad", "slot": "employee_id"}, OfferChannelTurn),
        ({"act": "instruct", "article_id": "KB-1", "step": 1}, InstructTurn),
        ({"act": "inform"}, InformTurn),
        ({"act": "hold"}, HoldTurn),
        ({"act": "close"}, CloseTurn),
    ],
    ids=["ask", "detail", "action", "channel", "instruct", "inform", "hold", "close"],
)
def test_agent_turn_reads_every_act_the_service_accepts(data: dict[str, Any], kind: type) -> None:
    assert type(AGENT_TURN.validate_python({**data, "say": "One moment."})) is kind


@pytest.mark.parametrize("say", ["", "word " * 40])
def test_agent_turn_prompt_must_have_one_to_39_words(say: str) -> None:
    with pytest.raises(ValidationError):
        InformTurn(say=say)


def test_agent_turn_prompt_of_39_words_is_accepted() -> None:
    assert len(InformTurn(say="word " * 39).say.split()) == 39


def test_offer_channel_keypad_only_takes_numbers_we_can_key() -> None:
    with pytest.raises(ValidationError, match="keypad"):
        OfferChannelTurn.model_validate(
            {"act": "offer_channel", "say": "Key it in.", "channel": "keypad", "slot": "resource"}
        )
