"""The pause before the one counted resend of a push, a write or a handoff."""

import pytest
from support.timing import ManualTimer, ScriptedChance

from deskagent.resilience.resend import ResendWait
from deskagent.settings import BackoffSettings

BACKOFF = BackoffSettings(base_seconds=0.25, cap_seconds=2)


async def waited(share: float) -> list[float]:
    timer = ManualTimer()
    await ResendWait(BACKOFF, timer, ScriptedChance(share)).wait()
    return timer.waits


@pytest.mark.parametrize(("share", "seconds"), [(1.0, 0.25), (0.4, 0.1), (0.0, 0.0)])
async def test_resend_wait_is_anywhere_up_to_the_base(share: float, seconds: float) -> None:
    assert await waited(share) == [pytest.approx(seconds)]
