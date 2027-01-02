"""Closed sets of values. Where the service or checker defines one, the spelling is theirs."""

from enum import StrEnum


class Channel(StrEnum):
    APP = "app"
    PHONE = "phone"


class Slot(StrEnum):
    """A detail the caller can be asked for."""

    EMPLOYEE_ID = "employee_id"  # the service's name for it; the value is the employee number
    TICKET_REF = "ticket_ref"
    RESOURCE = "resource"
    LOCATION = "location"
    SCOPE = "scope"
    WORKED_BEFORE = "worked_before"
    DEADLINE = "deadline"
    ACCESS_LEVEL = "access_level"
    SYMPTOM = "symptom"
    SERVICE = "service"
    PRINCIPAL = "principal"
    DEVICE = "device"


class DetailStatus(StrEnum):
    HEARD = "heard"
    KEYED = "keyed"
    CONFIRMED = "confirmed"


class AccessLevel(StrEnum):
    READ_ONLY = "read-only"
    CONTRIBUTOR = "contributor"


class Outcome(StrEnum):
    RESOLVED_SELF_HELP = "resolved_self_help"
    LINK_INCIDENT = "link_incident"
    OPEN_INCIDENT = "open_incident"
    NEW_REQUEST = "new_request"
    UPDATE_EXISTING = "update_existing"
    STATUS_ONLY = "status_only"
    ROUTE_SPECIALIST = "route_specialist"
    SECURE_HANDOFF = "secure_handoff"
    SECURITY_ESCALATION = "security_escalation"


HANDOFF_OUTCOMES = frozenset({Outcome.SECURE_HANDOFF, Outcome.SECURITY_ESCALATION})


class CaseType(StrEnum):
    INCIDENT = "incident"
    SERVICE_REQUEST = "service_request"
    STATUS_FOLLOWUP = "status_followup"
    SECURITY = "security"


class Verification(StrEnum):
    VERIFIED_SESSION = "verified_session"
    VERIFIED_PUSH = "verified_push"
    DENIED = "denied"
    UNAVAILABLE = "unavailable"
    NOT_VERIFIED = "not_verified"


VERIFIED = frozenset({Verification.VERIFIED_SESSION, Verification.VERIFIED_PUSH})


class ConfirmAction(StrEnum):
    ADD_NOTE = "add_note"
    CREATE_TICKET = "create_ticket"
    OPEN_INCIDENT = "open_incident"
    LINK_INCIDENT = "link_incident"


class WriteKind(StrEnum):
    NOTE = "note"
    TICKET = "ticket"
    INCIDENT = "incident"
    REPORT = "report"
    HANDOFF = "handoff"


class JournalState(StrEnum):
    """How far a write got. Only not_recorded means it is safe to send again."""

    PENDING = "pending"
    COMMITTED = "committed"
    UNKNOWN = "unknown"
    NOT_RECORDED = "not_recorded"


class BlockReason(StrEnum):
    """Why a guard stopped something. Safe to log, trace and show."""

    AGENT_NOT_ALLOWED = "agent_not_allowed"
    NOT_VERIFIED = "not_verified"
    NOT_AUTHORIZED = "not_authorized"
    AUTHORITY_UNKNOWN = "authority_unknown"
    ALREADY_VERIFIED = "already_verified"
    VERIFICATION_IN_PROGRESS = "verification_in_progress"
    VERIFICATION_LIMIT = "verification_limit"
    VERIFICATION_DENIED = "verification_denied"
    VERIFICATION_UNKNOWN = "verification_unknown"
    WRONG_CALL = "wrong_call"
    ALREADY_STARTED = "already_started"
    ALREADY_SENT = "already_sent"
    WRONG_QUESTION = "wrong_question"
    NOT_CONFIRMED = "not_confirmed"
    NOT_REVIEWED = "not_reviewed"
    CRITIC_REFUSED = "critic_refused"
    CALLER_SPOKE = "caller_spoke"  # after their yes, so it may have been to take it back
    STALE_FACTS = "stale_facts"
    UNKNOWN_NUMBER = "unknown_number"
    SUSPECTED_SECRET = "suspected_secret"
    CANNOT_KEEP_RECORDS = "cannot_keep_records"  # the desk's own database is not answering


class TicketType(StrEnum):
    REQUEST = "request"
    INCIDENT = "incident"


class TicketState(StrEnum):
    OPEN = "open"
    RESOLVED_FIRST_CONTACT = "resolved_first_contact"


class HandoffReason(StrEnum):
    CREDENTIAL_RESET = "credential_reset"
    SUSPECTED_COMPROMISE = "suspected_compromise"
    VERIFICATION_DENIED = "verification_denied"
    VERIFICATION_UNAVAILABLE = "verification_unavailable"
    NOT_AUTHORIZED = "not_authorized"
    DELEGATE_CANNOT_REQUEST = "delegate_cannot_request"
    NO_RESPONSE = "no_response"
    RECORD_NOT_FOUND = "record_not_found"
    CANNOT_DECIDE = "cannot_decide"
    CRITIC_REFUSED = "critic_refused"
    DEPENDENCY_DOWN = "dependency_down"


