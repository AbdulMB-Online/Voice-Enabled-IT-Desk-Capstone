"""Command line entry point."""

import argparse
import asyncio
import logging
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from deskagent.bootstrap import (
    DatabaseNotReady,
    DeskTeam,
    ModelsNotReady,
    bootstrap,
    check_models,
    init_database,
    work_queue,
)
from deskagent.observability.model_report import ModelUse
from deskagent.observability.persistence_report import RunHistory
from deskagent.orchestration.queue_runner import QueueAlreadyWorked
from deskagent.ports import PortError, RunFolderError
from deskagent.settings import ConfigError, Settings, load_settings

UNCONFIRMED = "unconfirmed_handoffs.json"  # in the run folder
EXIT_UNFINISHED = 1  # a call has no result or is still open, or --out could not be written
EXIT_BAD_CONFIG = 2  # nothing was worked
EXIT_STOPPED = 130  # Ctrl-C, as a shell reports it


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse(argv)
    try:
        settings: Settings = load_settings(mode=arguments.mode, service_url=arguments.service_url)
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG

    bootstrap(settings, stream=sys.stderr)
    if arguments.command == "run":
        return _run(settings, arguments)
    if arguments.command == "check-models":
        return _check_models(settings)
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
    for command in (check, models, run, database):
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
    return parser.parse_args(argv)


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


def _init_db(settings: Settings) -> int:
    try:
        applied = asyncio.run(init_database(settings.database))
    except DatabaseNotReady as error:
        print(f"database error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    print(f"applied: {', '.join(applied) or 'nothing, it is up to date'}")
    return 0


def _run(settings: Settings, arguments: argparse.Namespace) -> int:
    folder, out = arguments.run_dir, arguments.out
    try:
        worked = asyncio.run(
            work_queue(settings, folder, recover=arguments.recover, record_to=arguments.record_to)
        )
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except DatabaseNotReady as error:
        print(f"database error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except (RunFolderError, QueueAlreadyWorked, ModelsNotReady, PortError) as error:
        print(f"run error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except KeyboardInterrupt:
        print("stopped: use --recover with the same --run-dir to finish the run", file=sys.stderr)
        return EXIT_STOPPED

    report = worked.report
    copied = out is None or _copied(worked.submission, out)
    print(f"submission: {worked.submission}")
    print(f"calls: {len(report.entries)}")
    print(f"handed off after an interruption: {len(report.interrupted)}")
    print(f"unfinished: {len(report.unfinished)}")
    to_check = worked.unconfirmed
    print(f"handoffs to check: {f'{to_check}, listed in {UNCONFIRMED}' if to_check else 'none'}")
    print(f"stand-ins: {', '.join(sorted(DeskTeam.stand_ins)) or 'none'}")
    _print_model_use(worked.models)
    _print_history(worked.history)
    return EXIT_UNFINISHED if report.unfinished or not copied else 0


def _print_model_use(use: ModelUse) -> None:
    by_model = ", ".join(f"{name} {count}" for name, count in sorted(use.answered.items()))
    print(f"model requests: {use.asked}, unanswered: {use.unanswered}")
    print(f"answered by: {by_model or 'none'}")
    if use.not_recorded:
        print(f"no recorded answer: {use.not_recorded}, so those calls went on without a model")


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
