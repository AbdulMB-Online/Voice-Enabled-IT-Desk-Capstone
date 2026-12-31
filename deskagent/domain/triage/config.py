"""The values Triage's decisions depend on. They live in a file, never in the logic."""

from dataclasses import dataclass

from deskagent.contracts import GroupId
from deskagent.domain.triage.security import SecuritySigns


@dataclass(frozen=True)
class TriageConfig:
    open_states: frozenset[str]  # ticket states that count as still open
    no_decision_markers: frozenset[str]  # wording for a removal the owner did not decide
    owner_decision_markers: frozenset[str]  # wording that says the owner removed the access
    job_markers: frozenset[str]  # how a removal was done. With no owner named, nobody decided
    status_words: frozenset[str]  # words that make a workspace-only need a status check
    access_words: frozenset[str]  # words that make it a request again, whatever else it says
    own_ticket_phrases: frozenset[str]  # a ticket the caller already has: status, whatever else
    workspace_words: frozenset[str]  # with an access word, a workspace the caller cannot use
    permission_words: frozenset[str]  # access to a workspace, whether it is named or not
    access_group: GroupId  # owns a new access request until it is fulfilled
    iam_group: GroupId  # owns an incident ticket for access lost with no owner decision
    desk_group: GroupId  # owns a problem resolved on the call
    symptom_codes: frozenset[str]  # the kinds of fault two descriptions are compared by
    codes_not_compared: frozenset[str]  # faults others at a site would not share
    security: SecuritySigns  # what shows a compromise or asks for a reset
