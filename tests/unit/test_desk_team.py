"""The app's own agents, as the composition root makes them."""

from support.book import real_book
from support.gateway import GuardedWorld

from deskagent.adapters.no_model import NoModel
from deskagent.agents.conversation_config import load_settings
from deskagent.agents.critic import Critic
from deskagent.agents.critic_config import load_critic_config
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import DeskTeam
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.orchestration.team import CallSetup


def test_desk_team_has_no_agent_standing_in() -> None:
    assert DeskTeam.stand_ins == frozenset()


async def test_desk_team_gives_every_call_the_real_critic() -> None:
    world = await GuardedWorld().started()
    team = DeskTeam(
        load_triage_config(),
        load_settings(),
        load_spoken(),
        load_critic_config(),
        load_injection_signs(),
        NoModel(),
    )

    agents = team.for_call(CallSetup(world.call_id, world.ports, real_book(), 3))

    assert isinstance(agents.critic, Critic)
