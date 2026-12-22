import json

import pytest
from pydantic import SecretStr

from deskagent.adapters.redaction import make_redactor

AWKWARD = 'pa"ss\\wörd'


@pytest.mark.parametrize(
    "written",
    [AWKWARD, repr(AWKWARD)[1:-1], json.dumps(AWKWARD)[1:-1]],
    ids=["plain", "repr", "json"],
)
def test_redactor_removes_the_secret_however_it_is_escaped(written: str) -> None:
    redact = make_redactor([SecretStr(AWKWARD)])

    assert redact(f"before {written} after") == "before [redacted] after"


def test_redactor_removes_a_longer_secret_before_one_inside_it() -> None:
    redact = make_redactor([SecretStr("abc"), SecretStr("abc-123")])

    assert redact("key abc-123") == "key [redacted]"


def test_redactor_ignores_an_empty_secret() -> None:
    redact = make_redactor([SecretStr("")])

    assert redact("unchanged") == "unchanged"
