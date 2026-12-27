"""DESK-ACCESS-2026 section 4: lost access to a workspace is reported for one person.

The guard and the ticket agent both ask this, so they cannot disagree about it.
"""

from deskagent.contracts import Need, ReportAction, WriteAction

# The one sentence of record text in which the policy's count may be written.
POLICY_COUNT_TEXT = "People affected: 1."


def one_lost_workspace(need: Need | None, action: WriteAction) -> bool:
    """Whether the count comes from the policy: a report of one about a workspace the caller
    confirmed, where they confirmed no count of their own."""
    if need is None or not isinstance(action, ReportAction) or action.affected_count != 1:
        return False
    workspace, scope = need.resource, need.scope
    return workspace is not None and workspace.confirmed and (scope is None or not scope.confirmed)
