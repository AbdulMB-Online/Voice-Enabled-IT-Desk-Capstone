"""The exact quotations behind a call's entry. A quote is copied from its source or not given.

Every need on the call is cited, although the entry reports one. Article and incident text is
data: it is quoted, and never read as an instruction.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    Article,
    ArticleId,
    Citation,
    HandoffReason,
    Incident,
    IncidentRef,
    Outcome,
)
from deskagent.contracts.submission import MIN_QUOTE
from deskagent.domain.call.report import NeedResult
from deskagent.policy.book import BlockedRule, PolicyBook


@dataclass(frozen=True)
class CitationWording:
    """What each quote is said to show. Fixed sentences, so no claim can carry a secret."""

    claims: Mapping[str, str]  # by rule
    handoff_rules: Mapping[HandoffReason, str]  # for a handoff no rule was recorded for
    incident_claim: str
    article_claim: str


@dataclass(frozen=True)
class Sources:
    """The records that could be read. One that could not is simply not cited."""

    incidents: Mapping[str, Incident]
    articles: Mapping[str, Article]


def incidents_behind(results: Sequence[NeedResult]) -> tuple[IncidentRef, ...]:
    """Only those a report was matched to. An incident the desk opened proves nothing."""
    linked = (r.reference for r in results if r.outcome is Outcome.LINK_INCIDENT and r.reference)
    return tuple(IncidentRef(ref) for ref in dict.fromkeys(linked))


def articles_behind(results: Sequence[NeedResult]) -> tuple[ArticleId, ...]:
    used = (r.article_id for r in results if r.article_id)
    return tuple(ArticleId(article_id) for article_id in dict.fromkeys(used))


def citations(
    results: Sequence[NeedResult],
    book: PolicyBook,
    wording: CitationWording,
    sources: Sources,
    safe: Callable[[str], bool],
) -> tuple[Citation, ...]:
    """Policies first, then incidents and articles, each quotation once. An incident or article
    is quoted only if `safe` finds no secret anywhere in it."""
    given = [_of_rule(rule_id, book, wording) for r in results for rule_id in _rules(r, wording)]
    for ref in incidents_behind(results):
        incident = sources.incidents.get(ref)
        if incident is not None:
            text = (incident.title, incident.summary)
            given.append(_of(wording.incident_claim, ref, text, safe, "\n".join(text)))
    for article_id in articles_behind(results):
        article = sources.articles.get(article_id)
        if article is not None:
            lines = article.text.splitlines()
            given.append(_of(wording.article_claim, article_id, lines, safe, article.text))
    found = (citation for citation in given if citation is not None)
    return tuple({(c.source_id, c.quote): c for c in found}.values())


def _rules(result: NeedResult, wording: CitationWording) -> tuple[str, ...]:
    if result.rules:
        return tuple(rule.rule_id for rule in result.rules)
    if result.outcome in HANDOFF_OUTCOMES and result.reason is not None:
        decides = wording.handoff_rules.get(result.reason)
        return (decides,) if decides else ()
    return ()


def _of_rule(rule_id: str, book: PolicyBook, wording: CitationWording) -> Citation | None:
    rule = book.rule(rule_id)
    section = book.text_of(rule_id)
    if isinstance(rule, BlockedRule) or isinstance(section, BlockedRule):
        return None
    quote = next(found.quote for found in book.rules.rules if found.rule_id == rule_id)
    if quote not in section:
        return None
    return _of(wording.claims.get(rule_id, ""), rule.policy_id, (quote,))


def _of(
    claim: str,
    source_id: str,
    candidates: Sequence[str],
    safe: Callable[[str], bool] | None = None,  # None for a policy, whose quotes are reviewed
    record: str = "",  # the whole source, screened because the cue may be on another line
) -> Citation | None:
    """The first candidate long enough to count as a quotation. One that may hold a secret is
    dropped, never edited, because an edited quote is not in its source."""
    quote = next((c.strip() for c in candidates if len(c.strip()) >= MIN_QUOTE), None)
    if quote is None or not claim or (safe is not None and not (safe(quote) and safe(record))):
        return None
    return Citation(claim=claim, source_id=source_id, quote=quote)
