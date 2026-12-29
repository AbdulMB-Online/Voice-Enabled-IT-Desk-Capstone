"""Which results of the article steps a caller tried still stand (VOI-23)."""

from collections.abc import Iterable

from deskagent.contracts import ArticleId, Count, InstructStep, ResolutionStep


def last_results(steps: Iterable[ResolutionStep]) -> tuple[ResolutionStep, ...]:
    """The log without any result that a later one for the same step replaced: the caller said that
    it was fixed, and then that it was not. Give it the steps of one need."""
    held = tuple(steps)
    last = {_step_of(step): place for place, step in enumerate(held)}
    return tuple(
        step
        for place, step in enumerate(held)
        if _step_of(step) is None or last[_step_of(step)] == place
    )


def _step_of(step: ResolutionStep) -> tuple[ArticleId, Count] | None:
    detail = step.detail
    return (detail.article_id, detail.step) if isinstance(detail, InstructStep) else None
