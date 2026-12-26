"""What every write must pass, whatever kind it is."""

from deskagent.contracts import CriticCode, Need, ReviewRequest, RuleRef
from deskagent.domain.critic.case import failed
from deskagent.policy.book import BlockedRule, PolicyBook


def need_of(request: ReviewRequest) -> Need | None:
    number = request.proposal.need_number
    return next((need for need in request.facts.needs if need.number == number), None)


def check_proposal(request: ReviewRequest) -> tuple[CriticCode, ...]:
    """The write is the one Triage decided, on the facts as they are now."""
    proposal, decision, facts = request.proposal, request.decision, request.facts
    write = decision.write
    current = proposal.facts_revision == decision.facts_revision == facts.revision
    known = need_of(request) is not None and proposal.need_number == decision.need_number
    return failed(
        (current and known and proposal.call_id == facts.call_id, CriticCode.STALE_FACTS),
        (
            write is not None
            and (write.kind, write.target) == (proposal.action.kind, proposal.action.target),
            CriticCode.WRONG_TARGET,
        ),
        (write == proposal.action, CriticCode.WRONG_FIELDS),
    )


def check_rules(
    cited: tuple[RuleRef, ...], book: PolicyBook, sections: tuple[str, ...]
) -> tuple[CriticCode, ...]:
    """Every rule cited can apply to this kind of write, and every section that could apply is in
    force and unchanged: a changed one might be the rule that now decides the case."""
    usable = {rule_id: book.rule(rule_id) for rule_id in sections}
    readable = not any(isinstance(found, BlockedRule) for found in usable.values())
    belong = all(usable.get(rule.rule_id) == rule for rule in cited)
    return failed((readable and belong, CriticCode.POLICY_MISMATCH))
