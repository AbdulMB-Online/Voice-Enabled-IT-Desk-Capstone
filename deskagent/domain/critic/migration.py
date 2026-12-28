"""DESK-ACCESS-2026 section 4: a loss in a migration wave is reported for one person.

The Critic's own reading of which wave an incident covers. It takes only a plain list of
numbers. Any other wording could widen or narrow the list, so it counts as unreadable.
"""

import re
from dataclasses import dataclass

from deskagent.contracts import (
    CriticCode,
    EmployeeNumber,
    Entitlement,
    Incident,
    Need,
    ReportAction,
)
from deskagent.domain.critic.access import PastAccess, past_access
from deskagent.domain.critic.case import agreed, failed
from deskagent.domain.critic.config import CriticConfig

_WAVE = re.compile(r"(?i)\bwaves?\b")
# "7", "2 and 12" or "2, 5 and 12", then punctuation or the end of the text.
_LIST = re.compile(r"\s+(\d+(?:(?:\s*,\s*|\s+and\s+)\d+)*)(?=\s*(?:[.,:;\u2013\u2014-]|$))")
# Once the lists are taken out, any of these may still change which waves are meant.
_UNSURE = re.compile(
    r"(?i)\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth"
    r"|(?:thir|four|fif|six|seven|eight|nine)teen(?:th)?"
    r"|(?:twen|thir|for|fif|six|seven|eigh|nine)(?:ty|tieth)"
    r"|except|excluding|not|onwards?|upwards?|later|earlier|above|below)\b"
)


@dataclass(frozen=True)
class LostReportRecords:
    caller_number: EmployeeNumber
    entitlements: tuple[Entitlement, ...]  # the caller's own
    migration_wave: int  # that of the lost workspace
    open_incidents: tuple[Incident, ...]  # on the parts its service depends on


def waves_in(text: str) -> frozenset[int] | None:
    """The waves a text names, none when it speaks of no wave, or None when it cannot be read."""
    waves: set[int] = set()
    rest: list[str] = []
    end = 0
    for mention in _WAVE.finditer(text):
        listed = _LIST.match(text, mention.end())
        if listed is None:
            return None
        waves.update(int(number) for number in re.findall(r"\d+", listed[1]))
        rest.append(text[end : mention.start()])
        end = listed.end()
    if end and _UNSURE.search(" ".join((*rest, text[end:]))):
        return None
    return frozenset(waves)


def check_lost_report(
    action: ReportAction, need: Need, records: LostReportRecords, config: CriticConfig
) -> tuple[CriticCode, ...]:
    """The loss is one the policy reports, and exactly one open incident covers its wave."""
    resource = agreed(need.resource)
    past = past_access(records.entitlements, resource or "", config)
    mine = need.principal is None or agreed(need.principal) == records.caller_number
    return failed(
        (resource is not None, CriticCode.MISSING_EVIDENCE),
        (mine and past in (PastAccess.LOST, PastAccess.CANNOT_SAY), CriticCode.POLICY_MISMATCH),
        (past is not PastAccess.CANNOT_SAY, CriticCode.MISSING_EVIDENCE),
        (action.site_id is None, CriticCode.WRONG_FIELDS),
    ) or _check_incident(action, records)


def _check_incident(action: ReportAction, records: LostReportRecords) -> tuple[CriticCode, ...]:
    read = [(found, _waves_of(found)) for found in records.open_incidents]
    covering = [f for f, waves in read if waves is not None and records.migration_wave in waves]
    readable = all(waves is not None for _, waves in read)
    return failed(
        (readable and len(covering) <= 1, CriticCode.MISSING_EVIDENCE),
    ) or failed(
        (any(f.incident_ref == action.incident_ref for f in covering), CriticCode.WRONG_TARGET),
    )


def _waves_of(incident: Incident) -> frozenset[int] | None:
    return waves_in(f"{incident.title}. {incident.summary}")
