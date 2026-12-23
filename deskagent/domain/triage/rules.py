"""Turns rule IDs into the references a decision carries, or into the handoff a block means."""

from deskagent.contracts import (
    CaseType,
    Count,
    HandOff,
    HandoffReason,
    Outcome,
    QueueId,
    RuleRef,
)
from deskagent.policy.book import BlockedRule, PolicyBook


def cite(book: PolicyBook, rule_ids: tuple[str, ...]) -> tuple[RuleRef, ...] | BlockedRule:
    """Every rule must apply. One that is blocked blocks the decision: no default, no fallback."""
    refs: list[RuleRef] = []
    for rule_id in rule_ids:
        found = book.rule(rule_id)
        if isinstance(found, BlockedRule):
            return found
        refs.append(found)
    return tuple(refs)


def hand_off(
    book: PolicyBook,
    case_type: CaseType,
    reason: HandoffReason,
    need_number: Count,
    facts_revision: Count,
    rules: tuple[RuleRef, ...] = (),
) -> HandOff:
    """A handoff to the app follow-up queue, which needs no confirmation."""
    return HandOff(
        need_number=need_number,
        facts_revision=facts_revision,
        outcome=Outcome.SECURE_HANDOFF,
        case_type=case_type,
        queue=QueueId(book.handoff_queue),
        reason=reason,
        rules=rules,
    )


def cannot_decide(
    book: PolicyBook, case_type: CaseType, need_number: Count, facts_revision: Count
) -> HandOff:
    return hand_off(book, case_type, HandoffReason.CANNOT_DECIDE, need_number, facts_revision)
