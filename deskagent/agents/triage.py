"""Triage for status, access, lost access, shared and own problems, and security (VOI-20, 22, 23).

It reads in stages through its own guarded ports and hands what it read to the pure decision
functions in `deskagent.domain.triage`. A model only sorts a symptom into one of the listed
codes, compares two descriptions that the codes cannot, says who decided a removal of access
when no marker does, or looks for a compromise the words missed. Article steps are never a
model's: they are read from the article. Authority is checked on the ticket's routing record
before the ticket is read, and anything doubtful is a handoff.
"""

from dataclasses import dataclass

from deskagent.agents.removal_reader import who_decided
from deskagent.contracts import (
    Article,
    ArticleStatus,
    BlockReason,
    CallContext,
    CallFacts,
    CaseType,
    ComponentId,
    Count,
    Decision,
    DetailStatus,
    DetailWanted,
    Device,
    DeviceId,
    Employee,
    EmployeeId,
    EmployeeNumber,
    Entitlement,
    HandOff,
    HandoffReason,
    Incident,
    IncidentFilter,
    ModelRole,
    Need,
    NeedMore,
    Proceed,
    RedactedText,
    Resource,
    ResourceId,
    Service,
    SiteId,
    Slot,
    StepTried,
    Ticket,
    TicketRef,
    UnreadPart,
    UnreadTrace,
    Unresolved,
)
from deskagent.domain.authority import Authority, TicketRequester, for_ticket
from deskagent.domain.removal import WhoDecided
from deskagent.domain.triage.access_history import (
    AccessHistory,
    History,
    classify_history,
    holds_only_other_levels,
)
from deskagent.domain.triage.articles import applies_to, describes, instructs, steps_of
from deskagent.domain.triage.authority_handoff import refuse_request_for_other, refuse_ticket
from deskagent.domain.triage.classify import NeedKind, classify_need, mentions, says
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.decide_access import AccessCase, decide_access
from deskagent.domain.triage.decide_incident import IncidentCase, decide_incident
from deskagent.domain.triage.decide_status import StatusCase, decide_status
from deskagent.domain.triage.devices import named_device
from deskagent.domain.triage.incident_match import (
    FoundT,
    Verdict,
    compare_codes,
    judge,
    normalise,
    possible,
    says_too_little,
)
from deskagent.domain.triage.lost_access import (
    LostCase,
    covering,
    decide_lost_access,
    open_on,
    waves_of,
)
from deskagent.domain.triage.open_request import find_open_request
from deskagent.domain.triage.rules import cannot_decide, hand_off
from deskagent.domain.triage.security import Concern, concern_in
from deskagent.domain.triage.security_handoff import escalate, send_to_recovery
from deskagent.domain.triage.security_question import (
    SecurityQuestion,
    SecurityReply,
    Suspicion,
)
from deskagent.domain.triage.self_help import (
    SelfHelpCase,
    decide_existing,
    decide_self_help,
    open_problem_tickets,
)
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.guardrails.caller_screen import WITHHELD
from deskagent.policy.book import PolicyBook
from deskagent.ports import (
    Blocked,
    CatalogReader,
    DirectoryReader,
    IncidentReader,
    KnowledgeReader,
    LLMPort,
    ModelRefused,
    ModelUnavailable,
    NotAuthorized,
    NotFound,
    PersonalRecordsReader,
    PortError,
    ReplyDidNotFit,
    TicketReader,
    TransportFailure,
    UnreadRecords,
)

SYMPTOM_PROMPT = "symptom"
COMPARE_PROMPT = "same_symptom"
COMPROMISE_PROMPT = "compromise"


class UnknownNeed(LookupError):
    """The orchestrator asked about a need the facts do not hold."""


@dataclass(frozen=True)
class TriagePorts:
    directory: DirectoryReader
    catalog: CatalogReader
    tickets: TicketReader
    personal: PersonalRecordsReader
    incidents: IncidentReader
    knowledge: KnowledgeReader
    llm: LLMPort
    unread: UnreadRecords


_CASE_OF = {
    NeedKind.STATUS: CaseType.STATUS_FOLLOWUP,
    NeedKind.ACCESS: CaseType.SERVICE_REQUEST,
    NeedKind.INCIDENT: CaseType.INCIDENT,
    NeedKind.UNCLEAR: CaseType.SERVICE_REQUEST,
}


