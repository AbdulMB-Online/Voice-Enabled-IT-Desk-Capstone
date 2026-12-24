"""The limits tests run with. Small, so a test can reach them."""

from deskagent.agents.identity import Pauses
from deskagent.settings import CallSettings, IdentitySettings

IDENTITY = IdentitySettings(
    retry_wait_seconds=0, tries_when_unreachable=3, unreachable_wait_seconds=0
)


async def _no_wait(seconds: float) -> None:
    """In place of a real wait."""


NO_PAUSES = Pauses(exactly=_no_wait, up_to=_no_wait)


def limits(**changes: int) -> CallSettings:
    return CallSettings.model_validate(
        {
            "at_once": 4,
            "tries_per_detail": 3,
            "turns": 30,
            "turns_to_finish": 3,
            "steps": 60,
            "rounds_without_progress": 3,
            **changes,
        }
    )
