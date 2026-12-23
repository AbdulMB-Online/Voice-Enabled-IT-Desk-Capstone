"""DESK-AUTH-2026 section 6: a ticket the caller may not read is not read or discussed."""

from deskagent.contracts import CaseType, Count, HandOff, HandoffReason
from deskagent.domain.authority import Authority
from deskagent.domain.triage.rules import cite, hand_off
from deskagent.policy.book import BlockedRule, PolicyBook


def refuse_ticket(
    authority: Authority,
    book: PolicyBook,
    case_type: CaseType,
    need_number: Count,
    facts_revision: Count,
) -> HandOff:
    """Any answer but ALLOWED. The hand-off carries no detail of the ticket.

    A blocked rule drops the citation but not the refusal: failing to cite never opens a record.
    """
    if authority is Authority.ALLOWED:
        raise ValueError("an allowed caller is not refused")
    rules = cite(book, ("auth.6",))
    return hand_off(
        book,
        case_type,
        HandoffReason.NOT_AUTHORIZED,
        need_number,
        facts_revision,
        () if isinstance(rules, BlockedRule) else rules,
    )
