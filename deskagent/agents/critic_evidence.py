"""Reads the records behind a write for the Critic, and runs the code checks on them.

It uses the Critic's own guarded ports. A record that cannot be read raises, so there is no
verdict and nothing is written. A model is asked only who decided a removal whose reason no
marker matches.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from deskagent.agents.removal_reader import who_decided
from deskagent.contracts import (
    Article,
    CallContext,
    CallFacts,
    ComponentId,
    CriticCode,
    Entitlement,
    Incident,
    IncidentAction,
    IncidentFilter,
    IncidentSummary,
    ModelRole,
    Need,
    NoteAction,
    ReportAction,
    ResourceId,
    ReviewRequest,
    ServiceId,
    Slot,
    TicketAction,
)
from deskagent.domain.critic.access import (
    AccessRecords,
    LossRecords,
    PastAccess,
    check_lost_access,
    check_lost_report,
    check_request,
    past_access,
    unread_removal,
)
from deskagent.domain.critic.case import WriteCase, agreed
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.critic.note import NoteRecords, check_note
from deskagent.domain.critic.problems import (
    ProblemRecords,
    check_new_incident,
    check_own_problem,
    check_report,
    open_on,
)
from deskagent.domain.removal import WhoDecided
from deskagent.ports import AgentPorts, LLMPort


@dataclass(frozen=True)
class Evidence:
    """What code found wrong, and what is left for the model to compare."""

    codes: tuple[CriticCode, ...] = ()
    target_name: str | None = None
    article: Article | None = None
    incident: Incident | None = None  # the one a report goes to
    others: tuple[Incident, ...] = ()
    migration_wave: int | None = None
    past: PastAccess | None = None  # for a write about access to a workspace


def _laptop_words(request: ReviewRequest) -> str | None:
    words = request.unresolved
    return words.said if words is not None and words.slot is Slot.DEVICE else None


class EvidenceReader:
    def __init__(self, ports: AgentPorts, llm: LLMPort, config: CriticConfig) -> None:
        self._ports = ports
        self._llm = llm
        self._config = config

    async def read(
        self, context: CallContext, case: WriteCase, request: ReviewRequest, need: Need
    ) -> Evidence:
        action, facts = request.proposal.action, request.facts
        if isinstance(action, NoteAction):
            return await self._note(context, action, need, request.proposal.text)
        if isinstance(action, IncidentAction):
            return await self._new_incident(context, action, need, facts)
        if isinstance(action, ReportAction):
            if case is WriteCase.LOST_REPORT:
                return await self._lost_report(context, action, need, facts)
            return await self._report(context, action, need, facts)
        if not isinstance(action, TicketAction):
            return Evidence((CriticCode.MISSING_EVIDENCE,))  # a handoff, which is not reviewed
        if case is WriteCase.OWN_PROBLEM:
            return await self._own_problem(context, action, need, request)
        return await self._access(context, case, action, need, facts)

    async def _note(
        self, context: CallContext, action: NoteAction, need: Need, text: str
    ) -> Evidence:
        ticket = await self._ports.tickets.ticket(context, action.ticket_ref)
        if need.ticket_ref is not None:  # the caller gave its number, so it needs no finding
            records = NoteRecords(ticket)
        else:
            requester = await self._ports.directory.employee(context, ticket.requester_id)
            listed = await self._ports.tickets.tickets_for(context, ticket.requester_id)
            records = NoteRecords(ticket, requester.employee_number, listed)
        return Evidence(check_note(action, need, text, records, self._config))

    async def _access(
        self,
        context: CallContext,
        case: WriteCase,
        action: TicketAction,
        need: Need,
        facts: CallFacts,
    ) -> Evidence:
        directory, personal = self._ports.directory, self._ports.personal
        resource = await self._ports.catalog.resource(context, ResourceId(action.subject_id))
        entitlements = await personal.entitlements(context, action.requester_id)
        records = AccessRecords(
            resource=resource,
            owner=await directory.employee(context, resource.owner_id),
            requester=await directory.employee(context, action.requester_id),
            entitlements=entitlements,
            tickets=await self._ports.tickets.tickets_for(context, action.requester_id),
            who_decided=await self._who_decided(context, entitlements, resource.resource_id),
        )
        past = past_access(entitlements, resource.resource_id, self._config, records.who_decided)
        if case is WriteCase.REQUEST:
            codes = check_request(action, need, records, facts.started_at.date(), self._config)
            return Evidence(codes, resource.name, past=past)
        codes = check_lost_access(action, need, records, self._config)
        if codes:
            return Evidence(codes)
        # A migration incident covers a loss wherever the caller sits, so no site is given.
        platform = await self._components(context, resource.service_id)
        found = open_on(await self._listed(context), platform, facts.started_at)
        return Evidence(
            target_name=resource.name,
            others=await self._in_full(context, found),
            migration_wave=resource.migration_wave,
            past=past,
        )

    async def _lost_report(
        self, context: CallContext, action: ReportAction, need: Need, facts: CallFacts
    ) -> Evidence:
        """The caller is whoever the service says is verified, by push or by the app session.
        An app caller is never asked for a number."""
        workspace = agreed(need.resource)
        if workspace is None:
            return Evidence((CriticCode.MISSING_EVIDENCE,))
        caller = (await self._ports.status.status()).verified_employee_id
        if caller is None:
            return Evidence((CriticCode.MISSING_EVIDENCE,))
        directory, personal = self._ports.directory, self._ports.personal
        requester = await directory.employee(context, caller)
        resource = await self._ports.catalog.resource(context, workspace)
        platform = await self._components(context, resource.service_id)
        found = open_on(await self._listed(context), platform, facts.started_at)
        entitlements = await personal.entitlements(context, requester.employee_id)
        records = LossRecords(
            resource=resource,
            requester=requester,
            entitlements=entitlements,
            incidents=await self._in_full(context, found),
            who_decided=await self._who_decided(context, entitlements, resource.resource_id),
        )
        codes = check_lost_report(action, need, records, self._config)
        if codes:
            return Evidence(codes)
        ref = action.incident_ref
        return Evidence(
            target_name=resource.name,
            incident=next(i for i in records.incidents if i.incident_ref == ref),
            others=tuple(i for i in records.incidents if i.incident_ref != ref),
            migration_wave=resource.migration_wave,
            past=past_access(entitlements, resource.resource_id, self._config, records.who_decided),
        )

    async def _who_decided(
        self, context: CallContext, entitlements: tuple[Entitlement, ...], resource_id: ResourceId
    ) -> WhoDecided:
        """The Critic's own reading, never Triage's. With no model there is no verdict."""
        reason = unread_removal(entitlements, resource_id, self._config)
        if reason is None:
            return WhoDecided.UNCLEAR
        return await who_decided(self._llm, context, ModelRole.CRITIC, reason)

    async def _own_problem(
        self, context: CallContext, action: TicketAction, need: Need, request: ReviewRequest
    ) -> Evidence:
        service = await self._ports.catalog.service(context, ServiceId(action.subject_id))
        article = None
        if action.article_id is not None:
            article = await self._ports.knowledge.article(context, action.article_id)
        records = ProblemRecords(
            service=service,
            article=article,
            devices=await self._ports.personal.devices(context, action.requester_id),
            tickets=await self._ports.tickets.tickets_for(context, action.requester_id),
            said=_laptop_words(request),
        )
        codes = check_own_problem(action, need, request.steps, records, self._config)
        return Evidence(codes, service.name, article)

    async def _new_incident(
        self, context: CallContext, action: IncidentAction, need: Need, facts: CallFacts
    ) -> Evidence:
        service = await self._ports.catalog.service(context, action.service_id)
        listed = await self._listed(context)
        # The desk's own incidents name a service in full, and no component.
        by_the_desk = await self._in_full(context, (i for i in listed if i.component_id is None))
        codes = check_new_incident(action, need, facts, by_the_desk)
        if codes:
            return Evidence(codes)
        components = await self._components(context, action.service_id)
        beside = open_on(listed, components, facts.started_at, action.site_id)
        return Evidence(target_name=service.name, others=await self._in_full(context, beside))

    async def _report(
        self, context: CallContext, action: ReportAction, need: Need, facts: CallFacts
    ) -> Evidence:
        qualifying: tuple[IncidentSummary, ...] = ()
        service_id = agreed(need.service)
        if service_id is not None and action.site_id is not None:
            components = await self._components(context, service_id)
            listed = await self._listed(context)
            qualifying = open_on(listed, components, facts.started_at, action.site_id)
        codes = check_report(action, need, facts, qualifying)
        if codes:
            return Evidence(codes)
        others = (found for found in qualifying if found.incident_ref != action.incident_ref)
        return Evidence(
            incident=await self._ports.incidents.incident(context, action.incident_ref),
            others=await self._in_full(context, others),
        )

    async def _listed(self, context: CallContext) -> tuple[IncidentSummary, ...]:
        listed = await self._ports.incidents.incidents(context, IncidentFilter.ALL)
        return tuple(sorted(listed, key=lambda found: found.incident_ref))

    async def _in_full(
        self, context: CallContext, found: Iterable[IncidentSummary]
    ) -> tuple[Incident, ...]:
        incidents = self._ports.incidents
        return tuple([await incidents.incident(context, each.incident_ref) for each in found])

    async def _components(
        self, context: CallContext, service_id: ServiceId
    ) -> frozenset[ComponentId]:
        """Every part the service depends on, directly or through others. One that is missing
        raises: an open incident could sit on it."""
        catalog = self._ports.catalog
        reached: set[ComponentId] = set()
        waiting = set((await catalog.service(context, service_id)).depends_on)
        while waiting:
            reached |= waiting
            parts = [await catalog.component(context, part) for part in sorted(waiting)]
            waiting = {below for part in parts for below in part.depends_on} - reached
        return frozenset(reached)
