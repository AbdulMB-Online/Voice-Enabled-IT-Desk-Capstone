"""The test model that answers from what the call generator meant (VOI-26)."""

import asyncio
from typing import Any

import pytest

from deskagent.contracts import (
    Agent,
    CallContext,
    Contract,
    HeardText,
    ModelRole,
    RedactedText,
    Slot,
)
from deskagent.domain.conversation.answer_question import AnswerQuestion, AnswerRead
from deskagent.domain.conversation.reply_question import ReplyQuestion, ReplyRead
from deskagent.domain.conversation.step_question import StepQuestion, StepReply
from deskagent.domain.critic.question import Answer, ReviewReply
from deskagent.domain.removal import RemovalQuestion, RemovalReply, settled
from deskagent.domain.triage.security_question import SecurityQuestion, SecurityReply, Suspicion
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.ports import ModelUnavailable
from deskagent.ports.llm import ReplyT
from evals.policy_set import wording
from harness.answer_key import AnswerKey


def heard(text: str) -> dict[str, Any]:
    return {"text": text, "confidence": 0.9}


WORLD: dict[str, Any] = {
    "resources": {},
    "services": {"SVC-1": {"name": "Staff Mail"}, "SVC-2": {"name": "Team Diary"}},
    "employees": {
        "EMP-1": {"name": "Priya Nair", "employee_number": "E10001", "delegates": []},
        "EMP-2": {"name": "Sam Osei", "employee_number": "E10002", "delegates": []},
    },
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
        "CALL-5": {
            "truth": {"needs": []},
            "slots": {
                "scope": {"accept": ["3"], "say": [[heard("me and the pair behind me")]]},
                "service": {
                    "accept": ["res7", "svc2", "teamdiary"],
                    "say": [[heard("where my meetings show up")]],
                },
                "principal": {
                    "accept": ["e10001", "emp1", "priyanair"],
                    "say": [[heard("put it down for priya nair")], [heard("for pria nair")]],
                },
            },
        },
        "CALL-6": {
            "truth": {"needs": []},
            "slots": {"scope": {"accept": ["*"], "say": [[heard("me and the pair behind me")]]}},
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


STEPS_WORLD: dict[str, Any] = {
    **WORLD,
    "services": {"SVC-1": {"name": "Mail"}},
    "articles": {
        "KB-1": {
            "title": "Mail is stale",
            "service_id": "SVC-1",
            "text": "Symptom: nothing new appears.\nSteps:\n1. Sync the mailbox.",
            "_symptom": "stale",
        },
        "KB-2": {
            "title": "Mail is slow",
            "service_id": "SVC-1",
            "text": "Symptom: it crawls.\nSteps:\n1. Restart the laptop.",
            "_symptom": "slow",
        },
    },
    "scripts": {"CALL-1": {"fix_article": "KB-1", "truth": {"needs": []}}},
}


@pytest.mark.parametrize(
    ("step", "answer"),
    [("Sync the mailbox.", "fixed"), ("Restart the laptop.", "still_failing")],
)
def test_answer_key_a_step_fixes_only_when_its_article_is_the_one_that_does(
    step: str, answer: str
) -> None:
    question = StepQuestion(service="Mail", step=RedactedText(step), guesses=())
    context = CallContext(call_id="CALL-1", client=Agent.CONVERSATION)
    key = AnswerKey(STEPS_WORLD)

    told = asyncio.run(key.complete(context, ModelRole.CONVERSATION, "prompt", question, StepReply))

    assert told.answer == answer


class NewQuestion(Contract):
    pass


def test_answer_key_a_question_it_does_not_know_is_counted_as_its_own_fault() -> None:
    context = CallContext(call_id="CALL-1", client=Agent.CONVERSATION)
    key = AnswerKey(WORLD)

    with pytest.raises(ModelUnavailable):
        asyncio.run(
            key.complete(context, ModelRole.CONVERSATION, "prompt", NewQuestion(), NewQuestion)
        )

    assert key.broke == ["CALL-1: no answer for NewQuestion"]


REPLIES_WORLD: dict[str, Any] = {
    **WORLD,
    "utterances": {
        "confirm_yes": [{"text": "aye that is us", "confidence": 0.9}],
        "consent_yes": [{"text": "aye crack on", "confidence": 0.9}],
        "consent_no": [{"text": "best not", "confidence": 0.9}],
        "ack": [{"text": "mm", "confidence": 0.9}],
    },
}


@pytest.mark.parametrize(
    ("said", "meaning"),
    [
        ("aye that is us", "agrees"),
        ("aye crack on", "agrees"),
        ("best not", "refuses"),
        ("mm", "neither"),
        ("something else entirely", "neither"),
    ],
)
def test_answer_key_a_reply_means_what_the_generator_meant_by_it(said: str, meaning: str) -> None:
    guesses = (HeardText(text=RedactedText(said), confidence=1),)
    question = ReplyQuestion(question="Is that right?", said=(guesses,))
    context = CallContext(call_id="CALL-1", client=Agent.CONVERSATION)
    key = AnswerKey(REPLIES_WORLD)

    read = asyncio.run(key.complete(context, ModelRole.CONVERSATION, "p", question, ReplyRead))

    assert read.answer == meaning


@pytest.mark.parametrize(
    ("reason", "answer"),
    [
        (wording.OWNER_REMOVED[0], "owner"),
        (wording.NOT_OWNER_REMOVED[0], "not_owner"),
        ("Words the generator never writes", "unclear"),
    ],
    ids=["owner", "not-owner", "unknown"],
)
def test_answer_key_a_removal_means_what_the_generator_meant_by_it(
    reason: str, answer: str
) -> None:
    question = RemovalQuestion(reason=RedactedText(reason))
    context = CallContext(call_id="CALL-1", client=Agent.TRIAGE)
    key = AnswerKey(REPLIES_WORLD)

    read = asyncio.run(key.complete(context, ModelRole.TRIAGE, "p", question, RemovalReply))

    assert settled(read, reason) == answer


def value_of(asked: Slot, said: str, call_id: str = "CALL-5") -> str:
    question = AnswerQuestion(
        asked=asked,
        question="?",
        said=((HeardText(text=RedactedText(said), confidence=0.9),),),
        services=("Staff Mail", "Team Diary") if asked is Slot.SERVICE else (),
    )
    return ask(question, AnswerRead, call_id).value


@pytest.mark.parametrize(
    ("asked", "said", "value"),
    [
        (Slot.SCOPE, "me and the pair behind me", "3"),
        (Slot.SERVICE, "where my meetings show up", "Team Diary"),
        (Slot.PRINCIPAL, "put it down for priya nair", "priya nair"),
        (Slot.PRINCIPAL, "for pria nair", "pria nair"),  # as it was heard
    ],
)
def test_answer_no_rule_can_read_has_the_value_the_caller_meant(
    asked: Slot, said: str, value: str
) -> None:
    assert value_of(asked, said) == value


@pytest.mark.parametrize(
    ("asked", "value"),
    [(Slot.SCOPE, "unclear"), (Slot.SERVICE, "none"), (Slot.PRINCIPAL, "none")],
)
def test_answer_that_is_about_something_else_has_no_value(asked: Slot, value: str) -> None:
    assert value_of(asked, "hang on a moment") == value


def test_answer_has_no_value_when_the_generator_takes_any() -> None:
    assert value_of(Slot.SCOPE, "me and the pair behind me", "CALL-6") == "unclear"


def test_answer_to_a_question_the_caller_has_no_answer_for_has_no_value() -> None:
    assert value_of(Slot.SERVICE, "where my meetings show up", "CALL-6") == "none"
