from datetime import date

import pytest

from deskagent.policy.effective import effective_date


def test_effective_date_is_read_from_the_header() -> None:
    header = "# T\nPolicy ID: X.\nEffective 2026-07-01. Applies to everything."

    assert effective_date(header) == date(2026, 7, 1)


def test_effective_date_is_read_when_a_supersession_note_follows() -> None:
    header = "# T\nEffective 2025-03-01. Superseded by Y for calls on or after 2026-07-01."

    assert effective_date(header) == date(2025, 3, 1)


@pytest.mark.parametrize(
    "header",
    [
        "# T\nPolicy ID: X.",
        "# T\nEffective soon.",
        "# T\nEffective 2026-13-45.",
        "# T\nEffective 2026-07-01. Effective 2027-01-01.",
    ],
)
def test_effective_date_unreadable_header_gives_none(header: str) -> None:
    assert effective_date(header) is None
