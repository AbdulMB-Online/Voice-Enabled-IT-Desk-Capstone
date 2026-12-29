"""Works a whole queue with the real Conversation, spoken to by the mock service's own callers.

Every agent is the app's own. Unless another is given, the Critic's model says yes to whatever its
code checks pass.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from deskagent.adapters.files import create_run
from deskagent.agents.conversation_config import load_settings as load_conversation_settings
from deskagent.agents.critic import Critic
from deskagent.agents.identity import Identity
from deskagent.agents.plugged_in import PluggedInTicket, PluggedInTriage
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.talking import TalkingConversation
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import Backing, make_runner, open_backing
from deskagent.contracts import Agent
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import LLMPort
from deskagent.settings import Settings, load_settings
from support.call_agents import ScriptedTeam
from support.critic import CONFIG, SaysYes
from support.stores import INFO


async def work_all(
    url: str,
    folder: Path,
    model_for: Callable[[str], LLMPort],
    critic: LLMPort | None = None,
    before_the_calls: Callable[[], None] = lambda: None,
    line: Callable[[Settings, Backing], Backing] = lambda _, backing: backing,
) -> list[dict[str, Any]]:
    def the_agents(setup: CallSetup) -> CallAgents:
        ports_for, llm = setup.ports_for, model_for(setup.call_id)
        return CallAgents(
            conversation=TalkingConversation(
                ports_for(Agent.CONVERSATION),
                llm,
                load_conversation_settings(),
                load_spoken(),
                load_triage_config().security,
                load_injection_signs(),
            ),
            identity=Identity(ports_for(Agent.IDENTITY)),
            triage=PluggedInTriage(ports_for(Agent.TRIAGE), llm, load_triage_config(), setup.book),
            ticket=PluggedInTicket(ports_for(Agent.TICKET), setup.call_id, setup.book),
            critic=Critic(ports_for(Agent.CRITIC), critic or SaysYes(), CONFIG, setup.book),
        )

    settings = load_settings(mode="offline", service_url=url)
    async with open_backing(settings) as backing:
        kept = create_run(folder, INFO)
        runner = await make_runner(
            settings, line(settings, backing), ScriptedTeam(the_agents), kept
        )
        before_the_calls()
        report = await runner.run(recover=False)
    return [entry.model_dump(mode="json") for entry in report.entries]
