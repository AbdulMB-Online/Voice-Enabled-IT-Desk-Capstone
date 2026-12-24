"""What every write shares."""

from collections.abc import Mapping
from typing import Literal

from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.contracts import CallContext, Receipt, Token, WriteAction, WriteKind
from deskagent.contracts.service_records import Record
from deskagent.ports import WriteAnswerLost, WriteOutcomeUnknown

REFUSALS = {(504, "gateway_timeout"): WriteOutcomeUnknown}


class _Accepted(Record):
    status: Literal["accepted"]
    reference: Token


async def send_write(
    client: ServiceClient,
    context: CallContext,
    action: WriteAction,
    *path: str,
    body: Mapping[str, object],
    fallback: bool = False,
) -> Receipt:
    accepted = await client.post(
        context,
        _Accepted,
        *path,
        body=body,
        lost=WriteAnswerLost,
        refusals=REFUSALS,
        fallback=fallback,
    )
    return Receipt(
        call_id=context.call_id,
        kind=WriteKind(action.kind),
        reference=accepted.reference,
        action_fingerprint=action.fingerprint,
    )
