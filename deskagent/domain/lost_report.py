"""DESK-ACCESS-2026 section 4: lost access to a workspace is reported for one person.

The guard and the ticket agent both ask this, so they cannot disagree about it.
"""

from deskagent.contracts import Need, ReportAction, WriteAction

# The one sentence of record text in which the policy's count may be written.
POLICY_COUNT_TEXT = "People affected: 1."


def one_lost_workspace(need: Need | None, action: WriteAction) -> bool:
    """Whether the count comes from the policy: a report of one, with no site, about a workspace
    the caller confirmed. It holds whatever count they gave. A shared problem's report names a
    site, so this never overrides its count."""
    if need is None or not isinstance(action, ReportAction) or action.affected_count != 1:
        return False
    workspace = need.resource
    return action.site_id is None and workspace is not None and workspace.confirmed
