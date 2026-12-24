"""A small desk and ready-made speech for the Conversation tests."""

from datetime import datetime

from deskagent.adapters.fake import FakeDesk, FakeWorld, ScriptedLLM, fake_ports
from deskagent.agents.conversation import Conversation
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.detail_reader import DetailReader
from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    CallOpening,
    Channel,
    HeardReply,
    HeardSpeech,
    HeardText,
    RedactedText,
)

CONTEXT = CallContext(call_id=CallId("CALL-1"), client=Agent.CONVERSATION)
STARTED = datetime(2026, 11, 9, 9, 0)


def _workspace(number: int, name: str) -> dict[str, object]:
    return {
        "resource_id": f"RES-{number}",
        "name": name,
        "service_id": "SVC-1",
        "owner_id": "EMP-1",
        "access_levels": ["read-only"],
        "migration_wave": 1,
    }


def _person(number: int, name: str) -> dict[str, object]:
    return {
        "employee_id": f"EMP-{number}",
        "employee_number": f"E1000{number}",
        "name": name,
        "site_id": "SITE-1",
        "building_id": "BLD-1",
        "department": "d",
        "title": "t",
    }


WORLD = FakeWorld.model_validate(
    {
        "sites": [
            {"site_id": "SITE-1", "name": "Silverdale"},
            {"site_id": "SITE-2", "name": "Corrievale"},
        ],
        "buildings": [
            {"building_id": "BLD-1", "name": "Potter House", "site_id": "SITE-1"},
            {"building_id": "BLD-2", "name": "Porter House", "site_id": "SITE-1"},
        ],
        "services": [
            {"service_id": f"SVC-{n}", "name": name, "depends_on": [], "owner_group": "GRP-1"}
            for n, name in ((1, "Project Workspaces"), (2, "Staff Mail"))
        ],
        "resources": [
            _workspace(1, "Larkspur Glen"),
            _workspace(2, "Juniper Lane"),
            _workspace(3, "Juniper Plane"),
            _workspace(4, "Twin Peak"),
            _workspace(5, "Twin Peak"),
        ],
        "employees": [_person(1, "Leila Calloway"), _person(2, "Sam Osei")],
    }
)


def heard(text: str, confidence: float = 0.9) -> HeardText:
    return HeardText(text=RedactedText(text), confidence=confidence)


def speech(*guesses: str | HeardText, barge_in: bool = False) -> HeardSpeech:
    nbest = tuple(heard(guess) if isinstance(guess, str) else guess for guess in guesses)
    return HeardSpeech(barge_in=barge_in, nbest=nbest)


def reply(*guesses: str | HeardText, turn: int = 2) -> HeardReply:
    return HeardReply(turn=turn, events=(speech(*guesses),))


def opening(*guesses: str | HeardText) -> CallOpening:
    events = (speech(*guesses),) if guesses else ()
    return CallOpening(
        call_id=CONTEXT.call_id, started_at=STARTED, channel=Channel.PHONE, events=events
    )


def opening_of(*utterances: str) -> CallOpening:
    """An opening said in several parts, each heard one way."""
    events = tuple(speech(utterance) for utterance in utterances)
    return opening().model_copy(update={"events": events})


def facts_with_one_need(statement: str = "i need some help") -> CallFacts:
    return CallFacts.model_validate(
        {
            "call_id": CONTEXT.call_id,
            "revision": 1,
            "channel": Channel.PHONE,
            "started_at": STARTED,
            "needs": [{"number": 1, "statement": statement}],
        }
    )


def reader() -> DetailReader:
    ports = fake_ports(FakeDesk(WORLD))
    settings = load_settings()
    finder = NameFinder(ports.catalog, ports.directory, settings.names)
    return DetailReader(finder, ports.directory, settings)


def conversation(llm: ScriptedLLM) -> Conversation:
    return Conversation(reader(), llm, load_settings())
