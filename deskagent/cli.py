"""Command line entry point."""

import argparse
import asyncio
import json
import logging
import shutil
import sys
from collections.abc import Sequence
from datetime import datetime
from functools import partial
from pathlib import Path
from uuid import uuid4

from deskagent.bootstrap import (
    DatabaseNotReady,
    DeskTeam,
    ModelsNotReady,
    PhoenixUse,
    UnknownCall,
    bootstrap,
    browser_voice,
    check_models,
    init_database,
    load_into_phoenix,
    read_call_openings,
    watch_dashboard,
    work_live_call,
    work_queue,
    write_dashboard,
)
from deskagent.contracts import CallId
from deskagent.observability.dashboard.config import DashboardConfigError
from deskagent.observability.model_report import ModelUse
from deskagent.observability.persistence_report import RunHistory
from deskagent.orchestration.queue_runner import QueueAlreadyWorked
from deskagent.ports import PortError, RunFolderError
from deskagent.settings import ConfigError, Settings, load_settings, ready_for_live_calls

UNCONFIRMED = "unconfirmed_handoffs.json"  # in the run folder
DASHBOARD = "dashboard.html"  # in the run folder
EXIT_UNFINISHED = 1  # a call has no result or is still open, or --out could not be written
EXIT_BAD_CONFIG = 2  # nothing was worked
EXIT_STOPPED = 130  # Ctrl-C, as a shell reports it
_PLACES = {"first": 0, "backup": 1}  # in the list of Conversation's models


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse(argv)
    if arguments.command == "dashboard":
        return _dashboard(arguments)
    if arguments.command == "phoenix":
        return _phoenix(arguments)
    try:
        settings: Settings = load_settings(mode=arguments.mode, service_url=arguments.service_url)
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG

    bootstrap(settings, stream=sys.stderr)
    if arguments.command == "run":
        return _run(settings, arguments)
    if arguments.command == "live":
        return _live(settings, CallId(arguments.call))
    if arguments.command == "check-models":
        return _check_models(settings)
    if arguments.command == "read-openings":
        return _read_openings(settings, arguments)
    if arguments.command == "init-db":
        return _init_db(settings)
    logging.getLogger("deskagent").info(
        "configuration is valid: mode=%s service=%s", settings.mode, settings.service.url
    )
    return 0


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="deskagent", description="Voice IT service desk")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-config", help="load the configuration and stop")
    models = commands.add_parser(
        "check-models", help="send each model one tiny request, which is paid for, and stop"
    )
    run = commands.add_parser("run", help="work the call queue and write the submission")
    database = commands.add_parser(
        "init-db", help="make the database's tables, or bring them up to date, and stop"
    )
    openings = commands.add_parser(
        "read-openings",
        help="read only the opening of each call with one model. Live, new answers are paid for",
    )
    openings.add_argument("--model", choices=tuple(_PLACES), required=True)
    openings.add_argument(
        "--recordings", type=Path, required=True, help="replay from here, and record here if live"
    )
    openings.add_argument("--out", type=Path, required=True, help="write what was read here")
    live = commands.add_parser("live", help="answer one call yourself, at your microphone")
    live.add_argument("call", metavar="CALL-ID", help="such as CALL-B033")
    for command in (check, models, run, database, openings, live):
        command.add_argument("--mode", help="offline, live or deployed (or set DESK_MODE)")
        command.add_argument("--service-url", help="the desk service (or set DESK_SERVICE__URL)")
    run.add_argument(
        "--run-dir", type=Path, required=True, help="a new folder for this run's results"
    )
    run.add_argument("--out", type=Path, help="also copy the submission here")
    run.add_argument(
        "--recover",
        action="store_true",
        help="finish the run in --run-dir after a crash; interrupted calls are handed off",
    )
    run.add_argument(
        "--record-to", type=Path, help="keep the models' answers here, to replay offline"
    )
    dashboard = commands.add_parser(
        "dashboard", help="make one page about a run. It reads the run folder and nothing else"
    )
    dashboard.add_argument("--run-dir", type=Path, required=True, help="the run's folder")
    dashboard.add_argument("--out", type=Path, help=f"by default {DASHBOARD} in the run folder")
    dashboard.add_argument(
        "--checker-report", type=Path, help="the client's checker's report on this run"
    )
    dashboard.add_argument(
        "--service-state", type=Path, help="the mock service's state file from this run"
    )
    dashboard.add_argument(
        "--live-calls",
        type=Path,
        nargs="+",
        default=(),
        metavar="FOLDER",
        help="folders of live calls, whose reply times go on this run's page",
    )
    dashboard.add_argument(
        "--compare",
        type=Path,
        nargs="+",
        default=(),
        metavar="FOLDER",
        help="folders of other harness runs, to set beside this one",
    )
    dashboard.add_argument(
        "--watch", action="store_true", help="make the page again and again until the run ends"
    )
    phoenix = commands.add_parser(
        "phoenix",
        help="load a run's folder into the Arize Phoenix on this machine. It can be run again",
    )
    phoenix.add_argument("--run-dir", type=Path, required=True, help="the run's folder")
    phoenix.add_argument(
        "--checker-report", type=Path, help="label each call with the client's checker's results"
    )
    return parser.parse_args(argv)


