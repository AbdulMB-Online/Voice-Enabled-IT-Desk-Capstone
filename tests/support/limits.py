"""The limits tests run with. Small, so a test can reach them."""

from deskagent.settings import CallSettings


def limits(**changes: int | bool) -> CallSettings:
    return CallSettings.model_validate(
        {
            "at_once": 4,
            "tries_per_detail": 3,
            "turns": 30,
            "turns_to_finish": 3,
            "steps": 60,
            "rounds_without_progress": 3,
            "quote_seconds": 1,
            "model_summary": False,
            "offer_deadline": False,
            **changes,
        }
    )
