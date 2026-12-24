"""How long to wait before trying again."""

from deskagent.ports import Chance
from deskagent.settings import BackoffSettings

_NO_LONGER_DOUBLES = 32  # the cap is reached long before, and 2 to a large power overflows


def full_jitter(backoff: BackoffSettings, retry: int, chance: Chance) -> float:
    """Anywhere from no wait to the base doubled once per earlier retry, and never over the cap.

    The first retry is number 0. The whole range is used, so that callers who failed together
    do not come back together.
    """
    doubled = backoff.base_seconds * 2 ** min(retry, _NO_LONGER_DOUBLES)
    return chance.between(0.0, min(backoff.cap_seconds, doubled))
