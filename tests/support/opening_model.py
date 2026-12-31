"""Stands in for the model that picks the words out of a caller's opening, on some calls."""

from dataclasses import dataclass

from deskagent.adapters.no_model import NoModel
from deskagent.agents.caller_reading import CallerWords, ReadCaller
from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.domain.triage.symptom import SymptomPair, SymptomQuestion
from deskagent.ports import LLMPort, ModelUnavailable
from deskagent.ports.llm import ReplyT
from support.incident_facts import CALLER_SAID, AnswerKey
from support.triage_facts import DATASET

# What the model would copy out of each opening.
OPENINGS = {
    "CALL-B001": {"ticket_ref": "2 3 1 0"},  # a note added
    "CALL-B011": {"resource": "lark spare glen", "access_level": "read only"},  # misheard name
    "CALL-B032": {"ticket_ref": "one nine eight eight"},  # misheard ticket number
    "CALL-B123": {
        "resource": "clover court",
        "access_level": "read only",
        "deadline": "four thirty pm",
    },
    "CALL-B143": {"ticket_ref": "four one three one"},  # interrupts: another ticket
    "CALL-B148": {"resource": "teaser port", "access_level": "read only"},  # corrects it twice
    "CALL-B179": {"ticket_ref": "three nine three oh"},  # employee number by keypad
    "CALL-B203": {"ticket_ref": "one three seven five"},  # interrupts to cancel the note
    "CALL-B205": {"ticket_ref": "four four three eight"},  # interrupts: wrong ticket
    "CALL-B213": {"ticket_ref": "four nine six nine"},  # says no to the note
    "CALL-B329": {"resource": "juniper gate", "access_level": "read only"},  # wrong workspace
    "CALL-B099": {"ticket_ref": "three one oh nine"},  # silent once
    "CALL-B103": {"resource": "dorado port", "access_level": "read only"},  # silent once
    "CALL-B184": {"resource": "magnet rock", "access_level": "read only"},  # a compromise, midway
    # Shared problems. The caller interrupts to change the building or the count.
    "CALL-B040": {"service": "team diary", "symptom": "will not let me save my changes"},
    "CALL-B046": {
        "service": "clockwork timesheets",
        "symptom": "i get an error whenever i save",
    },
    "CALL-B316": {"service": "campus air", "symptom": "i keep losing campus air for a moment"},
}


@dataclass
class OpeningModel:
    """Copies the caller's words out of one opening, and sorts the symptom for Triage."""

    call_id: str

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        said = OPENINGS[self.call_id]
        if isinstance(data, ReadCaller):
            if data.asked is not None:
                raise ModelUnavailable
            statement = data.guesses[0].text
            words = CallerWords.model_validate({"needs": [{"statement": statement, **said}]})
            return reply.model_validate(words.model_dump())
        # Triage sorts the sentence the symptom was said in, not only the words copied out.
        if isinstance(data, SymptomQuestion) and said.get("symptom", data.text + "?") in data.text:
            data = data.model_copy(update={"text": CALLER_SAID})
        if isinstance(data, SymptomPair):
            data = data.model_copy(update={"caller": CALLER_SAID})
        symptom = DATASET["scripts"][self.call_id]["truth"]["needs"][0].get("symptom")
        if symptom is None:
            raise ModelUnavailable
        return await AnswerKey(symptom).complete(context, role, prompt, data, reply)


def opening_model(call_id: str) -> LLMPort:
    return OpeningModel(call_id) if call_id in OPENINGS else NoModel()
