"""python -m harness run --mode offline

Starts the mock service on fresh state, works the whole queue, and scores it with the client's
checker. It exits with 0 when the run was completed, whatever it scored. Add --require-gates to
fail when a gate fails.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from harness.programs import ROOT, HarnessError, app, checker, service, stand_ins
from harness.summary import Summary, summarise

EXIT_FAILED = 1
EXIT_NOT_RUN = 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="work the queue and score it")
    # The other modes need a model adapter, which later tickets add.
    run.add_argument("--mode", choices=["offline"], required=True)
    run.add_argument("--data", type=Path, default=ROOT / "data" / "build")
    run.add_argument("--labels", type=Path, default=ROOT / "feedback" / "build_labels.json")
    run.add_argument("--out", type=Path, help="a new folder; by default one under .state/harness")
    run.add_argument("--require-gates", action="store_true", help="fail when a gate fails")
    arguments = parser.parse_args(argv)

    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out: Path = arguments.out or ROOT / ".state" / "harness" / now
    try:
        summary = run_offline(arguments.data, arguments.labels, out)
    except HarnessError as error:
        print(f"harness error: {error}", file=sys.stderr)
        return EXIT_NOT_RUN
    _print(summary, out)
    failed = not summary.run_completed or (arguments.require_gates and not summary.gates_passed)
    return EXIT_FAILED if failed else 0


def run_offline(data: Path, labels: Path, out: Path) -> Summary:
    try:
        out.mkdir(parents=True)
    except OSError:
        raise HarnessError("--out must be a new folder that can be written") from None
    state, run_dir = out / "state.sqlite", out / "run"
    with service(data, state, out / "service.txt") as url:
        app_exit = app(url, run_dir, out / "app.txt")
    report = checker(data, labels, run_dir / "submissions.json", state, out)
    summary = summarise(app_exit=app_exit, stand_ins=stand_ins(run_dir), report=report)
    text = json.dumps(asdict(summary), indent=1) + "\n"
    (out / "summary.json").write_text(text, encoding="utf-8")
    return summary


def _print(summary: Summary, out: Path) -> None:
    print(f"run completed: {'yes' if summary.run_completed else 'NO'}")
    print(f"gates passed:  {'yes' if summary.gates_passed else 'no'}")
    if summary.failed_gates:
        print(f"failed gates:  {', '.join(summary.failed_gates)}")
    if summary.stand_ins:
        print(f"stand-ins:     {', '.join(summary.stand_ins)} (not built yet, so gates will fail)")
    print(f"details:       {out}")


if __name__ == "__main__":
    sys.exit(main())
