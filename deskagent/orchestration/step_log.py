"""One call's step log, kept for the Critic now and for the records store."""

import logging

from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    ResolutionStep,
    StepDetail,
    StepResult,
    StepTrace,
)
from deskagent.observability.tracer import Tracer
from deskagent.ports import PortError, RecordsWriter

_logger = logging.getLogger(__name__)


class StepLog:
    def __init__(
        self, call_id: CallId, records: RecordsWriter, tracer: Tracer, *, after: int = 0
    ) -> None:
        """`after` is the number of the last step kept before a crash."""
        self._call_id = call_id
        self._records = records
        self._tracer = tracer
        self._after = after
        self._steps: list[ResolutionStep] = []
        self._lost = 0

    @property
    def steps(self) -> tuple[ResolutionStep, ...]:
        return tuple(self._steps)

    @property
    def lost(self) -> int:
        """How many steps could not be saved."""
        return self._lost

    async def add(
        self,
        actor: Agent,
        detail: StepDetail,
        *,
        evidence: tuple[str, ...] = (),
        result: StepResult = StepResult.OK,
    ) -> None:
        """A store that is down loses history, which is no reason to fail the caller."""
        step = ResolutionStep(
            seq=self._after + len(self._steps) + 1,
            at=self._tracer.now(),
            actor=actor,
            detail=detail,
            evidence_ids=evidence,
            result=result,
        )
        self._steps.append(step)
        context = CallContext(call_id=self._call_id, client=actor)
        await self._tracer.record(context, StepTrace(step=step))
        try:
            await self._records.append_step(self._call_id, step)
        except PortError:
            self._lost += 1
            _logger.warning(
                "could not save a step: %s", detail.kind.value, extra={"call_id": self._call_id}
            )
