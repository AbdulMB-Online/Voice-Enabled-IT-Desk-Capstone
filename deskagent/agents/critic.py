"""The Critic: the independent review before every write (VOI-10).

Code checks first, on records the Critic reads itself. Only then is a model asked, and only
what needs judgement. The one earlier question is who decided a removal of access, when its
reason is in words no marker has. A no from either is final, and with no model there is no
verdict, so nothing is written.
"""

from deskagent.agents.critic_evidence import Evidence, EvidenceReader
from deskagent.contracts import (
    Agent,
    Article,
    CallContext,
    CriticCode,
    CriticVerdict,
    Incident,
    IncidentAction,
    InstructStep,
    ModelRole,
    Need,
    ReportAction,
    ReviewRequest,
    RuleRef,
    TicketAction,
    TicketState,
)
from deskagent.domain.call.tried import last_results
from deskagent.domain.critic.case import WriteCase, agreed, case_of, read_back
from deskagent.domain.critic.config import CriticConfig
from deskagent.domain.critic.proposal import check_proposal, check_rules, need_of
from deskagent.domain.critic.question import (
    ArticleText,
    CallerNeed,
    IncidentText,
    PolicyText,
    ProposedWrite,
    ReviewQuestion,
    ReviewReply,
    StepDone,
    codes_from,
)
from deskagent.guardrails.model_input import SecretNotIsolated, screen_model_input
from deskagent.policy.book import PolicyBook
from deskagent.ports import AgentPorts, LLMPort

REVIEW_PROMPT = "review"


class Critic:
    """One per call, like its ports."""

    def __init__(
        self, ports: AgentPorts, llm: LLMPort, config: CriticConfig, book: PolicyBook
    ) -> None:
        self._approvals = ports.approvals
        self._evidence = EvidenceReader(ports, llm, config)
        self._llm = llm
        self._config = config
        self._book = book

    async def review(self, request: ReviewRequest) -> CriticVerdict:
        codes = await self._codes(request)
        verdict = CriticVerdict(
            proposal_fingerprint=request.proposal.fingerprint, approved=not codes, codes=codes
        )
        await self._approvals.critic_answered(request.proposal, verdict)
        return verdict

    async def _codes(self, request: ReviewRequest) -> tuple[CriticCode, ...]:
        """Why the write must not be made. Empty only when every check passed."""
        need = need_of(request)
        codes = check_proposal(request)
        if codes or need is None:
            return codes or (CriticCode.STALE_FACTS,)
        case = case_of(request.proposal.action, need)
        if case is None:
            return (CriticCode.MISSING_EVIDENCE,)
        codes = check_rules(request.decision.rules, self._book, self._config.sections[case])
        if _may_hold_a_secret(request.proposal.text):
            codes = (*codes, CriticCode.SECRET_IN_SUMMARY)
        if codes:
            return codes
        context = CallContext(call_id=request.proposal.call_id, client=Agent.CRITIC)
        evidence = await self._evidence.read(context, case, request, need)
        if evidence.codes:
            return evidence.codes
        question = ReviewQuestion(
            write=_the_write(case, request, evidence),
            need=_the_need(need),
            steps=_the_steps(request),
            article=_what_it_is_for(evidence.article) if evidence.article is not None else None,
            incident=_told(evidence.incident) if evidence.incident is not None else None,
            other_incidents=tuple(_told(found) for found in evidence.others),
            migration_wave=evidence.migration_wave,
            history=evidence.past,
            policy=self._policy(case),
        )
        reply = await self._llm.complete(
            context, ModelRole.CRITIC, REVIEW_PROMPT, question, ReviewReply
        )
        return codes_from(reply)

    def _policy(self, case: WriteCase) -> tuple[PolicyText, ...]:
        """Every section that can apply, not only those cited. check_rules proved them readable."""
        book, sections = self._book, self._config.sections[case]
        found = [(book.rule(rule_id), book.text_of(rule_id)) for rule_id in sections]
        return tuple(
            PolicyText(section=f"{rule.policy_id} section {rule.section}", text=text)
            for rule, text in found
            if isinstance(rule, RuleRef) and isinstance(text, str)
        )


def _may_hold_a_secret(text: str) -> bool:
    try:
        return screen_model_input(text) != text
    except SecretNotIsolated:
        return True


def _the_write(case: WriteCase, request: ReviewRequest, evidence: Evidence) -> ProposedWrite:
    action = request.proposal.action
    ticket = action if isinstance(action, TicketAction) else None
    return ProposedWrite(
        # To the model a loss is one more report, told apart by the wave.
        kind=WriteCase.REPORT if case is WriteCase.LOST_REPORT else case,
        target=action.target,
        target_name=evidence.target_name,
        access_level=ticket.access_level if ticket else None,
        affected_count=(
            action.affected_count if isinstance(action, IncidentAction | ReportAction) else None
        ),
        deadline=ticket.deadline if ticket else None,
        article_id=ticket.article_id if ticket else None,
        resolved_on_the_call=(
            ticket is not None and ticket.state is TicketState.RESOLVED_FIRST_CONTACT
        ),
        text=request.proposal.text,
    )


def _the_need(need: Need) -> CallerNeed:
    return CallerNeed(
        statement=need.statement,
        # Free text the caller cannot confirm, so it is shown however it was heard.
        symptom=need.symptom.value if need.symptom is not None else None,
        access_level=agreed(need.access_level),
        affected_count=read_back(need.scope),
        deadline=read_back(need.deadline),
        worked_before=agreed(need.worked_before),
    )


def _the_steps(request: ReviewRequest) -> tuple[StepDone, ...]:
    """Those of the article in the write, as each one ended, without the time it was tried."""
    action = request.proposal.action
    article_id = action.article_id if isinstance(action, TicketAction) else None
    return tuple(
        StepDone(article_id=step.detail.article_id, step=step.detail.step, result=step.detail.test)
        for step in last_results(request.steps)
        if isinstance(step.detail, InstructStep) and step.detail.article_id == article_id
    )


def _what_it_is_for(article: Article) -> ArticleText:
    return ArticleText(title=article.title, text=article.text)


def _told(incident: Incident) -> IncidentText:
    return IncidentText(title=incident.title, summary=incident.summary)
