"""When one speech vendor is given up for the next, and what then becomes of the first."""

from typing import Any

from pipecat.frames.frames import ErrorFrame, Frame
from pipecat.pipeline.service_switcher import (
    ServiceSwitcher,
    ServiceSwitcherStrategy,
    ServiceSwitcherStrategyFailover,
)
from pipecat.processors.filters.function_filter import FunctionFilter
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


class SwitchOnError(ServiceSwitcherStrategyFailover):
    """On the first error a vendor reports, for the rest of the call.

    A service whose connection drops reconnects by itself, and reports an error only when that
    failed. So a vendor has had its one reconnect by the time an error arrives here.
    """

    async def handle_error(self, error: ErrorFrame) -> FrameProcessor | None:
        await (error.processor or self.active_service).set_usable(False)
        return await super().handle_error(error)


class ListeningSwitcher(ServiceSwitcher[SwitchOnError]):
    """Lets nothing out of a recognizer that was replaced.

    Pipecat only stops what goes in. A late "yes" to the question that was cut off would then
    pass for the answer to the one asked again.
    """

    def __init__(self, services: list[FrameProcessor]) -> None:
        super().__init__(services, SwitchOnError)

    @staticmethod
    def _make_pipeline_definitions(
        services: list[FrameProcessor], strategy: ServiceSwitcherStrategy
    ) -> list[Any]:
        definitions = ServiceSwitcher._make_pipeline_definitions(services, strategy)
        return [
            [*parts, _only_while_used(service, strategy)]
            for service, parts in zip(services, definitions, strict=True)
        ]


def _only_while_used(service: FrameProcessor, strategy: ServiceSwitcherStrategy) -> FunctionFilter:
    async def in_use(_: Frame) -> bool:
        return service is strategy.active_service

    return FunctionFilter(
        filter=in_use,
        direction=FrameDirection.DOWNSTREAM,
        filter_system_frames=True,
        enable_direct_mode=True,
    )
