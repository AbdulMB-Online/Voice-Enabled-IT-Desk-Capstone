"""Loads what the desk says, and refuses a file that would say something wrong."""

import json
from collections.abc import Mapping
from pathlib import Path
from string import Formatter
from typing import Annotated, Self

from pydantic import AfterValidator, ConfigDict, ValidationError, field_validator, model_validator

from deskagent.contracts import Contract, Slot
from deskagent.contracts.turns import KEYPAD_SLOTS, WORD_LIMIT
from deskagent.domain.conversation.spoken import people, twelve_hour

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "config" / "spoken.json"


LONGEST_NAME = 5
_WORDS_IN = {
    **dict.fromkeys(("value", "target", "site", "owner", "service"), LONGEST_NAME),
    "step": 20,  # a longer one may still fit, which is checked when it is about to be said
    "people": len(people(2).split()),
    "time": len(twelve_hour("16:30").split()),
    "level": 2,
}


class SpokenConfigError(Exception):
    """The file cannot be used. The message never echoes the file."""


def _without_digits(text: str) -> str:
    if any(character.isdigit() for character in text):
        raise ValueError("a prompt has a number of its own")
    return text


def _longest(text: str) -> int:
    """How many words it can have. No record has a name of more than LONGEST_NAME words."""
    words = 0
    for piece in text.split():
        words += next((n for blank, n in _WORDS_IN.items() if f"{{{blank}}}" in piece), 1)
    return words


def _with_blanks(*names: str) -> AfterValidator:
    """The text has exactly these blanks, each written as {name}."""

    def check(text: str) -> str:
        found = [name for _, name, _, _ in Formatter().parse(text) if name is not None]
        if sorted(found) != sorted(names):
            raise ValueError("a prompt has the wrong blanks")
        return text

    return AfterValidator(check)


Text = Annotated[str, AfterValidator(_without_digits)]
Prompt = Annotated[Text, _with_blanks()]
AboutValue = Annotated[Text, _with_blanks("value")]
AboutReference = Annotated[Text, _with_blanks("reference")]
# Used as the caller put them, or not Conversation's to look up.
NOT_READ_BACK = frozenset({Slot.SYMPTOM, Slot.WORKED_BEFORE, Slot.DEVICE})


class Writes(Contract):
    """The ones ending in _by are for when the caller gave a deadline."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    note: Annotated[Text, _with_blanks("target")]
    note_by: Annotated[Text, _with_blanks("target", "time")]
    request: Annotated[Text, _with_blanks("target", "level")]
    request_by: Annotated[Text, _with_blanks("target", "level", "time")]
    ticket: Annotated[Text, _with_blanks("target")]
    ticket_by: Annotated[Text, _with_blanks("target", "time")]
    solved: Annotated[Text, _with_blanks("target")]
    incident: Annotated[Text, _with_blanks("target", "site", "people")]
    report: Annotated[Text, _with_blanks("target", "people")]
    report_by: Annotated[Text, _with_blanks("target", "people", "time")]


class Steps(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    give: Annotated[Text, _with_blanks("step", "service")]
    check: Annotated[Text, _with_blanks("service")]  # when the answer said nothing about it


class Endings(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    resolved_self_help: Prompt
    link_incident: AboutReference
    open_incident: AboutReference
    new_request: AboutReference
    update_existing: AboutReference
    route_specialist: AboutReference


class Live(Contract):
    """Said only on a live call, and by the voice line rather than by an agent (VOI-12)."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    greeting: Prompt
    holding: Prompt
    still_holding: Prompt
    speech_lost: Prompt  # the words of the saved clip


class Spoken(Contract):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    ask: Mapping[Slot, Prompt]
    read_back: Mapping[Slot, AboutValue]
    not_caught: Prompt
    roughly: Prompt  # for a head count the caller cannot give exactly
    yes_or_no: Prompt
    did_you_mean: AboutValue
    push_follows: AboutValue  # in place of the read-back of an employee number, on the phone
    keypad: Mapping[Slot, Prompt]
    app_offer: Prompt  # after two silences in a row
    step: Steps
    write: Writes
    unknown_owner: Prompt
    goodbye: Prompt
    ending: Endings  # one for each outcome that is not a handoff or a status
    nothing_changed: Prompt
    passed_on: Prompt
    ticket_refused: Prompt  # in its place. The same words when there is no such ticket
    passed_to_security: Prompt
    not_passed_on: Prompt
    next_owner: Annotated[Text, _with_blanks("owner")]
    ticket_status: Mapping[str, Annotated[Text, _with_blanks("ticket", "owner")]]
    live: Live

    @model_validator(mode="after")
    def _short_enough(self) -> Self:
        """Counted with the longest names, and with what may be said before each."""
        writes = [getattr(self.write, name) for name in Writes.model_fields]
        endings = [getattr(self.ending, name) for name in Endings.model_fields]
        after = {
            self.not_caught: self.ask.values(),
            self.yes_or_no: [*self.read_back.values(), self.push_follows, *writes],
            self.passed_on: endings,
            self.next_owner: endings,
            "": [
                self.did_you_mean,
                self.app_offer,
                self.roughly,
                self.ticket_refused,
                *self.keypad.values(),
                self.step.give,
                self.step.check,
                *self.ticket_status.values(),
            ],
        }
        for before, texts in after.items():
            if any(_longest(before) + _longest(text) >= WORD_LIMIT for text in texts):
                raise ValueError("a prompt can be too long")
        return self

    @field_validator("ask")
    @classmethod
    def _every_detail(cls, prompts: Mapping[Slot, str]) -> Mapping[Slot, str]:
        if set(prompts) != set(Slot):
            raise ValueError("a detail has no prompt")
        return prompts

    @field_validator("ticket_status")
    @classmethod
    def _any_state(cls, prompts: Mapping[str, str]) -> Mapping[str, str]:
        if "other" not in prompts:
            raise ValueError("a state we do not know has no words")
        return prompts

    @field_validator("keypad")
    @classmethod
    def _every_number(cls, prompts: Mapping[Slot, Prompt]) -> Mapping[Slot, Prompt]:
        if set(prompts) != KEYPAD_SLOTS:
            raise ValueError("a number has no keypad prompt")
        return prompts

    @field_validator("read_back")
    @classmethod
    def _every_detail_that_is_read_back(
        cls, prompts: Mapping[Slot, AboutValue]
    ) -> Mapping[Slot, AboutValue]:
        if set(prompts) != set(Slot) - NOT_READ_BACK:
            raise ValueError("a detail has no read-back")
        return prompts


def load_spoken(path: Path = DEFAULT_FILE) -> Spoken:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise SpokenConfigError("the spoken config file cannot be read") from None
    try:
        return Spoken.model_validate(content)
    except ValidationError:
        raise SpokenConfigError("the spoken config file does not fit its schema") from None
