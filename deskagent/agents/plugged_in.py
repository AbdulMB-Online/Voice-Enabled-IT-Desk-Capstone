"""Fits the merged Triage and Ticket to the interfaces the orchestrator uses.

No case is decided here. Triage was built to be asked after verification, and the orchestrator
asks it first (VOI-8), so its refusal of an unknown caller becomes a question for identity.
"""

from deskagent.agents.ticket import Ticket, TicketPorts
from deskagent.agents.triage import Triage, TriagePorts, case_type_of
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    CaseType,
    CriticCode,
    Decision,
    DetailWanted,
    HandedOff,
    HandOff,
    HandoffReason,
    NeedMore,
    Proceed,
    RedactedText,
    ResolutionStep,
    SendResult,
    Slot,
    TriageRequest,
    Verification,
    WriteProposal,
)
from deskagent.domain.critic.codes import ABOUT_THE_TEXT
from deskagent.domain.triage.config import TriageConfig
from deskagent.policy.book import PolicyBook
from deskagent.ports import AgentPorts, LLMPort


class PluggedInTriage:
    def __init__(
        self, ports: AgentPorts, llm: LLMPort, config: TriageConfig, book: PolicyBook
    ) -> None:
        self._triage = Triage(
            TriagePorts(
                directory=ports.directory,
                catalog=ports.catalog,
                tickets=ports.tickets,
                personal=ports.personal,
                incidents=ports.incidents,
                knowledge=ports.knowledge,
                llm=llm,
                unread=ports.unread,
            ),
            config,
        )
        self._config = config
        self._book = book

    async def urgent(self, facts: CallFacts) -> HandOff | None:
        return await self._triage.urgent(
            CallContext(call_id=facts.call_id, client=Agent.TRIAGE), facts, self._book
        )

    async def decide(self, request: TriageRequest) -> Decision:
        decision = await self._triage.decide(
            CallContext(call_id=request.facts.call_id, client=Agent.TRIAGE),
            request.facts,
            request.need_number,
            self._book,
            request.caller,
            declined=request.declined,
            tried=request.tried,
            unresolved=request.unresolved,
        )
        if isinstance(decision, NeedMore):
            return decision.model_copy(update={"case_type": self._case_type(request)})
        refused = isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED
        if request.caller is not None or not refused:
            return decision
        if request.identity is None:
            return NeedMore(
                need_number=request.need_number,
                facts_revision=request.facts.revision,
                case_type=self._case_type(request),
                wanted=DetailWanted(slot=Slot.EMPLOYEE_ID),
            )
        denied = request.identity.verification is Verification.DENIED
        reason = (
            HandoffReason.VERIFICATION_DENIED if denied else HandoffReason.VERIFICATION_UNAVAILABLE
        )
        return decision.model_copy(update={"reason": reason})

    def _case_type(self, request: TriageRequest) -> CaseType:
        need = next(n for n in request.facts.needs if n.number == request.need_number)
        return case_type_of(need, self._config)


class PluggedInTicket:
    def __init__(self, ports: AgentPorts, call_id: CallId, book: PolicyBook) -> None:
        self._ticket = Ticket(TicketPorts(ports.tickets, ports.incidents, ports.writes))
        self._context = CallContext(call_id=call_id, client=Agent.TICKET)
        self._book = book

    def propose(
        self,
        decision: Proceed,
        facts: CallFacts,
        refused_for: tuple[CriticCode, ...] = (),
        steps: tuple[ResolutionStep, ...] = (),
    ) -> WriteProposal | None:
        """Plain words after a refusal of the text. After any other, the same words, so a write
        that has not changed is recognised and handed off."""
        plainly = not ABOUT_THE_TEXT.isdisjoint(refused_for)
        return self._ticket.propose(decision, facts, plainly=plainly, steps=steps)

    async def send(self, facts: CallFacts, proposal: WriteProposal) -> SendResult:
        return await self._ticket.send(self._context, facts, proposal, self._book)

    async def hand_off(self, decision: HandOff, summary: RedactedText | None = None) -> HandedOff:
        return await self._ticket.hand_off(decision, summary)