def _phoenix(arguments: argparse.Namespace) -> int:
    """The run's own mode and service are read from its folder."""
    try:
        loaded, address = asyncio.run(
            load_into_phoenix(arguments.run_dir, arguments.checker_report)
        )
    except (RunFolderError, ConfigError) as error:
        print(f"phoenix error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except PortError:
        print(
            "phoenix error: Phoenix did not take the traces. Start it with: docker compose up -d "
            "--wait phoenix, and load the folder again",
            file=sys.stderr,
        )
        return EXIT_BAD_CONFIG
    print(f"project: {loaded.project}")
    print(f"spans sent: {loaded.spans}")
    print(f"calls: {loaded.calls} with a span of their own, {loaded.open_calls} still open")
    if loaded.labelled is not None:
        print(
            f"checker results: {loaded.labelled} calls labelled, {loaded.not_labelled} without a "
            "span to label"
        )
    print(f"see: {address}")
    return 0


def _dashboard(arguments: argparse.Namespace) -> int:
    page: Path = arguments.out or arguments.run_dir / DASHBOARD
    report: Path | None = arguments.checker_report
    state: Path | None = arguments.service_state
    others = {"live_calls": arguments.live_calls, "compared": arguments.compare}
    try:
        if arguments.watch:
            print(f"dashboard: {page}, until the run ends or you press Ctrl-C", flush=True)
            asyncio.run(
                watch_dashboard(arguments.run_dir, page, report, service_state=state, **others)
            )
        else:
            write_dashboard(arguments.run_dir, page, report, service_state=state, **others)
    except (RunFolderError, DashboardConfigError) as error:
        print(f"dashboard error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except OSError:
        print("dashboard error: the page cannot be written there", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except KeyboardInterrupt:
        return 0
    if not arguments.watch:
        print(f"dashboard: {page}")
    return 0


def _check_models(settings: Settings) -> int:
    try:
        check = asyncio.run(check_models(settings))
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    for name, problem in sorted(check.problems.items()):
        print(f"{name}: {problem or 'ok'}")
    if check.roles_without_a_model:
        roles = ", ".join(role.value for role in check.roles_without_a_model)
        print(f"no working model for: {roles}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    return 0


def _read_openings(settings: Settings, arguments: argparse.Namespace) -> int:
    place = _PLACES[arguments.model]
    try:
        read = asyncio.run(read_call_openings(settings, place, arguments.recordings))
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except (QueueAlreadyWorked, ModelsNotReady, PortError) as error:
        print(f"run error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except OSError as error:
        print(f"run error: the openings were not read: {type(error).__name__}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except KeyboardInterrupt:
        print("stopped: run it again to go on with what is not recorded yet", file=sys.stderr)
        return EXIT_STOPPED
    calls = {
        call: None if understood is None else {"facts": understood.facts.model_dump(mode="json")}
        for call, understood in read.calls.items()
    }
    held = {"calls": calls, "models": read.models.as_dict(), "late": read.late}
    try:
        arguments.out.write_text(json.dumps(held, indent=1) + "\n", encoding="utf-8")
    except OSError:
        print("run error: --out cannot be written", file=sys.stderr)
        return EXIT_BAD_CONFIG
    _print_model_use(read.models)
    return EXIT_UNFINISHED if None in calls.values() else 0


def _init_db(settings: Settings) -> int:
    try:
        applied = asyncio.run(init_database(settings.database))
    except DatabaseNotReady as error:
        print(f"database error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    print(f"applied: {', '.join(applied) or 'nothing, it is up to date'}")
    return 0


def _live(settings: Settings, call_id: CallId) -> int:
    """Always a new folder, so a live call never touches what another run kept."""
    folder = settings.voice.runs_folder / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
    try:
        ready_for_live_calls(settings)
        worked = asyncio.run(
            work_live_call(settings, call_id, folder, partial(browser_voice, invite=_invite))
        )
    except QueueAlreadyWorked:  # its own words are about recovering a run, which a live call isn't
        return _nothing_worked(QueueAlreadyWorked(_TAKEN))
    except _NOTHING_WORKED as error:
        return _nothing_worked(error)
    except KeyboardInterrupt:
        print("stopped: the call was not finished, and cannot be taken up again", file=sys.stderr)
        return EXIT_STOPPED
    print(f"result: {worked.submission}")
    print(f"unfinished: {len(worked.report.unfinished)}")
    _print_to_check(worked.unconfirmed, str(folder / UNCONFIRMED))
    print(f"incident emails: {worked.emails or 'none'}")
    _print_model_use(worked.models)
    _print_history(worked.history)
    _print_phoenix(worked.phoenix, folder)
    return EXIT_UNFINISHED if worked.report.unfinished else 0


_TAKEN = "this call was already started: choose another, or reset the state of the service"


def _invite(address: str) -> None:
    print(f"open {address} in a browser on this computer to take the call", flush=True)


_NOTHING_WORKED = (
    ConfigError,
    DatabaseNotReady,
    ModelsNotReady,
    PortError,
    QueueAlreadyWorked,
    RunFolderError,
    UnknownCall,
)


def _nothing_worked(error: Exception) -> int:
    kind = {ConfigError: "config", DatabaseNotReady: "database"}.get(type(error), "run")
    print(f"{kind} error: {error}", file=sys.stderr)
    return EXIT_BAD_CONFIG


def _run(settings: Settings, arguments: argparse.Namespace) -> int:
    folder, out = arguments.run_dir, arguments.out
    try:
        worked = asyncio.run(
            work_queue(settings, folder, recover=arguments.recover, record_to=arguments.record_to)
        )
    except _NOTHING_WORKED as error:
        return _nothing_worked(error)
    except KeyboardInterrupt:
        print("stopped: use --recover with the same --run-dir to finish the run", file=sys.stderr)
        return EXIT_STOPPED

    report = worked.report
    copied = out is None or _copied(worked.submission, out)
    print(f"submission: {worked.submission}")
    print(f"calls: {len(report.entries)}")
    print(f"handed off after an interruption: {len(report.interrupted)}")
    print(f"unfinished: {len(report.unfinished)}")
    _print_to_check(worked.unconfirmed, UNCONFIRMED)
    print(f"incident emails: {worked.emails or 'none'}")
    print(f"stand-ins: {', '.join(sorted(DeskTeam.stand_ins)) or 'none'}")
    _print_model_use(worked.models)
    _print_history(worked.history)
    _print_phoenix(worked.phoenix, folder)
    return EXIT_UNFINISHED if report.unfinished or not copied else 0


def _print_to_check(handoffs: int, listed_in: str) -> None:
    print(f"handoffs to check: {f'{handoffs}, listed in {listed_in}' if handoffs else 'none'}")


def _print_model_use(use: ModelUse) -> None:
    by_model = ", ".join(f"{name} {count}" for name, count in sorted(use.answered.items()))
    print(f"model requests: {use.asked}, unanswered: {use.unanswered}")
    print(f"answered by: {by_model or 'none'}")
    if use.not_recorded:
        print(f"no recorded answer: {use.not_recorded}, so those calls went on without a model")


def _print_phoenix(use: PhoenixUse | None, folder: Path) -> None:
    """Nothing unless traces are also shown in Phoenix."""
    if use is None:
        return
    print(f"phoenix: {use.sent} spans sent to project {use.project}")
    if use.not_sent != 0:
        missing = "the traces" if use.not_sent is None else f"{use.not_sent} spans"
        load = f"python -m deskagent.cli phoenix --run-dir {folder}"
        print(f"phoenix: {missing} were not sent: load them with: {load}")


def _print_history(history: RunHistory) -> None:
    where = {
        "memory": "memory, so call records end with this run",
        "postgres": f"the database, as run {history.run_id}",
    }[history.storage]
    print(f"records kept in: {where}")
    if history.complete:
        print("history: complete")
        return
    lost = ", ".join(f"{count} {what}" for what, count in history.lost.items())
    reasons = ([f"lost {lost}"] if lost else []) + list(history.notes + history.to_finish)
    if history.to_finish:
        reasons.append("to add what is missing, use --recover with the same --run-dir")
    print(f"history: INCOMPLETE: {'; '.join(reasons)}")


def _copied(submission: Path, out: Path) -> bool:
    try:
        shutil.copyfile(submission, out)
    except OSError:
        print(
            "the submission could not be copied to --out: it is in the run folder", file=sys.stderr
        )
        return False
    return True


if __name__ == "__main__":
    sys.exit(main())
