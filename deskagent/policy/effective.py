"""When a policy takes effect, as its own header says."""

import re
from datetime import date

_EFFECTIVE = re.compile(r"\bEffective (\d{4}-\d{2}-\d{2})\b")


def effective_date(header: str) -> date | None:
    """The one date after "Effective" in the header, or None if there is not exactly one."""
    found = _EFFECTIVE.findall(header)
    if len(found) != 1:
        return None
    try:
        return date.fromisoformat(found[0])
    except ValueError:
        return None
