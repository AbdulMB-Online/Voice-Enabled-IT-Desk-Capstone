"""Sends through ClickSend's REST API.

Its public description: https://developers.clicksend.com/docs. It has no key that stops a second
send of the same email, so one whose answer was lost is looked for in the sent history.
Errors are raised "from None", because the originals hold addresses.
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Annotated

import httpx2
from pydantic import ConfigDict, Field, SecretStr, ValidationError

from deskagent.adapters.llm.cloud import cloud_http
from deskagent.contracts import Contract, SiteId
from deskagent.contracts.base import Blank
from deskagent.ports import (
    IncidentMessage,
    MessageOutcomeUnknown,
    MessageRefused,
    SenderBusy,
    ServiceUnreachable,
    UnexpectedReply,
)
from deskagent.settings import NotifierSettings

_OK = "SUCCESS"
_CLOCKS_DIFFER = timedelta(minutes=10)  # at most, theirs and ours
_PAGE = 100  # how many sent emails to ask for at once
_TO, _FROM = "IT incident list", "IT Service Desk"
# Raised before anything is sent.
_NOT_SENT = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)


class _Lenient(Contract):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class _Reply(_Lenient):
    response_code: str


class _Text(_Lenient):
    status: str


class _TextList(_Lenient):
    messages: Annotated[tuple[_Text, ...], Field(min_length=1)]


class _Texts(_Lenient):
    data: _TextList


class _Sent(_Lenient):
    subject: Blank


class _Page(_Lenient):
    data: tuple[_Sent, ...]
    last_page: int


class _History(_Reply):
    data: tuple[_Sent, ...] | _Page  # their documentation shows both


class ClickSend:
    def __init__(self, http: httpx2.AsyncClient, settings: NotifierSettings) -> None:
        self._http = http
        self._settings = settings

    async def send(self, message: IncidentMessage) -> None:
        body = {
            "to": [{"email": _value(self._address(message.site_id)), "name": _TO}],
            "from": {"email_address_id": self._settings.clicksend.sender_id, "name": _FROM},
            "subject": message.subject,
            "body": escape(message.body, quote=False).replace("\n", "<br>"),
        }
        await self._post("/v3/email/send", body)

    def _address(self, site: SiteId) -> SecretStr | None:
        return self._settings.site_addresses.get(site, self._settings.test_address)

    async def was_sent(self, marker: str, since: datetime) -> bool:
        began = int((since - _CLOCKS_DIFFER).replace(tzinfo=UTC).timestamp())
        for page in range(1, self._settings.clicksend.history_pages + 1):
            sent, is_last = await self._history(began, page)
            if any(marker in email.subject for email in sent):
                return True
            if is_last:
                return False
        raise UnexpectedReply  # too long to read, so nobody can say that it is not there

    async def _history(self, began: int, page: int) -> tuple[tuple[_Sent, ...], bool]:
        """One page of it, and whether it is the last."""
        query = {"date_from": began, "page": page, "limit": _PAGE}
        try:
            response = await self._http.get("/v3/email/history", params=query)
        except httpx2.RequestError:
            raise ServiceUnreachable from None
        _refuse(response)
        if not response.is_success:
            raise ServiceUnreachable
        try:
            history = _History.model_validate_json(response.content)
        except ValidationError:
            raise UnexpectedReply from None
        if history.response_code != _OK:
            raise UnexpectedReply
        if isinstance(history.data, _Page):
            return history.data.data, page >= history.data.last_page
        return history.data, len(history.data) < _PAGE

    async def send_text(self, text: str) -> None:
        phone = _value(self._settings.on_call_phone)
        message = {"to": phone, "body": text, "source": "deskagent"}
        response = await self._post("/v3/sms/send", {"messages": [message]})
        try:
            taken = _Texts.model_validate_json(response.content).data.messages
        except ValidationError:
            raise MessageOutcomeUnknown from None
        if any(each.status != _OK for each in taken):
            raise MessageRefused

    async def _post(self, path: str, body: Mapping[str, object]) -> httpx2.Response:
        try:
            response = await self._http.post(path, json=body)
        except _NOT_SENT:
            raise ServiceUnreachable from None
        except httpx2.RequestError:
            raise MessageOutcomeUnknown from None
        _refuse(response)
        if not response.is_success:
            raise MessageOutcomeUnknown
        try:
            code = _Reply.model_validate_json(response.content).response_code
        except ValidationError:
            raise MessageOutcomeUnknown from None
        if code != _OK:
            raise MessageRefused
        return response


def _refuse(response: httpx2.Response) -> None:
    """A clear no. Nothing was sent, whatever was asked."""
    if response.status_code == httpx2.codes.TOO_MANY_REQUESTS:
        raise SenderBusy
    ran_out_of_time = response.status_code == httpx2.codes.REQUEST_TIMEOUT  # not a clear no
    if response.is_client_error and not ran_out_of_time:
        raise MessageRefused


def _value(secret: SecretStr | None) -> str:
    """The settings are checked at startup, so this is empty only for a site nobody listed."""
    if secret is None:
        raise MessageRefused
    return secret.get_secret_value()


@asynccontextmanager
async def open_clicksend(settings: NotifierSettings) -> AsyncIterator[ClickSend]:
    vendor = settings.clicksend
    async with cloud_http() as http:
        http.base_url = httpx2.URL(str(vendor.endpoint))
        http.auth = httpx2.BasicAuth(_value(vendor.username), _value(vendor.api_key))
        http.timeout = httpx2.Timeout(
            vendor.read_timeout_seconds, connect=vendor.connect_timeout_seconds
        )
        yield ClickSend(http, settings)