def case_type_of(need: Need, config: TriageConfig) -> CaseType:
    """What the details say, unless the caller speaks of a ticket they already have."""
    kind = classify_need(need, config.status_words, config.access_words)
    if kind in (NeedKind.ACCESS, NeedKind.UNCLEAR) and _has_one_already(need, config):
        return CaseType.STATUS_FOLLOWUP
    return _CASE_OF[kind]


def _has_one_already(need: Need, config: TriageConfig) -> bool:
    """ "The access ticket I opened" is about that ticket. It does not ask for access.

    Not with an access level or for someone else, which ask for something new. Not when part
    of what they said was withheld: the rest may have asked for access.
    """
    asks_anew = need.access_level is not None or need.principal is not None
    if asks_anew or WITHHELD in need.statement:
        return False
    return says(need.statement, config.own_ticket_phrases)


class Triage:
    def __init__(self, ports: TriagePorts, config: TriageConfig) -> None:
        self._ports = ports
        self._config = config
        self._cleared: set[str] = set()  # words the model has already said are no concern
        # One answer for the same words all call, so a later turn cannot change what was decided.
        self._codes: dict[str, str] = {}
        self._likeness: dict[tuple[str, str], Likeness] = {}
        self._removals: dict[str, WhoDecided] = {}
        self._asked_more: set[int] = set()  # needs whose caller was asked what goes wrong

    async def urgent(
        self, context: CallContext, facts: CallFacts, book: PolicyBook
    ) -> HandOff | None:
        """A suspected compromise in any need. It reads no record: nobody need be verified.

        The words are checked first, then the model is asked about what they passed. It can
        raise a concern and never clear one, and with no model the words still stand.
        """
        for need in facts.needs:
            if self._concern(need) is Concern.COMPROMISE:
                return escalate(book, need.number, facts.revision)
        for need in facts.needs:
            if await self._model_suspects(context, need):
                return escalate(book, need.number, facts.revision)
        return None

    def _concern(self, need: Need) -> Concern | None:
        found = {concern_in(said, self._config.security) for said in _said(need)}
        return next((concern for concern in Concern if concern in found), None)

    async def _model_suspects(self, context: CallContext, need: Need) -> bool:
        text = ". ".join(_said(need))
        if text in self._cleared:
            return False
        try:
            reply = await self._ports.llm.complete(
                context,
                ModelRole.TRIAGE,
                COMPROMISE_PROMPT,
                SecurityQuestion(text=RedactedText(text)),
                SecurityReply,
            )
        except PortError:
            return False  # not cached, so it is asked again on the next facts
        if reply.answer is Suspicion.NO:
            self._cleared.add(text)
            return False
        return True

    async def decide(
        self,
        context: CallContext,
        facts: CallFacts,
        need_number: Count,
        book: PolicyBook,
        caller: EmployeeId | None,
        *,
        declined: bool = False,
        tried: tuple[StepTried, ...] = (),
        unresolved: Unresolved | None = None,
    ) -> Decision:
        """`declined` is the caller's no to the note a decision proposed, `tried` the article
        steps they answered, and `unresolved` their words for a laptop, or a ticket number they
        gave twice that could not be read back."""
        need = _need(facts, need_number)
        kind = classify_need(need, self._config.status_words, self._config.access_words)
        case_type = case_type_of(need, self._config)
        marks = (need_number, facts.revision)
        concern = self._concern(need)  # before identity: neither answer reads a record
        if concern is Concern.COMPROMISE:
            return escalate(book, *marks)
        if concern is Concern.RESET and _only_asks_for_a_reset(need):
            return send_to_recovery(book, *marks)
        if caller is None:
            return hand_off(book, case_type, HandoffReason.NOT_AUTHORIZED, *marks)
        unconfirmed = _unconfirmed(facts, need, kind)
        if unconfirmed is Slot.TICKET_REF and _given_twice(unresolved):
            unconfirmed = None  # `_ticket` may only refuse it
        if unconfirmed is not None:  # a detail the caller has not agreed to is not acted on
            return _ask(*marks, unconfirmed)
        try:
            if kind is NeedKind.STATUS:
                return await self._status(context, facts, need, book, caller, declined)
            if kind is NeedKind.ACCESS:
                return await self._access(context, facts, need, book, caller, declined)
            if kind is NeedKind.INCIDENT:
                decision = await self._incident(context, facts, need, book, caller, declined)
                if decision is not None:
                    return decision
                return await self._self_help(
                    context, facts, need, book, caller, declined, tried, unresolved
                )
        except (Blocked, NotAuthorized) as refused:
            if isinstance(refused, Blocked) and refused.reason is BlockReason.CANNOT_KEEP_RECORDS:
                return hand_off(book, case_type, HandoffReason.DEPENDENCY_DOWN, *marks)
            if kind is NeedKind.STATUS:  # a guard may stop the read before our own check does
                return refuse_ticket(Authority.NOT_AUTHORIZED, book, case_type, *marks)
            return hand_off(book, case_type, HandoffReason.NOT_AUTHORIZED, *marks)
        except NotFound:
            return hand_off(book, case_type, HandoffReason.RECORD_NOT_FOUND, *marks)
        except (TransportFailure, ModelUnavailable, ModelRefused, ReplyDidNotFit):
            return hand_off(book, case_type, HandoffReason.DEPENDENCY_DOWN, *marks)
        except PortError:  # a rejected reference or a reply we do not understand: fail closed
            return cannot_decide(book, case_type, *marks)
        return _ask(*marks, Slot.RESOURCE)  # nothing recognisable

    async def _status(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        declined: bool,
    ) -> Decision:
        marks = (need.number, facts.revision)
        owner = caller
        if need.principal is not None and need.ticket_ref is None:
            found = await self._ports.directory.find_by_number(
                context, EmployeeNumber(need.principal.value)
            )
            if found is None:  # refused like a real person, so numbers are not probed
                return refuse_ticket(Authority.UNKNOWN, book, CaseType.STATUS_FOLLOWUP, *marks)
            owner = found.employee_id
        ticket = await self._ticket(context, need, caller, owner)
        if isinstance(ticket, Authority):
            if ticket is Authority.ALLOWED:
                return cannot_decide(book, CaseType.STATUS_FOLLOWUP, *marks)
            return refuse_ticket(ticket, book, CaseType.STATUS_FOLLOWUP, *marks)
        if ticket is None:
            return _ask(*marks, Slot.TICKET_REF)
        case = StatusCase(
            need_number=need.number,
            facts_revision=facts.revision,
            ticket=ticket,
            by_delegate=caller != ticket.requester_id,
            declined=declined,
        )
        decision = decide_status(case, book, self._config)
        takes_note = isinstance(decision, Proceed) and decision.write is not None
        if takes_note and need.deadline and not _agreed(Slot.DEADLINE, need.deadline.status):
            return _ask(*marks, Slot.DEADLINE)
        return decision

    async def _ticket(
        self, context: CallContext, need: Need, caller: EmployeeId, owner: EmployeeId
    ) -> Ticket | Authority | None:
        """The ticket to report on, or None when several fit. An `Authority` when there is none to
        report on: ALLOWED only for a number the caller never agreed to, which is not read."""
        if need.ticket_ref is not None:
            ref = TicketRef(need.ticket_ref.value)
            try:
                requester = (await self._ports.tickets.routing(context, ref)).requester_id
            except NotFound:
                # A missing ticket and someone else's must look the same (DESK-AUTH-2026 section 6).
                return Authority.NOT_AUTHORIZED
            allowed = await self._authority(context, caller, requester)
            if allowed is not Authority.ALLOWED or not _agreed(
                Slot.TICKET_REF, need.ticket_ref.status
            ):
                return allowed
            return await self._ports.tickets.ticket(context, ref)
        allowed = await self._authority(context, caller, owner)
        if allowed is not Authority.ALLOWED:
            return allowed
        listed = await self._ports.tickets.tickets_for(context, owner)
        wanted = need.resource.value if need.resource is not None else None
        fits = [t for t in listed if wanted is None or t.subject_id == wanted]
        if not fits:
            raise NotFound
        waiting = [t for t in fits if t.state in self._config.open_states]
        chosen = waiting or fits  # an open ticket is the one the caller means over a finished one
        return chosen[0] if len(chosen) == 1 else None

    async def _authority(
        self, context: CallContext, caller: EmployeeId, requester_id: EmployeeId
    ) -> Authority:
        """The requester's own tickets need no lookup. Anyone else needs their delegate list."""
        if caller == requester_id:
            return for_ticket(caller, requester_id, None)
        try:
            person = await self._ports.directory.employee(context, requester_id)
        except NotFound:
            return Authority.UNKNOWN
        return for_ticket(
            caller,
            requester_id,
            TicketRequester(employee_id=person.employee_id, delegates=person.delegates),
        )

    async def _access(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        declined: bool,
    ) -> Decision:
        if need.resource is None:
            return _ask(need.number, facts.revision, Slot.RESOURCE)
        refused = await self._refused_for_other(
            context, facts, need, book, caller, CaseType.SERVICE_REQUEST
        )
        if refused is not None:
            return refused
        resource = await self._ports.catalog.resource(context, need.resource.value)
        entitlements = await self._ports.personal.entitlements(context, caller)
        decided = await self._who_decided(context, entitlements, resource.resource_id)
        history = self._history(entitlements, resource.resource_id, decided).history
        if history is History.LOST:
            return await self._lost_access(context, facts, need, book, caller, resource, declined)
        tickets = await self._ports.tickets.tickets_for(context, caller)
        if self._may_be_a_follow_up(need) and find_open_request(
            tickets, caller, resource.resource_id, self._config.open_states
        ):
            return await self._status(context, facts, need, book, caller, declined)
        case = AccessCase(
            need_number=need.number,
            facts_revision=facts.revision,
            caller=caller,
            resource=resource,
            owner=await self._ports.directory.employee(context, resource.owner_id),
            entitlements=entitlements,
            tickets=tickets,
            level=need.access_level.value if need.access_level else None,
            deadline=need.deadline.value if need.deadline else None,
            call_date=facts.started_at.date(),
            declined=declined,
            who_decided=decided,
        )
        return decide_access(case, book, self._config)

    async def _refused_for_other(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        case_type: CaseType,
    ) -> HandOff | None:
        """Nothing is requested or reported for someone else."""
        if need.principal is None:
            return None
        target: Employee | None = await self._ports.directory.find_by_number(
            context, EmployeeNumber(need.principal.value)
        )
        if target is not None and target.employee_id == caller:
            return None
        return refuse_request_for_other(
            caller, target, book, need.number, facts.revision, case_type
        )

    def _history(
        self,
        entitlements: tuple[Entitlement, ...],
        resource_id: ResourceId,
        decided: WhoDecided = WhoDecided.UNCLEAR,
    ) -> AccessHistory:
        return classify_history(
            entitlements,
            resource_id,
            self._config.no_decision_markers,
            self._config.owner_decision_markers,
            self._config.job_markers,
            decided,
        )

    async def _who_decided(
        self, context: CallContext, entitlements: tuple[Entitlement, ...], resource_id: ResourceId
    ) -> WhoDecided:
        """Asks only about a reason no marker matched. With no model it stays unclear."""
        reason = self._history(entitlements, resource_id).unread
        if reason is None:
            return WhoDecided.UNCLEAR
        if reason not in self._removals:
            try:
                read = await who_decided(self._ports.llm, context, ModelRole.TRIAGE, reason)
            except PortError:
                await self._cannot_read(
                    context, "entitlements", UnreadPart.REMOVED_REASON, resource_id
                )
                return WhoDecided.UNCLEAR  # not kept, so it is asked again on the next facts
            self._removals[reason] = read
        if self._removals[reason] is WhoDecided.UNCLEAR:
            await self._cannot_read(context, "entitlements", UnreadPart.REMOVED_REASON, resource_id)
        return self._removals[reason]

    async def _cannot_read(
        self, context: CallContext, record: str, part: UnreadPart, record_id: str
    ) -> None:
        await self._ports.unread.unread(
            context, UnreadTrace(record=record, part=part, record_id=record_id)
        )

    def _may_be_a_follow_up(self, need: Need) -> bool:
        """They named a workspace, but no level, and did not ask for access. When part of what they
        said was withheld, they may have, so it does not count. An access word said of a ticket
        they already have ("the access ticket I opened") does not ask for access."""
        if _has_one_already(need, self._config):
            return True
        asks = mentions(need.statement, self._config.access_words)
        return need.access_level is None and not asks and WITHHELD not in need.statement

    async def _lost_access(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        resource: Resource,
        declined: bool,
    ) -> Decision:
        service = await self._ports.catalog.service(context, resource.service_id)
        match = await self._migration_incident(context, facts, service, resource.migration_wave)
        if match is Verdict.CANNOT_TELL:
            return cannot_decide(book, CaseType.INCIDENT, need.number, facts.revision)
        case = LostCase(
            need_number=need.number,
            facts_revision=facts.revision,
            caller=caller,
            resource=resource,
            incident=None if match is Verdict.NO_MATCH else match,
            tickets=await self._ports.tickets.tickets_for(context, caller),
            deadline=need.deadline.value if need.deadline else None,
            declined=declined,
        )
        return decide_lost_access(case, book, self._config)

    async def _migration_incident(
        self, context: CallContext, facts: CallFacts, service: Service, wave: int
    ) -> Incident | Verdict:
        components = await self._dependencies(context, service)
        if components is None:
            return Verdict.CANNOT_TELL
        listed = await self._ports.incidents.incidents(context, IncidentFilter.ALL)
        details = [
            await self._ports.incidents.incident(context, found.incident_ref)
            for found in open_on(listed, components, facts.started_at)
        ]
        for found in details:
            if waves_of(found) is None:
                await self._cannot_read(context, "incidents", UnreadPart.WAVES, found.incident_ref)
        return covering(details, wave)

    def _takes_a_request(
        self, need: Need, history: History, entitlements: tuple[Entitlement, ...]
    ) -> bool:
        """DESK-ACCESS-2026 sections 3 and 4: the history decides, whatever the caller calls it.
        Access never held, or ended by its owner, was not lost. Neither was a level the caller
        names and does not have, when nothing of theirs was ever taken away."""
        if history in (History.NEVER_HELD, History.OWNER_REMOVED):
            return True
        if need.resource is None or need.access_level is None:
            return False
        return holds_only_other_levels(entitlements, need.resource.value, need.access_level.value)

    def _may_be_lost_access(self, need: Need) -> bool:
        """A fault that others share is one of its own, unless it is about access."""
        shared = need.scope is not None and need.scope.value >= 2
        return not shared or self._about_access(need)

    def _about_access(self, need: Need) -> bool:
        return any(mentions(said, self._config.access_words) for said in _said(need))

    def _lost_an_unnamed_workspace(self, need: Need) -> bool:
        """ "Access" alone is not enough: a service can have it in its name."""
        return any(
            mentions(said, self._config.permission_words)
            or (
                mentions(said, self._config.workspace_words)
                and mentions(said, self._config.access_words)
            )
            for said in _said(need)
        )

    async def _lost_fault(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        resource_id: ResourceId,
        declined: bool,
    ) -> Decision:
        """Lost access that Conversation recorded as a fault."""
        deadline = need.deadline
        if deadline is not None and not _agreed(Slot.DEADLINE, deadline.status):
            return _ask(need.number, facts.revision, Slot.DEADLINE)
        resource = await self._ports.catalog.resource(context, resource_id)
        return await self._lost_access(context, facts, need, book, caller, resource, declined)

    async def _incident(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        declined: bool,
    ) -> Decision | None:
        """None for a problem only the caller has."""
        marks = (need.number, facts.revision)
        status = need.principal.status if need.principal else None
        if not _agreed(Slot.PRINCIPAL, status):
            return _ask(*marks, Slot.PRINCIPAL)
        refused = await self._refused_for_other(
            context, facts, need, book, caller, CaseType.INCIDENT
        )
        if refused is not None:
            return refused
        counted = need.scope is not None and need.scope.confirmed
        shared = need.scope is not None and need.scope.confirmed and need.scope.value >= 2
        if need.resource is None and not shared and self._lost_an_unnamed_workspace(need):
            # For the caller alone, the workspace's history decides what this is.
            return _ask(*marks, Slot.RESOURCE if counted else Slot.SCOPE)
        if need.resource is not None and self._may_be_lost_access(need):
            entitlements = await self._ports.personal.entitlements(context, caller)
            history = self._history(entitlements, need.resource.value).history
            if history is History.UNCLEAR and (counted or self._about_access(need)):
                # Until then the answer to who decided it changes nothing.
                decided = await self._who_decided(context, entitlements, need.resource.value)
                history = self._history(entitlements, need.resource.value, decided).history
            if not shared and self._takes_a_request(need, history, entitlements):
                if not counted and not self._about_access(need):  # it may be a shared fault
                    return _ask(*marks, Slot.SCOPE)
                unagreed = _unconfirmed(facts, need, NeedKind.ACCESS)
                if unagreed is not None:
                    return _ask(*marks, unagreed)
                return await self._access(context, facts, need, book, caller, declined)
            if history in (History.LOST, History.UNCLEAR):
                if not counted and not self._about_access(need):  # it may be a shared fault
                    return _ask(*marks, Slot.SCOPE)
                if history is History.UNCLEAR:
                    return cannot_decide(book, CaseType.INCIDENT, *marks)
                return await self._lost_fault(
                    context, facts, need, book, caller, need.resource.value, declined
                )
        unconfirmed = _first_unagreed(
            (Slot.SERVICE, need.service.status if need.service else None),
            (Slot.SCOPE, need.scope.status if need.scope else None),
            (Slot.LOCATION, facts.location.status if facts.location else None),
        )
        if unconfirmed is not None:
            return _ask(*marks, unconfirmed)
        if need.service is None:
            return _ask(*marks, Slot.SERVICE)
        if need.symptom is None:
            return _ask(*marks, Slot.SYMPTOM)
        if need.scope is None:
            return _ask(*marks, Slot.SCOPE)
        if need.scope.value < 2:  # not shared (section 2)
            return None
        if facts.location is None:
            return _ask(*marks, Slot.LOCATION)
        service = await self._ports.catalog.service(context, need.service.value)
        site_id = facts.location.value.site_id
        match = await self._match(context, facts, need.number, service, site_id, _described(need))
        if match is Verdict.SAYS_TOO_LITTLE:
            return _ask(*marks, Slot.SYMPTOM)
        if match is Verdict.CANNOT_TELL:
            return cannot_decide(book, CaseType.INCIDENT, *marks)
        # Only a report records a deadline, and one the caller corrected is so far only heard.
        heard = need.deadline is not None and not need.deadline.confirmed
        if match is not Verdict.NO_MATCH and heard:
            return _ask(*marks, Slot.DEADLINE)
        case = IncidentCase(
            need_number=need.number,
            facts_revision=facts.revision,
            service=service,
            site_id=site_id,
            affected_count=need.scope.value,
            match=None if match is Verdict.NO_MATCH else match,
        )
        return decide_incident(case, book)

    async def _self_help(
        self,
        context: CallContext,
        facts: CallFacts,
        need: Need,
        book: PolicyBook,
        caller: EmployeeId,
        declined: bool,
        tried: tuple[StepTried, ...],
        unresolved: Unresolved | None,
    ) -> Decision:
        """An open ticket of the caller's gets a note. Otherwise the steps of the one article
        that fits their laptop and symptom."""
        marks = (need.number, facts.revision)
        deadline = need.deadline
        if deadline is not None and not _agreed(Slot.DEADLINE, deadline.status):
            return _ask(*marks, Slot.DEADLINE)
        assert need.service is not None and need.symptom is not None  # asked for before this
        service = await self._ports.catalog.service(context, need.service.value)
        case = SelfHelpCase(
            need_number=need.number,
            facts_revision=facts.revision,
            caller=caller,
            service=service,
            article=None,
            tried=tried,
            deadline=deadline.value if deadline else None,
        )
        listed = await self._ports.tickets.tickets_for(context, caller)
        waiting = open_problem_tickets(listed, caller, service.service_id, self._config)
        if need.resource is not None:
            own = open_problem_tickets(listed, caller, need.resource.value, self._config)
            # The Critic takes the workspace named as the subject, so it would refuse a note on
            # the service's ticket, and a second ticket beside it.
            if waiting and not own:
                return cannot_decide(book, CaseType.INCIDENT, *marks)
            waiting = own
        if waiting:
            # The Critic refuses a note when another open ticket, of any type, could be meant.
            subject = need.resource.value if need.resource else service.service_id
            beside = sum(
                found.subject_id == subject and found.state in self._config.open_states
                for found in listed
            )
            if beside > len(waiting):
                return cannot_decide(book, CaseType.INCIDENT, *marks)
            return decide_existing(case, waiting, book, declined=declined)
        devices = await self._ports.personal.devices(context, caller)
        device = _laptop(devices, need, unresolved)
        if device is None:
            words_given = unresolved is not None and unresolved.slot is Slot.DEVICE
            unagreed = need.device is None or not _agreed(Slot.DEVICE, need.device.status)
            if len(devices) > 1 and unagreed and not words_given:
                return _ask(*marks, Slot.DEVICE)
            return cannot_decide(book, CaseType.INCIDENT, *marks)
        article = await self._article(context, need.number, service, device, _described(need))
        if article is Verdict.SAYS_TOO_LITTLE:
            return _ask(*marks, Slot.SYMPTOM)
        if article is Verdict.CANNOT_TELL:
            return cannot_decide(book, CaseType.INCIDENT, *marks)
        if article is not Verdict.NO_MATCH:
            case = case.model_copy(update={"article": article})
        return decide_self_help(case, book, self._config)

    async def _article(
        self,
        context: CallContext,
        need_number: Count,
        service: Service,
        device: Device,
        symptom: RedactedText,
    ) -> Article | Verdict:
        """The one current article for this laptop that describes the caller's symptom."""
        listed = await self._ports.knowledge.articles(context, service.service_id)
        current = [found for found in listed if found.status is ArticleStatus.CURRENT]
        read = [await self._ports.knowledge.article(context, found.kb_id) for found in current]
        for found in read:
            if not instructs(found.text):  # it gives nothing to try, as far as we can tell
                await self._cannot_read(context, "kb", UnreadPart.NO_STEPS_FOUND, found.kb_id)
        read = [found for found in read if instructs(found.text)]
        covers = [(found, applies_to(found.text, device)) for found in read]
        for found, fit in covers:
            if fit is None:
                await self._cannot_read(context, "kb", UnreadPart.CONDITIONS, found.kb_id)
            if not steps_of(found.text):
                await self._cannot_read(context, "kb", UnreadPart.STEPS, found.kb_id)
        if any(fit is None for _, fit in covers):  # it could be the one, so no other is picked
            return Verdict.CANNOT_TELL
        fits = [found for found, fit in covers if fit]
        if not fits:
            return Verdict.NO_MATCH
        caller_code = await self._code(context, symptom)
        answers: list[tuple[Article, Likeness]] = []
        for found in fits:
            text = RedactedText(describes(found.title, found.text))  # never the whole article
            answer = compare_codes(caller_code, await self._code(context, text))
            if answer is None:
                answer = await self._compare(context, symptom, text)
            answers.append((found, answer))
        return self._or_ask_for_more(need_number, caller_code, judge(answers))

    async def _match(
        self,
        context: CallContext,
        facts: CallFacts,
        need_number: Count,
        service: Service,
        site_id: SiteId,
        symptom: RedactedText,
    ) -> Incident | Verdict:
        components = await self._dependencies(context, service)
        if components is None:  # another match could sit on the part we could not load
            return Verdict.CANNOT_TELL
        listed = await self._ports.incidents.incidents(context, IncidentFilter.ALL)
        candidates = possible(listed, components, site_id, facts.started_at)
        if not candidates:  # no model is asked when there is nothing to compare with
            return Verdict.NO_MATCH
        caller_code = await self._code(context, symptom)
        answers: list[tuple[Incident, Likeness]] = []
        for candidate in candidates:
            found = await self._ports.incidents.incident(context, candidate.incident_ref)
            text = RedactedText(f"{found.title}. {found.summary}")  # screened on the LLM path
            answer = compare_codes(caller_code, await self._code(context, text))
            if answer is None:
                answer = await self._compare(context, symptom, text)
            answers.append((found, answer))
        return self._or_ask_for_more(need_number, caller_code, judge(answers))

    def _or_ask_for_more(
        self, need_number: Count, caller_code: str, verdict: FoundT | Verdict
    ) -> FoundT | Verdict:
        """Words that fit no code and cannot be compared say too little. The caller is asked
        what goes wrong, once for each need. After that, what they said is all there is."""
        if not says_too_little(caller_code, verdict) or need_number in self._asked_more:
            return verdict
        self._asked_more.add(need_number)
        return Verdict.SAYS_TOO_LITTLE

    async def _dependencies(
        self, context: CallContext, service: Service
    ) -> frozenset[ComponentId] | None:
        """Every component the service relies on, or None when one of them has no record."""
        found = await self._ports.catalog.dependencies(context, service.service_id)
        return None if found.missing else found.components

    async def _code(self, context: CallContext, text: RedactedText) -> str:
        if text in self._codes:
            return self._codes[text]
        codes = tuple(sorted(self._config.symptom_codes))
        reply = await self._ports.llm.complete(
            context,
            ModelRole.TRIAGE,
            SYMPTOM_PROMPT,
            SymptomQuestion(text=text, codes=codes),
            SymptomReply,
        )
        self._codes[text] = normalise(reply.code, codes)
        return self._codes[text]

    async def _compare(
        self, context: CallContext, caller: RedactedText, incident: RedactedText
    ) -> Likeness:
        """For a fault outside the codes: ask about the two descriptions themselves."""
        if (caller, incident) in self._likeness:
            return self._likeness[caller, incident]
        reply = await self._ports.llm.complete(
            context,
            ModelRole.TRIAGE,
            COMPARE_PROMPT,
            SymptomPair(caller=caller, incident=incident),
            SameSymptomReply,
        )
        self._likeness[caller, incident] = reply.answer
        return reply.answer


