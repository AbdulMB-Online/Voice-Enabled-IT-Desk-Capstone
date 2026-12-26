"""Whether a run worked, kept apart from whether it scored well enough."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Summary:
    run_completed: bool  # every call was worked and closed, and the checker could read the result
    gates_passed: bool
    failed_gates: list[str]
    stand_ins: list[str]  # agents that are not built yet. Their gates are expected to fail
    metrics: dict[str, float] = field(default_factory=dict)
    models: dict[str, Any] = field(default_factory=dict)  # who answered, and what had no answer
    history: dict[str, Any] = field(default_factory=dict)  # what the run could not keep


def summarise(
    *,
    app_exit: int,
    stand_ins: Sequence[str],
    report: Mapping[str, Any] | None,
    models: Mapping[str, Any] | None = None,
    history: Mapping[str, Any] | None = None,
) -> Summary:
    """The scores are the checker's own. Nothing here changes one."""
    gates: Mapping[str, Mapping[str, Any]] = (report or {}).get("gates", {})
    completed = app_exit == 0 and bool(gates)
    return Summary(
        run_completed=completed,
        gates_passed=completed and bool((report or {}).get("passed")),
        failed_gates=[name for name, gate in gates.items() if not gate["passed"]],
        stand_ins=list(stand_ins),
        metrics=dict((report or {}).get("metrics", {})),
        models=dict(models or {}),
        history=dict(history or {}),
    )
