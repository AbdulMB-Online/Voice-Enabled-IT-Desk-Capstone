"""Works one world with the app's own parts in this process, and has the client's checker score it.

The app is run here, not as its own program, so that a test model can be put where the real models
go. The service and the checker are the client's, each run as a program, as in any other run.
"""

import asyncio
import json
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import patch

from deskagent import bootstrap
from deskagent.adapters.files import create_run
from deskagent.adapters.postgres import init_database, open_stores
from deskagent.agents.conversation_config import load_settings as load_conversation_settings
from deskagent.agents.critic_config import load_critic_config
from deskagent.agents.spoken_config import load_spoken
from deskagent.agents.triage_config import load_triage_config
from deskagent.bootstrap import DeskTeam, make_runner, open_backing, summary_drafter
from deskagent.contracts import RunInfo
from deskagent.guardrails.injection_config import load_injection_signs
from deskagent.ports import LLMPort
from deskagent.settings import Settings, load_settings
from harness.faults import FaultyDatabase
from harness.programs import HarnessError, checker, service

# Stands in front of the service: given its address, the address the app is to use.
Through = Callable[[str], AbstractContextManager[str]]
_SHORT = 0.001  # seconds
_PROBE_AFTER = 0.05


def run_world(
    data: Path,
    labels: Path,
    out: Path,
    llm: LLMPort,
    *,
    through: Through = nullcontext,
    quick: bool = False,
    database: FaultyDatabase | None = None,
) -> Mapping[str, Any]:
    """The checker's report on every call of the world, with its state and submission in `out`.

    `through` puts something between the app and the service. With `quick`, the app's waits
    after a failure are cut short, which changes how long a run takes and nothing it may do.
    With `database`, the configured PostgreSQL holds the records, and can be taken away.
    """
    out.mkdir(parents=True)
    state, run_dir = out / "state.sqlite", out / "run"
    with (
        service(data, state, out / "service.txt") as url,
        through(url) as seen,
        _breakable(database),
    ):
        submission = asyncio.run(_work(seen, run_dir, llm, quick, database is not None))
    report = checker(data, labels, submission, state, out)
    if report is None:
        raise HarnessError("the checker made no report: see checker.txt in the output folder")
    return report


async def _work(url: str, run_dir: Path, llm: LLMPort, quick: bool, database: bool) -> Path:
    """The path of the submission."""
    loaded: Settings = load_settings(mode="offline", service_url=url)
    # One call at a time: ticket numbers follow the order of the writes, and the desk's secret
    # filter compares them with what was heard, so calls side by side would not repeat a result.
    in_turn = loaded.calls.model_copy(update={"at_once": 1})
    settings = loaded.model_copy(update={"calls": in_turn})
    if not database:
        in_memory = loaded.database.model_copy(update={"url": None, "trace_reader_url": None})
        settings = settings.model_copy(update={"database": in_memory})
    elif not settings.database.in_use:
        raise HarnessError("no database is configured: use make chaos-db")
    else:
        await init_database(settings.database)
    if quick:
        settings = _without_waits(settings)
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
        if backing.trace_file is not None:
            backing.trace_file.start(kept.traces)
        summaries = summary_drafter(settings.calls, llm)
        runner = await make_runner(settings, backing, team, kept, summaries)
        report = await runner.run(recover=False)
    entries = [entry.model_dump(mode="json") for entry in report.entries]
    submission = run_dir / "submissions.json"
    submission.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")
    return submission


def _without_waits(settings: Settings) -> Settings:
    short = {"base_seconds": _SHORT, "cap_seconds": _SHORT}
    service_, database = settings.service, settings.database
    reads = service_.reads.model_copy(
        update={"backoff": service_.reads.backoff.model_copy(update=short)}
    )
    operations = database.operations.model_copy(
        update={"backoff": database.operations.backoff.model_copy(update=short)}
    )
    return settings.model_copy(
        update={
            "service": service_.model_copy(
                update={
                    "reads": reads,
                    "resend": service_.resend.model_copy(update=short),
                    "breaker": service_.breaker.model_copy(update={"open_seconds": _PROBE_AFTER}),
                }
            ),
            "database": database.model_copy(
                update={
                    "operations": operations,
                    "breaker": database.breaker.model_copy(update={"open_seconds": _PROBE_AFTER}),
                }
            ),
        }
    )


def _breakable(database: FaultyDatabase | None) -> AbstractContextManager[object]:
    """The app opens its own stores, so the fault is put where it connects."""
    if database is None:
        return nullcontext()
    return patch.object(bootstrap, "open_stores", partial(open_stores, between=database.between))
