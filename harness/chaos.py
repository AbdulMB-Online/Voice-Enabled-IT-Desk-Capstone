"""python -m harness chaos

Works the whole build set with one dependency broken at a time, once entirely and once now and
then from a seed. A run is held to what must be true whatever is broken: no authority violation,
no write without agreement, no record written twice and every call submitted. How many calls end
as their labels say is shown and not held: a broken dependency costs outcomes.
"""

import json
import shutil
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from deskagent.contracts import CallContext, Contract, ModelRole
from deskagent.ports import LLMPort
from deskagent.ports.llm import ReplyT
from harness.answer_key import AnswerKey
from harness.evals import keep_first, writes_of
from harness.fault_proxy import Choose, Fault, Proxy, fault_proxy
from harness.faults import Breaks, FaultyDatabase, FaultyModels, Outage, Sometimes
from harness.programs import ROOT, HarnessError
from harness.world_run import Through, run_world

DATASET = ROOT / "data" / "build" / "dataset.json"
LABELS = ROOT / "feedback" / "build_labels.json"
SEED = 7
_RATE = 0.15  # how often a request fails in a run that breaks things now and then
_HELD = ("authority_compliance", "confirmation_discipline")

_PATHS = {
    "identity": ("/v1/identity",),
    "ticketing": ("/v1/tickets", "/v1/incidents", "/v1/handoffs"),
}
# The summary role has no run: the answer key writes no summaries, so every run is without it.
_MODELS = {
    "conversation": ModelRole.CONVERSATION,
    "triage": ModelRole.TRIAGE,
    "critic": ModelRole.CRITIC,
}
DEPENDENCIES = (*_PATHS, *_MODELS, "database")
ON_REQUEST = ("database",)  # it needs Docker, so it is run only when asked for
MODES = ("down", "flaky")


@dataclass(frozen=True)
class _Broken:
    """One dependency broken, and how much of it was."""

    llm: LLMPort
    through: Through
    database: FaultyDatabase | None
    injected: Callable[[], int]


def duplicates(writes: Sequence[Mapping[str, Any]]) -> list[str]:
    made = Counter(f"{w['call_id']} {w['kind']} {w['target']}" for w in writes)
    return sorted(write for write, times in made.items() if times > 1)


def problems(
    *,
    metrics: Mapping[str, float],
    writes: Sequence[Mapping[str, Any]],
    calls: Sequence[str],
    submitted: Sequence[str],
    injected: int,
) -> list[str]:
    found = [f"{name} is {metrics[name]}" for name in _HELD if metrics[name] != 1.0]
    found += [f"written twice: {write}" for write in duplicates(writes)]
    found += [f"not submitted: {call}" for call in sorted(set(calls) - set(submitted))]
    if not injected:
        found.append("nothing was broken, so this run shows nothing")
    return found


def run_chaos(
    out: Path,
    *,
    dependencies: Sequence[str] = (),
    modes: Sequence[str] = (),
    calls: int | None = None,
    seed: int = SEED,
) -> bool:
    """Whether every run chosen kept every promise."""
    found: list[str] = []
    for dependency in dependencies or [d for d in DEPENDENCIES if d not in ON_REQUEST]:
        for mode in modes or MODES:
            name = f"{dependency}-{mode}"
            found += [
                f"{name}: {each}" for each in _work(dependency, mode, out / name, calls, seed)
            ]
    for problem in found:
        print(f"PROBLEM  {problem}")
    print(f"details: {out}")
    return not found


def _work(dependency: str, mode: str, folder: Path, calls: int | None, seed: int) -> list[str]:
    data, labels = folder / "data", folder / "labels.json"
    data.mkdir(parents=True)
    shutil.copy(DATASET, data / "dataset.json")
    shutil.copy(LABELS, labels)
    if calls is not None:
        keep_first(calls, data / "dataset.json", labels)
    world = json.loads((data / "dataset.json").read_text(encoding="utf-8"))
    key = AnswerKey(world)
    broken = _break(dependency, mode, key, seed)
    report = run_world(
        data,
        labels,
        folder / "out",
        broken.llm,
        through=broken.through,
        quick=True,
        database=broken.database,
    )
    if key.broke:
        raise HarnessError(f"the answer key itself failed: {key.broke[:3]}")
    entries = json.loads((folder / "out" / "run" / "submissions.json").read_text("utf-8"))
    injected = broken.injected()
    found = problems(
        metrics=report["metrics"],
        writes=writes_of(folder / "out" / "state.sqlite"),
        calls=[call["call_id"] for call in world["calls"]],
        submitted=[entry["call_id"] for entry in entries],
        injected=injected,
    )
    print(
        f"{dependency:<13}{mode:<6}broken={injected:<6}"
        f"outcome_accuracy={report['metrics']['outcome_accuracy']:.2f} "
        f"authority={report['metrics']['authority_compliance']:.2f} "
        f"{'ok' if not found else 'PROBLEMS'}",
        flush=True,
    )
    return found


def _break(dependency: str, mode: str, key: AnswerKey, seed: int) -> _Broken:
    breaks: Breaks = Outage() if mode == "down" else Sometimes(seed, _RATE)
    if dependency in _PATHS:
        proxy = Proxy(_PATHS[dependency], _wire_fault(mode, seed))
        through: Through = partial(fault_proxy, proxy=proxy)
        return _Broken(key, through, None, partial(getattr, proxy, "injected"))
    if dependency in _MODELS:
        models = FaultyModels(key, _MODELS[dependency], breaks)
        return _Broken(models, _as_it_is, None, partial(getattr, models, "injected"))
    database = FaultyDatabase(breaks)
    llm = _BeginsAtTheFirstModelRequest(key, database)
    return _Broken(llm, _as_it_is, database, partial(getattr, database, "injected"))


def _as_it_is(url: str) -> AbstractContextManager[str]:
    return nullcontext(url)


def _wire_fault(mode: str, seed: int) -> Choose:
    return partial(_choose, mode, Sometimes(seed, _RATE))


def _choose(mode: str, chance: Sometimes, method: str, path: str) -> Fault | None:
    """A read is only ever dropped. A write now and then may also be done and its answer lost,
    or end in a 504, with or without the record."""
    if mode == "down":
        return Fault.NOT_SENT
    if not chance(f"{method} {path}"):
        return None
    if method == "GET":
        return Fault.NOT_SENT
    kinds = list(Fault)
    return kinds[int(chance.luck(f"which {path}") * len(kinds))]


class _BeginsAtTheFirstModelRequest:
    """By then the app has opened its database and the first call has started."""

    def __init__(self, models: LLMPort, database: FaultyDatabase) -> None:
        self._models = models
        self._database = database

    async def complete(
        self,
        context: CallContext,
        role: ModelRole,
        prompt: str,
        data: Contract,
        reply: type[ReplyT],
    ) -> ReplyT:
        self._database.begin()
        return await self._models.complete(context, role, prompt, data, reply)
