"""Works one world with the app's own parts in this process, and has the client's checker score it.

The app is run here, not as its own program, so that a test model can be put where the real models
go. The service and the checker are the client's, each run as a program, as in any other run.
"""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from deskagent.adapters.files import create_run
from deskagent.agents.conversation_config import load_settings as load_conversation_settings
from deskagent.agents.critic_config import load_critic_config
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import DeskTeam, make_runner, open_backing, summary_drafter
from deskagent.contracts import RunInfo
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.ports import LLMPort
from deskagent.settings import Settings, load_settings
from harness.programs import HarnessError, checker, service


def run_world(data: Path, labels: Path, out: Path, llm: LLMPort) -> Mapping[str, Any]:
    """The checker's report on every call of the world, with its state and submission in `out`."""
    out.mkdir(parents=True)
    state, run_dir = out / "state.sqlite", out / "run"
    with service(data, state, out / "service.txt") as url:
        submission = asyncio.run(_work(url, run_dir, llm))
    report = checker(data, labels, submission, state, out)
    if report is None:
        raise HarnessError("the checker made no report: see checker.txt in the output folder")
    return report


async def _work(url: str, run_dir: Path, llm: LLMPort) -> Path:
    """The path of the submission."""
    loaded: Settings = load_settings(mode="offline", service_url=url)
    in_memory = loaded.database.model_copy(update={"url": None, "trace_reader_url": None})
    # One call at a time: ticket numbers follow the order of the writes, and the desk's secret
    # filter compares them with what was heard, so calls side by side would not repeat a result.
    in_turn = loaded.calls.model_copy(update={"at_once": 1})
    settings = loaded.model_copy(update={"database": in_memory, "calls": in_turn})
    team = DeskTeam(
        load_triage_config(),
        load_conversation_settings(),
        load_spoken(),
        load_critic_config(),
        load_injection_signs(),
        llm,
    )
    info = RunInfo(service_url=url, mode=settings.mode.value, stand_ins=())
    async with open_backing(settings) as backing:
        kept = create_run(run_dir, info)
        summaries = summary_drafter(settings.calls, llm)
        runner = await make_runner(settings, backing, team, kept, summaries)
        report = await runner.run(recover=False)
    entries = [entry.model_dump(mode="json") for entry in report.entries]
    submission = run_dir / "submissions.json"
    submission.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")
    return submission
