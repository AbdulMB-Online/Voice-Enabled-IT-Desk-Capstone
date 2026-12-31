"""A model that only says what a reply meant (VOI-34). Every other question goes unanswered."""

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.domain.conversation.reply_question import ReplyMeaning, ReplyQuestion, ReplyRead
from deskagent.ports import ModelUnavailable
from deskagent.ports.llm import ReplyT


class ReplyModel:
    def __init__(self, meaning: ReplyMeaning) -> None:
        self._meaning = meaning
        self.asked: list[ReplyQuestion] = []

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        if not isinstance(data, ReplyQuestion):
            raise ModelUnavailable
        self.asked.append(data)
        return reply.model_validate(ReplyRead(answer=self._meaning).model_dump())
