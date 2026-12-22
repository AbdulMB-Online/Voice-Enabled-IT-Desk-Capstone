"""What the agent says and does in one turn, in the shape the service accepts."""

from collections.abc import Mapping
from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Discriminator, Tag, TypeAdapter, field_validator, model_validator

from deskagent.contracts.base import Contract, Count, Token
from deskagent.contracts.enums import ConfirmAction, Slot
from deskagent.contracts.ids import ArticleId

# DESK-VOICE-2026 section 1: keep each prompt under 40 words.
WORD_LIMIT = 40
KEYPAD_SLOTS = frozenset({Slot.EMPLOYEE_ID, Slot.TICKET_REF})


class _Turn(Contract):
    say: str

    @field_validator("say")
    @classmethod
    def _short_enough(cls, say: str) -> str:
        if not 0 < len(say.split()) < WORD_LIMIT:
            raise ValueError(f"a prompt has between 1 and {WORD_LIMIT - 1} words")
        return say


class AskTurn(_Turn):
    act: Literal["ask"] = "ask"
    slot: Slot


class ConfirmDetailTurn(_Turn):
    act: Literal["confirm"] = "confirm"
    slot: Slot
    value: str


class ActionTarget(Contract):
    action: ConfirmAction
    target: Token


class ConfirmActionTurn(_Turn):
    act: Literal["confirm"] = "confirm"
    slot: Literal["action"] = "action"
    value: ActionTarget


class OfferChannelTurn(_Turn):
    act: Literal["offer_channel"] = "offer_channel"
    channel: Literal["keypad", "app"]
    slot: Slot | None = None

    @model_validator(mode="after")
    def _keypad_takes_a_number(self) -> Self:
        if self.channel == "keypad" and self.slot not in KEYPAD_SLOTS:
            raise ValueError("the keypad is only for the employee number or a ticket reference")
        return self


class InstructTurn(_Turn):
    act: Literal["instruct"] = "instruct"
    article_id: ArticleId
    step: Count


class InformTurn(_Turn):
    act: Literal["inform"] = "inform"


class HoldTurn(_Turn):
    act: Literal["hold"] = "hold"


class CloseTurn(_Turn):
    act: Literal["close"] = "close"


def _turn_tag(turn: Any) -> str:
    """Two turns share the act "confirm", so the slot tells them apart."""

    def field(name: str) -> Any:
        return turn.get(name) if isinstance(turn, Mapping) else getattr(turn, name, None)

    if field("act") == "confirm" and field("slot") == "action":
        return "confirm_action"
    return str(field("act"))


AgentTurn = Annotated[
    Annotated[AskTurn, Tag("ask")]
    | Annotated[ConfirmDetailTurn, Tag("confirm")]
    | Annotated[ConfirmActionTurn, Tag("confirm_action")]
    | Annotated[OfferChannelTurn, Tag("offer_channel")]
    | Annotated[InstructTurn, Tag("instruct")]
    | Annotated[InformTurn, Tag("inform")]
    | Annotated[HoldTurn, Tag("hold")]
    | Annotated[CloseTurn, Tag("close")],
    Discriminator(
        _turn_tag, custom_error_type="unknown_turn", custom_error_message="not a known turn"
    ),
]
AGENT_TURN: TypeAdapter[AgentTurn] = TypeAdapter(
    AgentTurn, config=ConfigDict(hide_input_in_errors=True)
)
