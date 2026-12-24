"""What the model is asked to do with a caller's speech: copy out words, and nothing else.

It never returns an ID or a decision. Whatever it returns is checked against what was said.
"""

from typing import Annotated

from pydantic import Field

from deskagent.contracts import Contract, HeardText, Slot

PROMPT = "read_caller"
_MOST_NEEDS = 5

Words = Annotated[str, Field(min_length=0)]


class ReadCaller(Contract):
    asked: Slot | None  # the detail we asked for, or None for the opening
    guesses: tuple[HeardText, ...]


class NeedWords(Contract):
    """The caller's words about one need. Each detail is named after its slot."""

    statement: Words
    resource: Words | None = None
    access_level: Words | None = None
    service: Words | None = None
    symptom: Words | None = None
    scope: Words | None = None
    worked_before: Words | None = None
    deadline: Words | None = None
    ticket_ref: Words | None = None
    principal: Words | None = None

    def details(self) -> tuple[tuple[Slot, str], ...]:
        named = ((name, getattr(self, name)) for name in type(self).model_fields)
        return tuple((Slot(name), said) for name, said in named if name != "statement" and said)


class CallerWords(Contract):
    needs: tuple[NeedWords, ...] = Field(default=(), max_length=_MOST_NEEDS)
    employee_id: Words | None = None
    location: Words | None = None

    def details(self) -> tuple[tuple[Slot, str], ...]:
        """The details that belong to the call rather than to one need."""
        named = ((Slot.EMPLOYEE_ID, self.employee_id), (Slot.LOCATION, self.location))
        return tuple((slot, said) for slot, said in named if said)
