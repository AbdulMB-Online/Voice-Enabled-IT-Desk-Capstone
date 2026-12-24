"""The Conversation agent: the only one that speaks to the caller (VOI-14)."""

from deskagent.agents.agreeing import WriteAsker
from deskagent.agents.conversation import Conversation
from deskagent.agents.getting_details import DetailGetter
from deskagent.agents.replies import gone
from deskagent.agents.spoken_config import Spoken
from deskagent.agents.wording import Wording
from deskagent.contracts import (
    Agent,
    AgreeToWrite,
    CallContext,
    CallEnding,
    CallFacts,
    CallOpening,
    GetDetail,
    Goal,
    GoalEnd,
    GoalResult,
)
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.ports import AgentPorts, LLMPort


class TalkingConversation:
    def __init__(
        self, ports: AgentPorts, llm: LLMPort, settings: ConversationSettings, spoken: Spoken
    ) -> None:
        self._reader = reader = Conversation.for_call(ports, llm, settings)
        self._line = ports.line
        self._wording = wording = Wording(ports, spoken)
        self._details = DetailGetter(ports, reader, wording)
        self._writes = WriteAsker(ports, reader, wording)

    async def open(self, opening: CallOpening) -> CallFacts:
        context = CallContext(call_id=opening.call_id, client=Agent.CONVERSATION)
        return (await self._reader.open(context, opening)).facts

    async def pursue(self, goal: Goal, facts: CallFacts) -> GoalResult:
        if isinstance(goal, GetDetail):
            return await self._details.get(goal, facts)
        if isinstance(goal, AgreeToWrite):
            return await self._writes.agree(goal, facts)
        return GoalResult(end=GoalEnd.GAVE_UP, facts=facts)

    async def finish(self, ending: CallEnding, facts: CallFacts) -> None:
        context = CallContext(call_id=facts.call_id, client=Agent.CONVERSATION)
        for turn in await self._wording.ending(context, ending.needs):
            if gone(await self._line.say(turn)) is GoalEnd.HUNG_UP:
                return
