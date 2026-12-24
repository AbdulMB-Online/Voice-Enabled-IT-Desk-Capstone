"""Names spoken in the build set lead to the answers its call scripts accept (VOI-13)."""

import pytest
from support.loader import load_build_set
from support.spoken_answers import SpokenAnswer, plain, spoken_answers

from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import Agent, CallContext, CallId
from deskagent.domain.conversation.names import Match

WORKSPACES = spoken_answers("resource")
# Recognizers confuse names that are both real, so only the read-back can settle those.
SMALLEST_SHARE_RIGHT_FIRST = 0.98


@pytest.fixture(scope="module")
def finder() -> NameFinder:
    ports = fake_ports(FakeDesk(load_build_set()))
    return NameFinder(ports.catalog, ports.directory, load_settings().names)


async def find(finder: NameFinder, answer: SpokenAnswer) -> tuple[Match, ...]:
    context = CallContext(call_id=CallId(answer.call_id), client=Agent.CONVERSATION)
    return await finder.resources(context, answer.guesses)


@pytest.mark.parametrize("answer", WORKSPACES, ids=lambda a: f"{a.call_id}-{a.ask}")
async def test_name_finder_accepted_workspace_is_among_the_matches(
    finder: NameFinder, answer: SpokenAnswer
) -> None:
    assert answer.accepted & {plain(match.name) for match in await find(finder, answer)}


async def test_name_finder_accepted_workspace_is_nearly_always_first(finder: NameFinder) -> None:
    firsts = [(answer, (await find(finder, answer))[:1]) for answer in WORKSPACES]
    right = [a for a, first in firsts if first and plain(first[0].name) in a.accepted]

    assert len(right) / len(WORKSPACES) >= SMALLEST_SHARE_RIGHT_FIRST
