"""The test model that answers from what the call generator meant (VOI-26)."""

import asyncio
from typing import Any

import pytest

from deskagent.contracts import Agent, CallContext, Contract, ModelRole, RedactedText
from deskagent.domain.critic.question import Answer, ReviewReply
from deskagent.domain.triage.security_question import SecurityQuestion, SecurityReply, Suspicion
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.ports.llm import ReplyT
from harness.answer_key import AnswerKey

WORLD: dict[str, Any] = {
    "resources": {},
    "services": {},
    "employees": {},
    "incidents": {
        "INC-1": {"title": "Print jobs", "summary": "Jobs stay queued.", "_symptom": "stuck"},
    },
    "articles": {
        "KB-1": {
            "title": "Mail is stale",
            "text": "Applies to: all.\nSymptom: nothing new appears.\nSteps:\n1. Sync.",
            "_symptom": "stale",
        },
    },
    "scripts": {
        "CALL-1": {"truth": {"needs": [{"need": "problem", "symptom": "save"}]}},
        "CALL-2": {
            "truth": {"needs": [{"need": "access"}, {"need": "compromise"}]},
            "interrupt": [{"text": "a sign in prompt i did not start", "confidence": 0.9}],
        },
        "CALL-4": {"truth": {"needs": [{"need": "problem", "symptom": "stale"}]}},
        "CALL-3": {
            "truth": {
                "needs": [
                    {"need": "problem", "symptom": "slow"},
                    {"need": "problem", "symptom": "audio"},
                ]
            },
            "opening": [{"text": "ledger crawls and huddle is silent", "confidence": 0.9}],
            "slots": {
                "symptom": {
                    "say": [
                        [{"text": "ledger takes forever to load", "confidence": 0.9}],
                        [{"text": "there is no sound in huddle", "confidence": 0.9}],
                    ],
                    "correct": [],
                }
            },
        },
    },
}


def ask(data: Contract, reply: type[ReplyT], call_id: str = "CALL-1") -> ReplyT:
    context = CallContext(call_id=call_id, client=Agent.TRIAGE)
    return asyncio.run(AnswerKey(WORLD).complete(context, ModelRole.TRIAGE, "prompt", data, reply))


def symptom_code(text: str, call_id: str = "CALL-1") -> str:
    question = SymptomQuestion(text=RedactedText(text), codes=("save_failure",))
    return ask(question, SymptomReply, call_id).code


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("it will not keep my edits", "save_failure"),
        ("Print jobs. Jobs stay queued.", "jobs_not_processed"),
        ("Mail is stale. nothing new appears.", "missing_updates"),
    ],
)
def test_symptom_of_the_caller_an_incident_or_an_article_is_coded(text: str, code: str) -> None:
    assert symptom_code(text) == code


def test_symptom_of_a_two_fault_call_is_the_one_the_words_are_closest_to() -> None:
    assert symptom_code("there is no sound in huddle", "CALL-3") == "no_audio"


@pytest.mark.parametrize(
    ("incident", "answer"),
    [
        ("Print jobs. Jobs stay queued.", Likeness.DIFFERENT),
        ("Mail is stale. nothing new appears.", Likeness.SAME),
    ],
)
def test_comparison_is_by_the_two_codes(incident: str, answer: Likeness) -> None:
    pair = SymptomPair(caller=RedactedText("old mail only"), incident=RedactedText(incident))

    assert ask(pair, SameSymptomReply, "CALL-4").answer is answer


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("a sign in prompt i did not start", Suspicion.YES),
        ("i need access to magnet rock", Suspicion.NO),
    ],
)
def test_only_the_words_about_the_compromise_are_suspected(text: str, answer: Suspicion) -> None:
    question = SecurityQuestion(text=RedactedText(text))

    assert ask(question, SecurityReply, "CALL-2").answer is answer


def test_review_approves_what_the_code_checks_passed() -> None:
    assert ask(Contract(), ReviewReply).answer is Answer.APPROVE


def test_a_fault_in_the_key_itself_is_remembered() -> None:
    key = AnswerKey(WORLD)
    context = CallContext(call_id="CALL-UNKNOWN", client=Agent.TRIAGE)
    question = SecurityQuestion(text=RedactedText("x"))

    with pytest.raises(KeyError):
        asyncio.run(key.complete(context, ModelRole.TRIAGE, "p", question, SecurityReply))

    assert key.broke == ["CALL-UNKNOWN: KeyError"]