class CriticCode(StrEnum):
    """Why a write was refused. The first refusal on a call sends the need back to Triage.

    A suspected compromise is the exception: the call goes to security at once.
    """

    WRONG_TARGET = "wrong_target"
    WRONG_FIELDS = "wrong_fields"
    MISSING_EVIDENCE = "missing_evidence"
    POLICY_MISMATCH = "policy_mismatch"
    STALE_FACTS = "stale_facts"
    SUMMARY_OVERCLAIMS = "summary_overclaims"
    SECRET_IN_SUMMARY = "secret_in_summary"
    SUSPECTED_COMPROMISE = "suspected_compromise"


class Agent(StrEnum):
    CONVERSATION = "conversation"
    IDENTITY = "identity"
    TRIAGE = "triage"
    TICKET = "ticket"
    CRITIC = "critic"
    ORCHESTRATOR = "orchestrator"


class ReplyKind(StrEnum):
    """What came back after the desk spoke, without a word of it."""

    SPEECH = "speech"
    INTERRUPTION = "interruption"  # speech that began before the desk had finished
    KEYPAD = "keypad"
    SILENCE = "silence"
    HANGUP = "hangup"


class StepKind(StrEnum):
    VERIFY = "verify"
    LOOKUP = "lookup"
    READ_BACK = "read_back"
    CORRECTION = "correction"
    INCIDENT_MATCH = "incident_match"
    ARTICLE_SELECTED = "article_selected"
    INSTRUCT = "instruct"
    DECISION = "decision"
    CRITIC_REVIEW = "critic_review"
    WRITE = "write"
    HANDOFF = "handoff"


class StepResult(StrEnum):
    OK = "ok"
    FAILED = "failed"
    UNKNOWN = "unknown"


class AttemptResult(StrEnum):
    """What the caller reported after being given an article step."""

    FIXED = "fixed"
    STILL_FAILING = "still_failing"
    NO_ANSWER = "no_answer"
    COULD_NOT_TRY = "could_not_try"  # unable or unwilling: never told as a step that failed


class GoalEnd(StrEnum):
    """Why Conversation came back to the orchestrator."""

    REACHED = "reached"
    DECLINED = "declined"  # a no to the write
    # Early returns: the goal may no longer be the right one.
    CHANGED = "changed"  # the caller interrupted, or changed something else
    SECURITY_CONCERN = "security_concern"  # Triage decides what it is
    UNRESOLVED = "unresolved"  # understood, but Conversation may not look it up
    # The call cannot go on.
    GAVE_UP = "gave_up"  # every try used
    SILENT = "silent"  # no answer, after a repeat and the offer of the app
    HUNG_UP = "hung_up"


class RecordKind(StrEnum):
    EMPLOYEE = "employee"
    SITE = "site"
    BUILDING = "building"
    SERVICE = "service"
    RESOURCE = "resource"
    INCIDENT = "incident"
    ARTICLE = "article"
    POLICY = "policy"
    ROUTING = "routing"
    TICKET = "ticket"
    ENTITLEMENTS = "entitlements"
    DEVICES = "devices"


class PushResult(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"


class IdentityMethod(StrEnum):
    PUSH = "push"
    APP_SESSION = "app_session"


class IncidentStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class IncidentFilter(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    ALL = "all"


class ArticleStatus(StrEnum):
    CURRENT = "current"
    ARCHIVED = "archived"


class ModelRole(StrEnum):
    """What a model is asked to do. Agents name a role, never a model."""

    CONVERSATION = "conversation"
    TRIAGE = "triage"
    CRITIC = "critic"
    SUMMARY = "summary"


class ResilienceEvent(StrEnum):
    """What a retry or a breaker did about one outside system."""

    RETRY = "retry"  # a read is being sent again
    OPENED = "opened"  # the breaker stopped sending
    PROBING = "probing"  # one read is let through to test the system
    CLOSED = "closed"  # the probe was answered, so sending goes on
    REFUSED = "refused"  # a request was not sent because the breaker is open


class UnreadPart(StrEnum):
    """The part of a record that arrived and could not be read."""

    CONDITIONS = "conditions"  # which laptops an article is for
    STEPS = "steps"  # what an article says to do
    # An article passed over because it seems to explain a policy. That is right for most, so a
    # person should look: one with steps in a form nobody thought of ends up here too.
    NO_STEPS_FOUND = "no_steps_found"
    REMOVED_REASON = "removed_reason"  # who decided that access was removed
    WAVES = "waves"  # which migration waves an incident covers
    SHAPE = "shape"  # a field is missing, or is written in a way the contract does not allow
