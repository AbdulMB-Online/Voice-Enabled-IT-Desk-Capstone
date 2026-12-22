"""The base every contract shares, and the constrained text types."""

from collections.abc import Mapping
from typing import Annotated, Any, NewType

from pydantic import BaseModel, ConfigDict, Discriminator, Field


class Contract(BaseModel):
    """Frozen, rejects unknown fields and empty text, and never echoes input in errors.

    An adapter that reads a service response passes extra="ignore" when it builds one.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", str_min_length=1, hide_input_in_errors=True
    )


# Text that has been through the secret filter. Caller text is SecretStr until then.
RedactedText = NewType("RedactedText", str)

# Text that may be empty, for the fields the output contract fills with "".
Blank = Annotated[str, Field(min_length=0)]
# An identifier or code: no spaces, so it cannot carry a sentence.
Token = Annotated[str, Field(pattern=r"^\S+$")]
ClockTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Count = Annotated[int, Field(ge=1)]


def discriminate(field: str) -> Discriminator:
    """Picks a union member by one field. Each member is annotated with its Tag.

    Pydantic's own discriminator repeats an unknown value in the error message, even with
    input hidden, so this one reports a fixed message instead.
    """

    def tag(value: Any) -> str | None:
        found = value.get(field) if isinstance(value, Mapping) else getattr(value, field, None)
        return found if isinstance(found, str) else None

    return Discriminator(
        tag, custom_error_type="unknown_tag", custom_error_message=f"not a known {field}"
    )
