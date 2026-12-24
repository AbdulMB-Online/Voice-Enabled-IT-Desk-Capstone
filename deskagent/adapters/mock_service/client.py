"""Sends a request and turns whatever comes back into a record or a PortError.

A read is tried again when it got no answer, within its deadline. Nothing else is ever sent
twice from here. Every request goes through the breaker, which refuses it with CircuitOpen while
the service is not answering; only a fallback (a handoff or a closing turn) is always sent.
Decisions: docs/adr/VOI-6-resilience.md.

An answer it does not understand is never a success. Errors are raised "from None" because the
originals hold addresses and replies.
"""

import logging
from collections.abc import Mapping
from typing import TypeVar
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from deskagent.contracts import CallContext, Contract, RequestContext
from deskagent.contracts.service_records import Record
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


class _Refusal(Record):
    error: str


class ServiceClient:
    def __init__(self, http: httpx.AsyncClient, resilience: ServiceResilience) -> None:
        self._http = http  # its own retries are off, so ours are the only ones
        self._breaker = resilience.breaker
        self._reads = resilience.reads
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
            try:
                response = await within(time_left, send)
            except (httpx.RequestError, DeadlinePassed):
                raise ServiceUnreachable from None
            if response.is_server_error:
                raise ServiceUnreachable
            return _read(response, shape, unusable=UnexpectedReply)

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
            try:
                response = await self._http.post(address, json=body, headers=_headers(context))
            except NOT_SENT:
                raise ServiceUnreachable from None
            except httpx.RequestError:
                raise lost from None
            return _read(response, shape, unusable=lost, refusals=refusals)

        request = Request.FALLBACK if fallback else Request.ORDINARY
        return await self._breaker.send(context, request, once)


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


def _read(
    response: httpx.Response,
    shape: type[ReplyT],
    *,
    unusable: type[PortError],
    refusals: Refusals | None = None,
) -> ReplyT:
    try:
        if response.is_success:
            return shape.model_validate_json(response.content, extra="ignore")
        code = _Refusal.model_validate_json(response.content).error
    except ValidationError:
        raise unusable from None
    if response.status_code == httpx.codes.BAD_REQUEST:
        raise InvalidRequest
    raise {**REFUSALS, **(refusals or {})}.get((response.status_code, code), unusable)
