"""Sends a request and turns whatever comes back into a record or a PortError.

A read is tried again when it got no answer, within its deadline. Nothing else is ever sent
twice from here. Every request goes through the breaker, which refuses it with CircuitOpen while
the service is not answering; only a fallback (a handoff or a closing turn) is always sent.
Decisions: docs/adr/VOI-6-resilience.md.

An answer it does not understand is never a success. Errors are raised "from None" because the
originals hold addresses and replies.

Each request that left has one trace, so the traces line up with the service's own audit.
"""

import logging
import re
from collections.abc import Mapping
from datetime import datetime
from typing import TypeVar
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from deskagent.contracts import (
    CallContext,
    Contract,
    RequestContext,
    RequestTrace,
    UnreadPart,
    UnreadTrace,
)
from deskagent.contracts.service_records import Record
from deskagent.observability.tracer import Tracer
from deskagent.ports import (
    ActionNotPermitted,
    AttemptLimitReached,
    CallerNotVerified,
    CallNotActive,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    PortError,
    ServiceUnreachable,
    TransportFailure,
    UnexpectedReply,
)
from deskagent.resilience.breaker import Request
from deskagent.resilience.deadline import DeadlinePassed, within
from deskagent.resilience.service import ServiceResilience

ReplyT = TypeVar("ReplyT", bound=Contract)
Refusals = Mapping[tuple[int, str], type[PortError]]

# What docs/API.md and the service say about a refusal, whichever request it answers.
REFUSALS: Refusals = {
    (403, "not_authorized_for_record"): NotAuthorized,
    (403, "requester_must_be_verified_caller"): NotAuthorized,
    (403, "caller_not_verified"): CallerNotVerified,
    (403, "action_not_permitted"): ActionNotPermitted,
    (404, "not_found"): NotFound,
    (404, "unknown_employee"): NotFound,
    (409, "call_not_active"): CallNotActive,
    (409, "call_not_started"): CallNotActive,
    (409, "call_ended"): CallNotActive,
    (429, "attempt_limit"): AttemptLimitReached,
}
# Raised before anything is sent.
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)

# The fixed words of an address. Anything else in one is an ID, which a trace keeps only when
# it looks like an ID: it can come from what the caller said.
_ROUTE = frozenset(
    {"buildings", "calls", "components", "devices", "directory", "employees", "entitlements"}
    | {"groups", "handoffs", "identity", "incidents", "kb", "notes", "policies", "reports"}
    | {"resources", "routing", "services", "sites", "start", "tickets", "turns", "verify"}
)
_RECORD_ID = re.compile(r"[A-Z]+(-[A-Z0-9]+)+", re.ASCII)


class _Refusal(Record):
    error: str


class ServiceClient:
    def __init__(
        self, http: httpx.AsyncClient, resilience: ServiceResilience, tracer: Tracer
    ) -> None:
        self._http = http  # its own retries are off, so ours are the only ones
        self._breaker = resilience.breaker
        self._reads = resilience.reads
        self._tracer = tracer
        # At INFO these print each address, and an address can hold an employee number.
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)

    async def get(
        self,
        context: RequestContext,
        shape: type[ReplyT],
        *path: str,
        query: Mapping[str, str] | None = None,
    ) -> ReplyT:
        address = _address(path)

        async def send() -> httpx.Response:
            return await self._http.get(address, params=query, headers=_headers(context))

        async def once(time_left: float) -> ReplyT:
            began = self._tracer.now()
            try:
                response = await within(time_left, send)
            except NOT_SENT:
                raise ServiceUnreachable from None
            except (httpx.RequestError, DeadlinePassed):
                await self._trace(context, "get", path, None, began)
                raise ServiceUnreachable from None
            await self._trace(context, "get", path, response, began)
            if response.is_server_error:
                raise ServiceUnreachable
            return await self._read(context, path, response, shape, unusable=UnexpectedReply)

        # The breaker is outside the retries, so it counts a read once, by how the read ended.
        return await self._breaker.send(
            context, Request.READ, lambda: self._reads.run(context, once)
        )

    async def post(
        self,
        context: CallContext,
        shape: type[ReplyT],
        *path: str,
        body: Mapping[str, object],
        lost: type[TransportFailure],
        refusals: Refusals | None = None,
        fallback: bool = False,
    ) -> ReplyT:
        """Raises the lost error when the request may have been acted on but we cannot tell.

        A fallback is what a call falls back on when the service is failing, so the breaker
        never refuses it. Only a handoff and a closing turn are fallbacks.
        """
        address = _address(path)

        async def once() -> ReplyT:
            began = self._tracer.now()
            try:
                response = await self._http.post(address, json=body, headers=_headers(context))
            except NOT_SENT:
                raise ServiceUnreachable from None
            except httpx.RequestError:
                await self._trace(context, "post", path, None, began)
                raise lost from None
            await self._trace(context, "post", path, response, began)
            return await self._read(
                context, path, response, shape, unusable=lost, refusals=refusals
            )

        request = Request.FALLBACK if fallback else Request.ORDINARY
        return await self._breaker.send(context, request, once)

    async def _read(
        self,
        context: RequestContext,
        path: tuple[str, ...],
        response: httpx.Response,
        shape: type[ReplyT],
        *,
        unusable: type[PortError],
        refusals: Refusals | None = None,
    ) -> ReplyT:
        """A record that arrived and does not fit is traced, or only its failed call would show."""
        if response.is_success:
            try:
                return shape.model_validate_json(response.content, extra="ignore")
            except ValidationError:
                await self._tracer.record(context, _unread(path))
                raise unusable from None
        raise _refused(response, unusable, refusals or {})

    async def _trace(
        self,
        context: RequestContext,
        method: str,
        path: tuple[str, ...],
        response: httpx.Response | None,
        began: datetime,
    ) -> None:
        route = "/".join(part if part in _ROUTE else "{id}" for part in path)
        trace = RequestTrace(
            operation=f"{method}:{route}",
            result="no_answer" if response is None else str(response.status_code),
            record_id=_record_id(path),
        )
        await self._tracer.record(context, trace, began=began)


def _address(path: tuple[str, ...]) -> str:
    """No record has these IDs, and in an address they would lead to a different one."""
    if any(part in ("", ".", "..") for part in path):
        raise NotFound
    return "/v1/" + "/".join(quote(part, safe="") for part in path)


def _headers(context: RequestContext) -> dict[str, str]:
    headers = {"X-Client": context.client.value}
    if context.call_id is not None:
        headers["X-Call-Id"] = context.call_id
    return headers


def _record_id(path: tuple[str, ...]) -> str | None:
    return next((part for part in reversed(path) if _RECORD_ID.fullmatch(part)), None)


def _unread(path: tuple[str, ...]) -> UnreadTrace:
    kind = next((part for part in reversed(path) if part in _ROUTE), "other")
    return UnreadTrace(record=kind, part=UnreadPart.SHAPE, record_id=_record_id(path))


def _refused(response: httpx.Response, unusable: type[PortError], refusals: Refusals) -> PortError:
    try:
        code = _Refusal.model_validate_json(response.content).error
    except ValidationError:
        return unusable()
    if response.status_code == httpx.codes.BAD_REQUEST:
        return InvalidRequest()
    return {**REFUSALS, **refusals}.get((response.status_code, code), unusable)()
