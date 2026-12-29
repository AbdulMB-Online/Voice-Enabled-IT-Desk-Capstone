"""Which incident signals look like one fault. Advice for the desk lead only (VOI-25)."""

from collections.abc import Sequence
from datetime import timedelta

from deskagent.contracts import IncidentSignal, PossibleIncident, SignalledCall


def possible_incidents(
    signals: Sequence[IncidentSignal], window: timedelta, minimum: int
) -> tuple[PossibleIncident, ...]:
    """`signals` share a service, a site and a symptom code. A group is a run of calls each
    within the window of the one before it."""
    runs: list[list[IncidentSignal]] = []
    for found in sorted(signals, key=lambda each: (each.started_at, each.call_id)):
        if runs and found.started_at - runs[-1][-1].started_at <= window:
            runs[-1].append(found)
        else:
            runs.append([found])
    return tuple(_suggested(run) for run in runs if len(run) >= minimum and not _all_linked(run))


def _all_linked(run: Sequence[IncidentSignal]) -> bool:
    """Every call already reports to the same record, so there is nothing to tell anyone. An
    incident the desk opens has a new reference, so only a link can be shared."""
    references = {each.reference for each in run}
    return len(references) == 1 and None not in references


def _suggested(run: Sequence[IncidentSignal]) -> PossibleIncident:
    return PossibleIncident(
        service_id=run[0].service_id,
        site_id=run[0].site_id,
        symptom_code=run[0].symptom_code,
        calls=tuple(
            SignalledCall(
                call_id=each.call_id,
                started_at=each.started_at,
                affected_count=each.affected_count,
                reference=each.reference,
            )
            for each in run
        ),
    )
