"""Removes known secret values from text. An adapter, because it has to unwrap them."""

import json
from collections.abc import Callable, Iterable

from pydantic import SecretStr

REDACTED = "[redacted]"


def make_redactor(secrets: Iterable[SecretStr]) -> Callable[[str], str]:
    forms: set[str] = set()
    for secret in secrets:
        value = secret.get_secret_value()
        if value:
            # The same value as it looks in a repr or a JSON body inside an error message.
            forms |= {
                value,
                repr(value)[1:-1],
                json.dumps(value)[1:-1],
                json.dumps(value, ensure_ascii=False)[1:-1],
            }
    longest_first = sorted(forms, key=len, reverse=True)

    def redact(text: str) -> str:
        for form in longest_first:
            text = text.replace(form, REDACTED)
        return text

    return redact