def _said(need: Need) -> tuple[str, ...]:
    """What the caller said about the need: the statement, and the symptom when it adds to it."""
    symptom = need.symptom.value if need.symptom is not None else need.statement
    return tuple(dict.fromkeys((need.statement, symptom)))


def _given_twice(unresolved: Unresolved | None) -> bool:
    return unresolved is not None and unresolved.slot is Slot.TICKET_REF


def _only_asks_for_a_reset(need: Need) -> bool:
    """A ticket, a workspace, a service or other people make it something else."""
    named = (need.ticket_ref, need.resource, need.service)
    return all(detail is None for detail in named) and (need.scope is None or need.scope.value < 2)


def _laptop(
    devices: tuple[Device, ...], need: Need, unresolved: Unresolved | None
) -> Device | None:
    """The caller's only laptop, or the one they identified among their own."""
    if len(devices) == 1:
        return devices[0]
    if need.device is not None and _agreed(Slot.DEVICE, need.device.status):
        wanted: DeviceId = need.device.value
        return next((d for d in devices if d.device_id == wanted), None)
    if unresolved is None or unresolved.slot is not Slot.DEVICE:
        return None
    return named_device(unresolved.said, devices)


def _described(need: Need) -> RedactedText:
    """What goes wrong, as it is sorted and compared.

    The words a model copies out of a sentence can lose what they are about: "just stays
    waiting". So the caller's whole sentence is used when the words are part of it. An answer
    to "what goes wrong" is not, and stands alone.
    """
    assert need.symptom is not None  # asked for before any comparison
    said = need.symptom.value
    return need.statement if said in need.statement else said


