"""DESK-SECURITY-2026: a compromise goes to Security Operations, a reset to identity recovery.

Neither is ever turned into something else: a rule that is blocked drops the citation, never the
handoff, because failing to cite must not leave a compromise with the desk.
"""

from deskagent.contracts import (
    CaseType,
    Count,
    HandOff,
    HandoffReason,
    Outcome,
    QueueId,
    RuleRef,
)
from deskagent.domain.triage.rules import cite
from deskagent.policy.book import BlockedRule, PolicyBook


def escalate(book: PolicyBook, need_number: Count, facts_revision: Count) -> HandOff:
    return HandOff(
        need_number=need_number,
        facts_revision=facts_revision,
        outcome=Outcome.SECURITY_ESCALATION,
        case_type=CaseType.SECURITY,
        queue=QueueId(book.security_queue),
        reason=HandoffReason.SUSPECTED_COMPROMISE,
        rules=_cited(book, "security.1"),
    )


def send_to_recovery(book: PolicyBook, need_number: Count, facts_revision: Count) -> HandOff:
    return HandOff(
        need_number=need_number,
        facts_revision=facts_revision,
        outcome=Outcome.SECURE_HANDOFF,
        case_type=CaseType.SECURITY,
        queue=QueueId(book.recovery_queue),
        reason=HandoffReason.CREDENTIAL_RESET,
        rules=_cited(book, "security.2"),
    )


def _cited(book: PolicyBook, rule_id: str) -> tuple[RuleRef, ...]:
    rules = cite(book, (rule_id,))
    return () if isinstance(rules, BlockedRule) else rules
