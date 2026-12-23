"""What the caller did, once credentials are removed. Agents see this, never CallerEvent."""

from typing import Annotated, Literal

from pydantic import Field, NaiveDatetime, Tag

from deskagent.contracts.base import Contract, Count, RedactedText, discriminate
from deskagent.contracts.enums import Channel, Slot
from deskagent.contracts.events import HangupEvent, NoInputEvent
from deskagent.contracts.ids import CallId, EmployeeId


class HeardText(Contract):
    text: Annotated[RedactedText, Field(min_length=0)]
    confidence: float = Field(ge=0, le=1)


class HeardSpeech(Contract):
    type: Literal["speech"] = "speech"
    barge_in: bool
    nbest: tuple[HeardText, ...] = Field(min_length=1)


class HeardKeypad(Contract):
    type: Literal["dtmf"] = "dtmf"
    slot: Slot
    digits: Annotated[RedactedText, Field(min_length=0)]


HeardEvent = Annotated[
    Annotated[HeardSpeech, Tag("speech")]
    | Annotated[NoInputEvent, Tag("no_input")]
    | Annotated[HeardKeypad, Tag("dtmf")]
    | Annotated[HangupEvent, Tag("hangup")],
    discriminate("type"),
]


class HeardReply(Contract):
    """The turn number is the one a Confirmation of this question must carry."""

    turn: Count
    events: tuple[HeardEvent, ...]


class CallOpening(Contract):
    call_id: CallId
    started_at: NaiveDatetime
    channel: Channel
    signed_in: EmployeeId | None = None
    events: tuple[HeardEvent, ...]
