"""Starts the three programs of a run: the client's service, the app, and the client's checker."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_START_SECONDS = 15
_STOP_SECONDS = 5


class HarnessError(Exception):
    """The run could not be made. The message is safe to print."""


@contextmanager
def service(data: Path, state: Path, log: Path) -> Iterator[str]:
    """The mock service on a free port, with state of its own."""
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    where = ["--data", str(data), "--state", str(state), "--port", str(port)]
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "tools" / "runtime.py"), "serve", *where],
            stdout=output,
            stderr=output,
        )
        try:
            _wait_for(url, process)
            yield url
        finally:
            process.terminate()
            try:
                process.wait(_STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()


def app(url: str, run_dir: Path, log: Path, *, mode: str, record_to: Path | None) -> int:
    """Knows the service's address and nothing about the labels."""
    where = ["--mode", mode, "--service-url", url, "--run-dir", str(run_dir)]
    if record_to is not None:
        where += ["--record-to", str(record_to.resolve())]
    with log.open("w", encoding="utf-8") as output:
        return subprocess.run(
            [sys.executable, "-m", "deskagent.cli", "run", *where],
            cwd=ROOT,
            env={**os.environ, "DESK_NOTIFIER__REAL_MESSAGES": "false"},  # nobody is really told
            stdout=output,
            stderr=output,
            check=False,
        ).returncode


def openings_app(
    url: str, out: Path, log: Path, *, mode: str, model: str, recordings: Path
) -> dict[str, Any] | None:
    """What was read from each opening, or None when that could not be done."""
    where = ["--mode", mode, "--service-url", url, "--model", model, "--out", str(out)]
    where += ["--recordings", str(recordings.resolve())]
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(
            [sys.executable, "-m", "deskagent.cli", "read-openings", *where],
            cwd=ROOT,
            stdout=output,
            stderr=output,
            check=False,
        )
    return _read(out)


def stand_ins(run_dir: Path) -> list[str]:
    held = _read(run_dir / "run.json")
    return list(held["stand_ins"]) if held is not None else []


def model_use(run_dir: Path) -> dict[str, Any]:
    """How often each model answered. Empty when the run did not get that far."""
    return _read(run_dir / "models.json") or {}


def history(run_dir: Path) -> dict[str, Any]:
    """Whether the run could keep all its records. Empty when it did not get that far."""
    return _read(run_dir / "history.json") or {}


def checker(
    data: Path, labels: Path, submission: Path, state: Path, out: Path
) -> Mapping[str, Any] | None:
    """The client's report, or None when it could not make one. A failed gate still makes one."""
    report = out / "report.json"
    where = ["--data", str(data), "--labels", str(labels), "--submission", str(submission)]
    where += ["--state", str(state), "--report", str(report)]
    with (out / "checker.txt").open("w", encoding="utf-8") as output:
        subprocess.run(
            [sys.executable, str(ROOT / "tools" / "evaluate.py"), *where],
            stdout=output,
            stderr=output,
            check=False,
        )
    return _read(report)


def dashboard(run_dir: Path, report: Path, state: Path, log: Path) -> Path | None:
    """One page about the run, or None. A page that cannot be made never costs a run its score."""
    where = ["--run-dir", str(run_dir.resolve()), "--checker-report", str(report.resolve())]
    where += ["--service-state", str(state.resolve())]
    try:
        with log.open("w", encoding="utf-8") as output:
            made = subprocess.run(
                [sys.executable, "-m", "deskagent.cli", "dashboard", *where],
                cwd=ROOT,
                stdout=output,
                stderr=output,
                check=False,
            )
    except OSError:
        return None
    return run_dir / "dashboard.html" if made.returncode == 0 else None


def _read(path: Path) -> dict[str, Any] | None:
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return held if isinstance(held, dict) else None


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _wait_for(url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + _START_SECONDS
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with urllib.request.urlopen(f"{url}/v1/calls", timeout=1):
                return
        except urllib.error.HTTPError:
            return  # it answered, which is all we need to know
        except OSError:
            time.sleep(0.05)
    raise HarnessError("the mock service did not start: see service.txt in the output folder")
