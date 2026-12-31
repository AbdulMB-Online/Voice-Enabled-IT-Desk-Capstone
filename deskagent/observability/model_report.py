"""Writes each model request to the log and to the trace, and counts them for the run's report."""

import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from deskagent.contracts import CallContext, GuardTrace, ModelTrace, TraceEvent
from deskagent.ports import Clock, ModelText, ModelTexts, PortError, TraceSink

_logger = logging.getLogger(__name__)


@dataclass
class ModelUse:
    """How the models were used in one run."""

    asked: int = 0
    answered: Counter[str] = field(default_factory=Counter)  # by the model that answered
    unanswered: int = 0
    not_recorded: int = 0  # offline only: requests that nobody has recorded an answer for
    input_tokens: int = 0
    output_tokens: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "asked": self.asked,
            "answered": dict(sorted(self.answered.items())),
            "unanswered": self.unanswered,
            "not_recorded": self.not_recorded,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


class ModelReport:
    """A trace store that is down never fails a request."""

    def __init__(self, traces: TraceSink, clock: Clock, texts: ModelTexts | None = None) -> None:
        """`texts` is shown what each request was sent and answered. A trace never holds that."""
        self._traces = traces
        self._clock = clock
        self._texts = texts
        self.use = ModelUse()

    async def finished(
        self,
        context: CallContext,
        trace: ModelTrace,
        *,
        seconds: float | None = None,
        text: ModelText | None = None,
    ) -> None:
        self.use.asked += 1
        self.use.input_tokens += trace.input_tokens
        self.use.output_tokens += trace.output_tokens
        what = f"{trace.role.value} asked {trace.prompt} v{trace.prompt_version}"
        skipped = ", ".join(f"{skip.model}: {skip.reason}" for skip in trace.skipped)
        passed_over = f" ({skipped})" if skipped else ""
        if trace.model is None:
            self.use.unanswered += 1
            _logger.warning("%s: no answer%s", what, passed_over, extra=_of(context))
        else:
            self.use.answered[trace.model] += 1
            took = "" if seconds is None else f" in {seconds:.2f} s"
            answer = f"{trace.model} answered{took}{passed_over}"
            _logger.info("%s: %s", what, answer, extra=_of(context))
        await self._trace(context, trace, seconds, text)

    async def blocked(self, context: CallContext) -> None:
        """The screen stopped the request, so no model was asked."""
        self.use.asked += 1
        self.use.unanswered += 1
        _logger.warning("a request to a model may hold a secret: not sent", extra=_of(context))
        await self._trace(context, GuardTrace(guard="model_input", reason="suspected_secret"))

    def not_recorded(self) -> None:
        self.use.not_recorded += 1

    async def _trace(
        self,
        context: CallContext,
        detail: ModelTrace | GuardTrace,
        seconds: float | None = None,
        text: ModelText | None = None,
    ) -> None:
        event = TraceEvent(
            call_id=context.call_id,
            client=context.client,
            at=self._clock.now(),
            duration_ms=None if seconds is None else round(seconds * 1000),
            detail=detail,
        )
        if self._texts is not None and text is not None:
            # First: whoever is shown the event once it is recorded must already hold its text.
            self._texts.model_text(event, text)
        try:
            await self._traces.record(event)
        except PortError:
            _logger.warning("could not trace a request to a model", extra=_of(context))


def _of(context: CallContext) -> dict[str, str]:
    return {"call_id": context.call_id}
