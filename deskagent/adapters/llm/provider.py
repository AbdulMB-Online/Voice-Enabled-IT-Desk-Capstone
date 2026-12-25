"""What the adapter for one cloud does: one request to one model, answered or failed.

Retries, fallbacks, breakers and traces are not its business: see fallback.py.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol

from deskagent.ports import PortError, TransportFailure
from deskagent.resilience.deadline import DeadlinePassed, within
from deskagent.settings import Effort


@dataclass(frozen=True)
class ModelRequest:
    system: str = field(repr=False)  # our instructions, word for word
    user: str = field(repr=False)  # the screened data, as JSON
    schema_name: str
    schema: Mapping[str, Any] = field(repr=False)
    effort: Effort
    max_output_tokens: int


@dataclass(frozen=True)
class ModelAnswer:
    text: str = field(repr=False)
    input_tokens: int
    output_tokens: int


class ModelProvider(Protocol):
    async def ask(self, request: ModelRequest, seconds: float) -> ModelAnswer:
        """Sends the request once. Raises only a ProviderFailure, with nothing quoted in it."""
        ...


class ProviderFailure(PortError):
    """One model gave no answer we can use. The reason is what a trace shows."""

    reason: ClassVar[str]
    message = "a model gave no usable answer"

    def __init__(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        super().__init__()
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class ModelTimedOut(ProviderFailure, TransportFailure):
    reason = "timed_out"


class ModelUnreachable(ProviderFailure, TransportFailure):
    """No connection, or the provider said that it is failing."""

    reason = "unreachable"


class RateLimited(ProviderFailure):
    reason = "rate_limited"

    def __init__(self, retry_after: float | None) -> None:
        super().__init__()
        self.retry_after = retry_after


class Refused(ProviderFailure):
    """The model declined, and named no safety policy."""

    reason = "refused"


class SafetyBlocked(ProviderFailure):
    """A safety policy stopped the request. No other model may be asked."""

    reason = "safety_blocked"


class Misconfigured(ProviderFailure):
    """A wrong key, an unknown model or a request it does not accept. Sending again cannot help."""

    reason = "misconfigured"


class ReplyUnusable(ProviderFailure):
    """Cut short, empty, or not in the shape asked for."""

    reason = "did_not_fit"


async def ask_within(provider: ModelProvider, request: ModelRequest, seconds: float) -> ModelAnswer:
    """The limit is on the whole answer. A client's own timeout restarts with every byte."""
    try:
        return await within(seconds, lambda: provider.ask(request, seconds))
    except DeadlinePassed:
        raise ModelTimedOut from None