def _need(facts: CallFacts, number: Count) -> Need:
    found = next((need for need in facts.needs if need.number == number), None)
    if found is None:
        raise UnknownNeed
    return found


_USABLE = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})
# A record holds these, and the write guard takes them only once the caller has said yes.
_READ_BACK_ONLY = frozenset({Slot.SCOPE, Slot.DEADLINE})


def _unconfirmed(facts: CallFacts, need: Need, kind: NeedKind) -> Slot | None:
    """The first detail Triage would use that the caller has only been heard to say.

    A symptom is not one of them: it is free text the caller cannot confirm, and the incident
    it leads to is still named to them before anything is written.
    """
    used: tuple[tuple[Slot, DetailStatus | None], ...] = ()
    if kind is NeedKind.STATUS:
        by_number = need.ticket_ref is not None  # and then its record says whose ticket it is
        person = None if by_number else need.principal
        used = (
            (Slot.TICKET_REF, need.ticket_ref.status if need.ticket_ref else None),
            (Slot.PRINCIPAL, person.status if person else None),
            (Slot.RESOURCE, need.resource.status if need.resource else None),
        )
    if kind is NeedKind.ACCESS:
        used = (
            (Slot.RESOURCE, need.resource.status if need.resource else None),
            (Slot.ACCESS_LEVEL, need.access_level.status if need.access_level else None),
            (Slot.PRINCIPAL, need.principal.status if need.principal else None),
            (Slot.DEADLINE, need.deadline.status if need.deadline else None),
        )
    if kind is NeedKind.INCIDENT:  # the rest depends on the path, so `_incident` checks it
        used = ((Slot.RESOURCE, need.resource.status if need.resource else None),)
    return _first_unagreed(*used)


def _first_unagreed(*used: tuple[Slot, DetailStatus | None]) -> Slot | None:
    return next((slot for slot, status in used if not _agreed(slot, status)), None)


def _agreed(slot: Slot, status: DetailStatus | None) -> bool:
    if status is None:  # not given at all, which is asked for separately
        return True
    return status is DetailStatus.CONFIRMED if slot in _READ_BACK_ONLY else status in _USABLE


def _ask(need_number: Count, facts_revision: Count, slot: Slot) -> NeedMore:
    return NeedMore(
        need_number=need_number, facts_revision=facts_revision, wanted=DetailWanted(slot=slot)
    )
