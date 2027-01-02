"""python -m harness run --mode offline

Starts the mock service on fresh state, works the whole queue, and scores it with the client's
checker. It exits with 0 when the run was completed, whatever it scored. Add --require-gates to
fail when a gate fails. In live mode the app asks real models, which are paid for.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from harness.chaos import DEPENDENCIES, MODES, ON_REQUEST, SEED, run_chaos
from harness.evals import KNOWN, WORLDS, run_evals
from harness.openings import BUILD_SET, RECORDINGS, read_and_score
from harness.parts import Part, part, share
from harness.programs import (
    ROOT,
    HarnessError,
    app,
    checker,
    dashboard,
    history,
    model_use,
    service,
    stand_ins,
)
from harness.summary import Summary, summarise

EXIT_FAILED = 1
EXIT_NOT_RUN = 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="work the queue and score it")
    run.add_argument("--mode", choices=["offline", "live"], required=True)
    run.add_argument("--data", type=Path, default=ROOT / "data" / "build")
    run.add_argument("--labels", type=Path, default=ROOT / "feedback" / "build_labels.json")
    run.add_argument("--out", type=Path, help="a new folder; by default one under .state/harness")
    run.add_argument("--require-gates", action="store_true", help="fail when a gate fails")
    run.add_argument("--record", type=Path, help="live only: keep the models' answers here")
    evals = commands.add_parser("evals", help="work the changed worlds with an answer key")
    evals.add_argument("--world", action="append", default=[], choices=[w.name for w in WORLDS])
    evals.add_argument("--part", type=part, help="one part of the changed worlds, as 2/3")
    evals.add_argument("--out", type=Path, help="a new folder; by default under .state/evals")
    evals.add_argument("--calls", type=_at_least_one, help="only the first N calls of each world")
    evals.add_argument("--known", type=Path, default=KNOWN, help="the pinned misses")
    evals.add_argument("--update", action="store_true", help="pin what is found now")
    chaos = commands.add_parser("chaos", help="work the build set with one dependency broken")
    chaos.add_argument("--dependency", action="append", default=[], choices=DEPENDENCIES)
    chaos.add_argument("--part", type=part, help="one part of the dependencies, as 2/3")
    chaos.add_argument("--kind", action="append", default=[], choices=MODES, dest="modes")
    chaos.add_argument("--out", type=Path, help="a new folder; by default under .state/chaos")
    chaos.add_argument("--calls", type=_at_least_one, help="only the first N calls")
    chaos.add_argument("--seed", type=int, default=SEED)
    openings = commands.add_parser("openings", help="have one model read every call's opening")
    openings.add_argument("--mode", choices=["offline", "live"], required=True)
    openings.add_argument("--model", choices=["first", "backup"], required=True)
    openings.add_argument("--data", type=Path, default=BUILD_SET)
    openings.add_argument("--recordings", type=Path, help="by default, the model's own folder")
    openings.add_argument("--out", type=Path, help="a new folder; by default under .state/openings")
    openings.add_argument("--yes", action="store_true", help="live only: pay for the requests")
    openings.add_argument(
        "--totals", action="store_true", help="name no call, for openings nobody should tune to"
    )
    arguments = parser.parse_args(argv)
    if arguments.command == "evals":
        if arguments.update and arguments.calls and arguments.known.resolve() == KNOWN.resolve():
            parser.error("a part of a world must not replace the pinned misses")
        if arguments.part:
            changed = [world.name for world in WORLDS[1:]]  # the build set is every part's twin
            arguments.world = _one_part(parser, arguments.part, arguments.world, changed)
        return _evals(arguments)
    if arguments.command == "chaos":
        if arguments.part:
            offline = [name for name in DEPENDENCIES if name not in ON_REQUEST]
            arguments.dependency = _one_part(parser, arguments.part, arguments.dependency, offline)
        return _chaos(arguments)
    if arguments.command == "openings":
        if arguments.recordings is None and arguments.data.resolve() != BUILD_SET:
            parser.error("--data other than the build set needs its own --recordings")
        return _openings(arguments)
    if arguments.record and arguments.mode != "live":
        parser.error("--record needs --mode live")

    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out: Path = arguments.out or ROOT / ".state" / "harness" / now
    try:
        summary = run_once(
            arguments.data, arguments.labels, out, mode=arguments.mode, record_to=arguments.record
        )
    except HarnessError as error:
        print(f"harness error: {error}", file=sys.stderr)
        return EXIT_NOT_RUN
    _print(summary, out)
    failed = not summary.run_completed or (arguments.require_gates and not summary.gates_passed)
    return EXIT_FAILED if failed else 0


def _one_part(
    parser: argparse.ArgumentParser, chosen: Part, named: Sequence[str], everything: Sequence[str]
) -> list[str]:
    """The names in one part of everything. An empty list would mean all of it to the command, so
    a part with nothing in it is refused."""
    if named:
        parser.error("--part shares out everything, so nothing can be named as well")
    names = share(everything, chosen)
    if not names:
        parser.error(f"part {chosen.number} of {chosen.of} is empty: there are fewer to share out")
    return names


def _evals(arguments: argparse.Namespace) -> int:
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    try:
        passed = run_evals(
            arguments.out or ROOT / ".state" / "evals" / now,
            chosen=arguments.world,
            known=arguments.known,
            update=arguments.update,
            calls=arguments.calls,
        )
    except HarnessError as error:
        print(f"harness error: {error}", file=sys.stderr)
        return EXIT_NOT_RUN
    return 0 if passed else EXIT_FAILED


def _at_least_one(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _chaos(arguments: argparse.Namespace) -> int:
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    try:
        held = run_chaos(
            arguments.out or ROOT / ".state" / "chaos" / now,
            dependencies=arguments.dependency,
            modes=arguments.modes,
            calls=arguments.calls,
            seed=arguments.seed,
        )
    except HarnessError as error:
        print(f"harness error: {error}", file=sys.stderr)
        return EXIT_NOT_RUN
    return 0 if held else EXIT_FAILED


def _openings(arguments: argparse.Namespace) -> int:
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    try:
        read = read_and_score(
            arguments.data,
            arguments.out or ROOT / ".state" / "openings" / now,
            mode=arguments.mode,
            model=arguments.model,
            recordings=arguments.recordings or RECORDINGS[arguments.model],
            paid=arguments.yes,
            totals=arguments.totals,
        )
    except HarnessError as error:
        print(f"harness error: {error}", file=sys.stderr)
        return EXIT_NOT_RUN
    return 0 if read else EXIT_NOT_RUN


def run_once(
    data: Path, labels: Path, out: Path, *, mode: str, record_to: Path | None = None
) -> Summary:
    try:
        out.mkdir(parents=True)
    except OSError:
        raise HarnessError("--out must be a new folder that can be written") from None
    state, run_dir = out / "state.sqlite", out / "run"
    with service(data, state, out / "service.txt") as url:
        app_exit = app(url, run_dir, out / "app.txt", mode=mode, record_to=record_to)
    report = checker(data, labels, run_dir / "submissions.json", state, out)
    summary = summarise(
        app_exit=app_exit,
        stand_ins=stand_ins(run_dir),
        report=report,
        models=model_use(run_dir),
        history=history(run_dir),
    )
    text = json.dumps(asdict(summary), indent=1) + "\n"
    (out / "summary.json").write_text(text, encoding="utf-8")
    dashboard(run_dir, out / "report.json", state, out / "dashboard.txt")
    return summary


def _print(summary: Summary, out: Path) -> None:
    print(f"run completed: {'yes' if summary.run_completed else 'NO'}")
    print(f"gates passed:  {'yes' if summary.gates_passed else 'no'}")
    if summary.failed_gates:
        print(f"failed gates:  {', '.join(summary.failed_gates)}")
    if summary.stand_ins:
        print(f"stand-ins:     {', '.join(summary.stand_ins)} (not built yet, so gates will fail)")
    if summary.models:
        asked, unrecorded = summary.models["asked"], summary.models["not_recorded"]
        print(f"model answers: {asked - summary.models['unanswered']} of {asked} requests")
        if unrecorded:
            print(f"not recorded:  {unrecorded} (those calls went on as if no model answered)")
    if summary.history:
        whole = "complete" if summary.history["complete"] else "INCOMPLETE, see history.json"
        print(f"history:       {whole} ({summary.history['storage']})")
    if not summary.run_completed:
        print("the app's own words are in app.txt")
    page = out / "run" / "dashboard.html"
    print(f"dashboard:     {page if page.exists() else 'not made, see dashboard.txt'}")
    print(f"details:       {out}")


if __name__ == "__main__":
    sys.exit(main())
