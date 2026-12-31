"""DESK-TRIAGE-2026 sections 2 to 6: shared problems, and one only the caller has."""

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

from deskagent.contracts import (
    Article,
    ArticleId,
    ArticleStatus,
    AttemptResult,
    CallFacts,
    ComponentId,
    CriticCode,
    Device,
    Incident,
    IncidentAction,
    IncidentSummary,
    InstructStep,
    Need,
    ReportAction,
    ResolutionStep,
    Service,
    SiteId,
    Ticket,
    TicketAction,
    TicketState,
    TicketType,
)
from deskagent.domain.call.tried import last_results
from deskagent.domain.critic.case import agreed, failed, read_back
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.critic.laptop import laptop_named

IncidentT = TypeVar("IncidentT", bound=IncidentSummary)

_APPLIES = re.compile(r"(?im)^applies to:(.*)$")
_ALL_LAPTOPS = "all laptops."
# "laptops on the Harbor image, models Vale 14 and Vale 15 only." Either condition may be missing.
# An image is also called a build, and a laptop is "still on" it or has "already moved to" it.
_CONDITIONS = re.compile(
    r"(?i)(?:all )?laptops"
    r"(?: (?:on|still on|already on|moved to|already moved to) the (?P<image>\w+) (?:image|build))?"
    r"(?:, models? (?P<models>.+?)(?: only)?)?\."
)
_BETWEEN_MODELS = re.compile(r", (?:and |or )?| and | or ")
# Every word starts with a capital or a digit, so "newer than Vale 13" is not taken for a model.
_MODEL = re.compile(r"[A-Z][\w-]*(?: [A-Z0-9][\w-]*)*")


@dataclass(frozen=True)
class ProblemRecords:
    service: Service
    article: Article | None
    devices: tuple[Device, ...]  # the requester's own
    tickets: tuple[Ticket, ...]  # the requester's own
    said: str | None = None  # the caller's words for their laptop, when nothing else names it


def open_on(
    incidents: Iterable[IncidentT],
    components: Collection[ComponentId],
    at: datetime,
    site: str | None = None,
) -> tuple[IncidentT, ...]:
    """Open when the call started, on a part the service depends on, and at the site if given."""
    return tuple(
        found
        for found in incidents
        if found.component_id in components
        and (site is None or site in found.sites)
        and _open_at(found, at)
    )


def check_new_incident(
    action: IncidentAction, need: Need, facts: CallFacts, opened_here: Sequence[Incident]
) -> tuple[CriticCode, ...]:
    """`opened_here` are incidents the desk opened, which name a service and no component."""
    duplicate = any(
        held.service_id == action.service_id
        and action.site_id in held.sites
        and _open_at(held, facts.started_at)
        for held in opened_here
    )
    return failed(
        (agreed(need.service) == action.service_id, CriticCode.WRONG_TARGET),
        (_is_at(facts, action.site_id), CriticCode.WRONG_FIELDS),
        (read_back(need.scope) == action.affected_count, CriticCode.WRONG_FIELDS),
        (action.affected_count > 1 and not duplicate, CriticCode.POLICY_MISMATCH),
    )


def check_report(
    action: ReportAction, need: Need, facts: CallFacts, qualifying: Sequence[IncidentSummary]
) -> tuple[CriticCode, ...]:
    """`qualifying` are the incidents that pass every test of section 3 but the symptom, which
    is for the model to judge."""
    return failed(
        (agreed(need.service) is not None, CriticCode.MISSING_EVIDENCE),
        (
            any(found.incident_ref == action.incident_ref for found in qualifying),
            CriticCode.WRONG_TARGET,
        ),
        (_is_at(facts, action.site_id), CriticCode.WRONG_FIELDS),
        (read_back(need.scope) == action.affected_count, CriticCode.WRONG_FIELDS),
    )


