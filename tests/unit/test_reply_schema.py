"""A reply shape as both providers accept it. Our own contract still checks what comes back."""

from typing import Literal

import pytest

from deskagent.adapters.llm.reply_schema import strict_schema
from deskagent.agents.caller_reading import CallerWords
from deskagent.contracts import Contract, Token
from deskagent.domain.conversation.answer_question import AnswerRead
from deskagent.domain.removal import RemovalReply
from deskagent.domain.triage.symptom import SameSymptomReply

UNSUPPORTED = {"default", "title", "minLength", "maxLength", "pattern", "minItems", "maxItems"}


class Reply(Contract):
    code: Token
    kind: Literal["a"] = "a"
    note: str | None = None


def nodes(schema: object) -> list[dict[str, object]]:
    if isinstance(schema, list):
        return [found for item in schema for found in nodes(item)]
    if not isinstance(schema, dict):
        return []
    return [schema, *(found for item in schema.values() for found in nodes(item))]


def test_strict_schema_requires_every_field_and_drops_what_providers_refuse() -> None:
    assert strict_schema(Reply) == {
        "type": "object",
        "properties": {
            "code": {"type": "string"},
            "kind": {"type": "string", "enum": ["a"]},
            "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        },
        "required": ["code", "kind", "note"],
        "additionalProperties": False,
    }


@pytest.mark.parametrize("shape", [AnswerRead, CallerWords, RemovalReply, SameSymptomReply])
def test_strict_schema_of_a_real_reply_uses_only_supported_keywords(shape: type[Contract]) -> None:
    objects = [node for node in nodes(strict_schema(shape)) if node.get("type") == "object"]

    assert [node for node in objects if set(node["required"]) != set(node["properties"])] == []  # type: ignore[call-overload]


def test_strict_schema_keeps_a_field_named_like_a_keyword() -> None:
    class Titled(Contract):
        title: str

    assert strict_schema(Titled)["required"] == ["title"]


@pytest.mark.parametrize("shape", [AnswerRead, CallerWords, RemovalReply, SameSymptomReply])
def test_strict_schema_has_no_unsupported_keyword(shape: type[Contract]) -> None:
    used = {keyword for node in nodes(strict_schema(shape)) for keyword in node}

    assert used & UNSUPPORTED == set()
