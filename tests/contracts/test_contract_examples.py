"""The examples tell CALL-B011 from start to finish: a misheard workspace, then a new request."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter

from deskagent import contracts
from deskagent.contracts import (
    AGENT_TURN,
    CALLER_EVENT,
    DECISION,
    CallFacts,
    Confirmation,
    CriticVerdict,
    IdentityResult,
    Proceed,
    Receipt,
    ResolutionStep,
    SubmissionEntry,
    WriteProposal,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = Path(contracts.__file__).parent / "examples"
SHAPES: dict[str, TypeAdapter[Any]] = {
    "agent_turn": AGENT_TURN,
    "call_facts": TypeAdapter(CallFacts),
    "caller_event": CALLER_EVENT,
    "confirmation": TypeAdapter(Confirmation),
    "critic_verdict": TypeAdapter(CriticVerdict),
    "decision": DECISION,
    "identity_result": TypeAdapter(IdentityResult),
    "receipt": TypeAdapter(Receipt),
    "resolution_step": TypeAdapter(ResolutionStep),
    "submission_entry": TypeAdapter(SubmissionEntry),
    "write_proposal": TypeAdapter(WriteProposal),
}


def load(name: str) -> Any:
    return SHAPES[name].validate_json((EXAMPLES / f"{name}.json").read_bytes())


def test_every_example_file_has_a_contract_and_every_contract_an_example() -> None:
    assert sorted(path.stem for path in EXAMPLES.glob("*.json")) == sorted(SHAPES)


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_example_is_accepted_by_its_contract(name: str) -> None:
    assert load(name) is not None


def test_example_caller_agreed_to_the_write_that_was_proposed() -> None:
    assert load("confirmation").action_fingerprint == load("write_proposal").action.fingerprint


def test_example_critic_approved_the_write_that_was_proposed() -> None:
    assert load("critic_verdict").proposal_fingerprint == load("write_proposal").fingerprint


def test_example_receipt_is_for_the_write_that_was_proposed() -> None:
    assert load("receipt").action_fingerprint == load("write_proposal").action.fingerprint


def test_example_decision_plans_the_write_that_was_proposed() -> None:
    decision = load("decision")

    assert isinstance(decision, Proceed) and decision.write == load("write_proposal").action


@pytest.mark.parametrize("name", ["confirmation", "write_proposal"])
def test_example_is_based_on_the_current_facts(name: str) -> None:
    assert load(name).facts_revision == load("call_facts").revision


def test_example_citations_are_quoted_word_for_word_from_the_policy() -> None:
    quotes = [(c.source_id, c.quote) for c in load("submission_entry").citations]

    assert quotes and all(
        quote in (ROOT / "data/policies" / f"{source}.md").read_text(encoding="utf-8")
        for source, quote in quotes
    )
