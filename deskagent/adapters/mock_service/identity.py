from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.contracts import CallContext, EmployeeId, VerificationReply
from deskagent.ports import IdentityUnavailable, VerificationOutcomeUnknown

REFUSALS = {(503, "identity_service_unavailable"): IdentityUnavailable}


class ServiceIdentity:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        return await self._client.post(
            context,
            VerificationReply,
            "identity",
            "verify",
            body={"employee_id": employee_id},
            lost=VerificationOutcomeUnknown,
            refusals=REFUSALS,
        )
