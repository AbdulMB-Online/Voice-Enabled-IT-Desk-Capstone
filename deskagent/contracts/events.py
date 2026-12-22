"""What the caller does, as the service sends it."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, SecretStr, Tag, TypeAdapter

from deskagent.contracts.base import Contract, discriminate
from deskagent.contracts.enums import Slot


class Hypothesis(Contract):
    text: SecretStr
    confidence: float = Field(ge=0, le=1)


class SpeechEvent(Contract):
    type: Literal["speech"] = "speech"
    barge_in: bool
    nbest: tuple[Hypothesis, ...] = Field(min_length=1)


class NoInputEvent(Contract):
    type: Literal["no_input"] = "no_input"


class KeypadEvent(Contract):
    type: Literal["dtmf"] = "dtmf"
    slot: Slot
    digits: SecretStr


class HangupEvent(Contract):
    type: Literal["hangup"] = "hangup"


CallerEvent = Annotated[
    Annotated[SpeechEvent, Tag("speech")]
    | Annotated[NoInputEvent, Tag("no_input")]
    | Annotated[KeypadEvent, Tag("dtmf")]
    | Annotated[HangupEvent, Tag("hangup")],
    discriminate("type"),
]
CALLER_EVENT: TypeAdapter[CallerEvent] = TypeAdapter(
    CallerEvent, config=ConfigDict(hide_input_in_errors=True)
)
