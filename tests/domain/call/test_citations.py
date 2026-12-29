"""Every quote is copied from the source that decided the call, or not given at all."""

from datetime import datetime

import pytest
from support.book import real_book

from deskagent.agents.citation_config import load_citation_wording
from deskagent.contracts import (
    Article,
    ArticleStatus,
    CaseType,
    Citation,
    HandoffReason,
    Incident,
    IncidentStatus,
    Outcome,
    RuleRef,
)
from deskagent.domain.call.citations import Sources, articles_behind, citations, incidents_behind
from deskagent.domain.call.report import NeedResult
from deskagent.guardrails.model_input import safe_to_quote

WORDING = load_citation_wording()
INCIDENT = Incident(
    incident_ref="INC-100",
    title="Timesheet Engine: save errors at Marlow Quay",
    sites=("SITE-22",),
    opened_at=datetime(2026, 7, 10, 15, 25),
    status=IncidentStatus.OPEN,
    summary="Reading works, but changes are refused when users save.",
    owner_group="GRP-BUSINESS",
)
ARTICLE = Article(
    kb_id="KB-8381",
    title="Huddle disconnections",
    service_id="SVC-MEET",
    status=ArticleStatus.CURRENT,
    text="Applies to: laptops on the Classic image.\nSteps:\n1. Restart the media service.",
)
SOURCES = Sources(incidents={"INC-100": INCIDENT}, articles={"KB-8381": ARTICLE})


def _rules(*rule_ids: str) -> tuple[RuleRef, ...]:
    found = tuple(real_book().rule(rule_id) for rule_id in rule_ids)
    assert all(isinstance(rule, RuleRef) for rule in found)
    return found  # type: ignore[return-value]


def _result(**more: object) -> NeedResult:
    given = {"outcome": Outcome.STATUS_ONLY, "case_type": CaseType.STATUS_FOLLOWUP} | more
    return NeedResult(**given)  # type: ignore[arg-type]


def _cite(*results: NeedResult, sources: Sources = SOURCES) -> tuple[Citation, ...]:
    return citations(results, real_book(), WORDING, sources, safe_to_quote)


def _source_ids(*results: NeedResult) -> list[str]:
    return [citation.source_id for citation in _cite(*results)]


def test_citations_of_a_rule_quote_its_policy_word_for_word() -> None:
    (given,) = _cite(_result(rules=_rules("records.1")))

    assert given == Citation(
        claim=WORDING.claims["records.1"],
        source_id="DESK-RECORDS-2026",
        quote="Read the current ticket and tell the caller its state and who owns the next step.",
    )


def test_citations_of_two_needs_cover_both() -> None:
    results = (_result(rules=_rules("records.1")), _result(rules=_rules("access.1")))

    assert _source_ids(*results) == ["DESK-RECORDS-2026", "DESK-ACCESS-2026"]


def test_citations_of_a_rule_two_needs_share_are_given_once() -> None:
    results = (_result(rules=_rules("records.1")), _result(rules=_rules("records.1")))

    assert _source_ids(*results) == ["DESK-RECORDS-2026"]


def test_citations_of_a_linked_report_quote_the_incident_title() -> None:
    (given,) = _cite(_result(outcome=Outcome.LINK_INCIDENT, reference="INC-100"))

    assert (given.source_id, given.quote) == ("INC-100", INCIDENT.title)


def test_citations_of_an_article_quote_its_first_long_line() -> None:
    (given,) = _cite(_result(outcome=Outcome.RESOLVED_SELF_HELP, article_id="KB-8381"))

    assert (given.source_id, given.quote) == (
        "KB-8381",
        "Applies to: laptops on the Classic image.",
    )


def test_citations_of_a_source_that_was_not_read_are_left_out() -> None:
    result = _result(outcome=Outcome.LINK_INCIDENT, reference="INC-100")

    assert _cite(result, sources=Sources(incidents={}, articles={})) == ()


def test_citations_of_a_changed_policy_section_are_left_out() -> None:
    book = real_book(reword=("DESK-RECORDS-2026", "1"))
    result = _result(rules=_rules("records.1"))

    assert citations((result,), book, WORDING, SOURCES, safe_to_quote) == ()


@pytest.mark.parametrize(
    ("reason", "source_id"),
    [
        (HandoffReason.VERIFICATION_DENIED, "DESK-AUTH-2026"),
        (HandoffReason.VERIFICATION_UNAVAILABLE, "DESK-AUTH-2026"),
        (HandoffReason.NO_RESPONSE, "DESK-VOICE-2026"),
        (HandoffReason.SUSPECTED_COMPROMISE, "DESK-SECURITY-2026"),
    ],
)
def test_citations_of_a_handoff_without_rules_follow_its_reason(
    reason: HandoffReason, source_id: str
) -> None:
    result = _result(outcome=Outcome.SECURE_HANDOFF, reason=reason)

    assert _source_ids(result) == [source_id]


@pytest.mark.parametrize(
    "reason",
    [HandoffReason.CANNOT_DECIDE, HandoffReason.DEPENDENCY_DOWN, HandoffReason.CRITIC_REFUSED],
)
def test_citations_of_a_handoff_no_policy_decides_are_empty(reason: HandoffReason) -> None:
    assert _cite(_result(outcome=Outcome.SECURE_HANDOFF, reason=reason)) == ()


def test_incidents_behind_names_only_the_reports_that_were_linked() -> None:
    results = (
        _result(outcome=Outcome.LINK_INCIDENT, reference="INC-100"),
        _result(outcome=Outcome.OPEN_INCIDENT, reference="INC-900"),
    )

    assert incidents_behind(results) == ("INC-100",)


def test_articles_behind_names_each_article_once() -> None:
    results = (_result(article_id="KB-8381"), _result(article_id="KB-8381"))

    assert articles_behind(results) == ("KB-8381",)


@pytest.mark.parametrize("rule", real_book().rules.rules, ids=lambda rule: rule.rule_id)
def test_wording_has_a_claim_for_every_rule(rule: object) -> None:
    assert rule.rule_id in WORDING.claims  # type: ignore[attr-defined]


def test_citations_of_a_source_holding_a_secret_are_left_out() -> None:
    leaky = INCIDENT.model_copy(
        update={"title": "Sign-in", "summary": "Temporary password is Falcon88!"}
    )
    result = _result(outcome=Outcome.LINK_INCIDENT, reference="INC-100")

    assert _cite(result, sources=Sources(incidents={"INC-100": leaky}, articles={})) == ()


@pytest.mark.parametrize(
    "text",
    [
        "Your temporary password is below.\nFalcon88! Use it once at first sign-in",
        "Falcon88! Use it once at first sign-in\nThis is the temporary password.",
    ],
    ids=["cue_before", "cue_after"],
)
def test_citations_of_a_record_naming_a_secret_elsewhere_are_left_out(text: str) -> None:
    leaky = ARTICLE.model_copy(update={"text": text})
    result = _result(outcome=Outcome.RESOLVED_SELF_HELP, article_id="KB-8381")

    assert _cite(result, sources=Sources(incidents={}, articles={"KB-8381": leaky})) == ()


def test_citations_of_a_record_about_passwords_with_no_value_are_given() -> None:
    text = (
        "Applies to: laptops on the Classic image.\n"
        "Ask the caller to sign in with their password, as KB-8381 says."
    )
    plain = ARTICLE.model_copy(update={"text": text})
    result = _result(outcome=Outcome.RESOLVED_SELF_HELP, article_id="KB-8381")

    assert len(_cite(result, sources=Sources(incidents={}, articles={"KB-8381": plain}))) == 1
