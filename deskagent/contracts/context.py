"""Who is asking, and for which call. Adapters send these as X-Client and X-Call-Id."""

from deskagent.contracts.base import Contract
from deskagent.contracts.enums import Agent
from deskagent.contracts.ids import CallId


class RequestContext(Contract):
    """For reference records, which can also be read outside a call."""

    client: Agent
    call_id: CallId | None = None


class CallContext(RequestContext):
    """For private records, live incidents, verification and writes."""

    call_id: CallId