def check_own_problem(
    action: TicketAction,
    need: Need,
    steps: Iterable[ResolutionStep],
    records: ProblemRecords,
    config: CriticConfig,
) -> tuple[CriticCode, ...]:
    people, resolved = read_back(need.scope), action.state is TicketState.RESOLVED_FIRST_CONTACT
    owner = config.desk_group if resolved else records.service.owner_group
    beside = any(
        held.type is TicketType.INCIDENT
        and held.subject_id == action.subject_id
        and held.state in config.open_states
        for held in records.tickets
    )
    return failed(
        (agreed(need.service) == action.subject_id, CriticCode.WRONG_TARGET),
        (action.assignee_group == owner, CriticCode.WRONG_FIELDS),
        (action.article_id is not None or not resolved, CriticCode.WRONG_FIELDS),
        (action.deadline in (None, read_back(need.deadline)), CriticCode.WRONG_FIELDS),
        (people is not None, CriticCode.MISSING_EVIDENCE),
        (people in (None, 1) and not beside, CriticCode.POLICY_MISMATCH),
        (_steps_agree(steps, action.article_id, resolved), CriticCode.MISSING_EVIDENCE),
        (_article_may_be_given(action, need, records), CriticCode.POLICY_MISMATCH),
        (not _depends_on_the_laptop(need, records), CriticCode.MISSING_EVIDENCE),
    )


def applies_to(text: str, device: Device) -> bool:
    """Reads the article's one "Applies to" line. The whole line must be in a form we know: a
    condition we cannot read may be the one this laptop fails, so the article is refused."""
    lines = [line.strip() for line in _APPLIES.findall(text)]
    if len(lines) != 1:
        return False
    if lines[0].lower() == _ALL_LAPTOPS:
        return True
    found = _CONDITIONS.fullmatch(lines[0])
    if found is None or not any(found.groups()):
        return False
    image, models = found["image"], found["models"]
    return (image is None or image.lower() == device.image.lower()) and (
        models is None or _lists(models, device.model)
    )


def _lists(models: str, model: str) -> bool:
    names = _BETWEEN_MODELS.split(models)
    listed = model.lower() in {name.lower() for name in names}
    return listed and all(_MODEL.fullmatch(name) for name in names)


def _open_at(incident: IncidentSummary, at: datetime) -> bool:
    return incident.opened_at <= at and (incident.resolved_at is None or incident.resolved_at > at)


def _is_at(facts: CallFacts, site_id: SiteId | None) -> bool:
    place = agreed(facts.location)
    return place is not None and place.site_id == site_id


def _steps_agree(
    steps: Iterable[ResolutionStep], article_id: ArticleId | None, resolved: bool
) -> bool:
    """The last step fixed it, or none did. The caller answered each time, and no step was given
    after one they could not or would not do."""
    if article_id is None:
        return True  # nothing was tried, and a resolved ticket is refused for having no article
    results = [
        step.detail.test
        for step in last_results(steps)
        if isinstance(step.detail, InstructStep) and step.detail.article_id == article_id
    ]
    if resolved:
        return results[-1:] == [AttemptResult.FIXED]
    ended = {AttemptResult.STILL_FAILING, AttemptResult.COULD_NOT_TRY}
    return (
        bool(results)
        and results[-1] in ended
        and set(results[:-1]) <= {AttemptResult.STILL_FAILING}
    )


def _article_may_be_given(action: TicketAction, need: Need, records: ProblemRecords) -> bool:
    article = records.article
    if article is None:
        return action.article_id is None
    return (
        (article.kb_id, article.service_id) == (action.article_id, agreed(need.service))
        and article.status is ArticleStatus.CURRENT
        and any(_fits_each(article, need, records))
    )


def _depends_on_the_laptop(need: Need, records: ProblemRecords) -> bool:
    """The article is for some of the caller's laptops, and nobody said which one this is."""
    fits = _fits_each(records.article, need, records) if records.article is not None else ()
    return len(set(fits)) > 1


def _fits_each(article: Article, need: Need, records: ProblemRecords) -> tuple[bool, ...]:
    """For the laptop the caller named, or else for each one they have."""
    named = agreed(need.device)
    if named is None and records.said is not None:
        meant = laptop_named(records.said, records.devices)
        named = meant.device_id if meant else None
    return tuple(
        applies_to(article.text, device)
        for device in records.devices
        if named in (None, device.device_id)
    )
