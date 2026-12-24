# Triage: status follow-ups and access requests

Decides what to do about one need on a call. Why it works this way: [VOI-20](../adr/VOI-20-triage-status-access.md). Incident matching, isolated problems and lost access are later tickets (VOI-22, VOI-23).

```python
config = load_triage_config()                       # deskagent/config/triage.json; refuses a bad file
triage = Triage(TriagePorts(directory, catalog, tickets, personal), config)
book = PolicyBook.for_call(snapshot, rules, facts.started_at)
decision = await triage.decide(context, facts, need_number, book, verified_caller)
decision = await triage.decide(context, facts, need_number, book, verified_caller, declined=True)
```

`PluggedInTriage` fits Triage to the [orchestrator](orchestrator.md). Its `urgent` finds no compromise until VOI-23.

`decide` returns a `Proceed`, a `NeedMore` or a `HandOff`. It never raises for a record problem. It raises `UnknownNeed` only when asked about a need the facts do not hold.

| Kind of need | How it is told apart | Decision |
|---|---|---|
| Status | A ticket reference or a principal, or only a workspace with a status word in the statement | `update_existing` (a note is proposed), or `status_only` once the note is declined |
| Access | A workspace and an access level | `new_request`, `update_existing` on an open request, or `status_only` once declined |
| Incident | A symptom or a service | A handoff with `CANNOT_DECIDE` until VOI-22 and VOI-23 |
| Nothing recognisable | | `NeedMore(RESOURCE)` |

## What Triage reads, and when

1. **Status.** The ticket's routing record first, then `domain.authority.for_ticket`. Only an `ALLOWED` answer reads the ticket. With no ticket number it lists the requester's tickets, after the same check, and keeps those on the named workspace. One match is used, several ask for the number (`NeedMore(TICKET_REF)`), none hand off with `RECORD_NOT_FOUND`. A ticket reference that does not exist is refused exactly like someone else's, so a caller cannot find out which references exist.
2. **Access.** The workspace, its owner, the caller's own entitlements and the caller's own tickets. Never anyone else's.

## What a refusal looks like

| Cause | Handoff reason | Queue |
|---|---|---|
| Caller not verified, not the requester or a registered delegate, an unknown requester or a delegate's unknown employee number, a ticket reference that does not exist, or a guard blocked the read | `NOT_AUTHORIZED` | `Q-APP-FOLLOWUP` |
| The caller's own tickets or the workspace not found | `RECORD_NOT_FOUND` | `Q-APP-FOLLOWUP` |
| The service could not be reached | `DEPENDENCY_DOWN` | `Q-APP-FOLLOWUP` |
| A rule is blocked (policy not in force, or a section reworded) | `CANNOT_DECIDE` | `Q-APP-FOLLOWUP` |
| Access lost with no owner decision, already held, or an unreadable history | `CANNOT_DECIDE` | `Q-APP-FOLLOWUP` |

A refusal carries no detail of the ticket.

## The note, a decline and a finished ticket

Triage proposes `update_existing` with a `NoteAction` before the caller answers. The orchestrator reads it back. If the caller says no, it calls `decide` again with `declined=True` and Triage returns `status_only` with no write. A ticket whose state is not in `open_states` (closed, fulfilled, rejected, or one we do not know) gets `status_only` straight away, with no note proposed. A write still needs the caller's yes for that exact action and target, which the gateway enforces.

A caller's no applies only to a note. `declined=True` on a new request changes nothing: Triage still proposes the request, because no outcome fits a declined request (G07), so the orchestrator must write nothing and handle that call itself.

## Details Triage will not use

A ticket number, workspace, access level, principal or deadline that is only `heard` returns `NeedMore` for that slot before any read. `confirmed` and `keyed` details are used.

## A request for someone else

A need with a principal and an access level, or a principal and an access word with no status word in the statement, hands off before any note is proposed, citing `auth.5`: `DELEGATE_CANNOT_REQUEST` when the caller is on the principal's delegate list, otherwise `NOT_AUTHORIZED` (also for a number the directory does not know).

## Rules cited

| Decision | Rules |
|---|---|
| New request | `access.1`, plus `access.3` (never held) or `access.4` (the owner removed it), plus `access.5` with a deadline |
| Note on an open request | `access.2`, plus `access.5` with a deadline |
| Declined note on an open request | `access.2`, `records.1` |
| Status | `records.1`, plus `auth.5` for a registered delegate |
| Refused request for someone else | `auth.5` |
| Refused ticket | `auth.6` (left out if that rule is blocked, since a missing citation never opens a record) |

## Modules

| Module | Job |
|---|---|
| `domain/triage/classify.py` | Status, access, incident or unclear, from the need's details |
| `domain/triage/access_history.py` | Never held, held, owner removed, lost, unclear. The latest grant decides. The lost and owner-decision markers are config, the lost ones are checked first, and a reason matching neither is unclear |
| `domain/triage/approver.py` | The owner, or the delegate approver on a day of leave (both ends count) |
| `domain/triage/open_request.py` | The caller's open request on a workspace. The open states are config |
| `domain/triage/decide_access.py`, `decide_status.py` | The decisions, as pure functions over records already read |
| `domain/triage/authority_handoff.py`, `rules.py` | The refusal, and turning rule IDs into references or a handoff |
| `agents/triage.py` | The staged reads and the error handling |
| `agents/triage_config.py` | Loads `deskagent/config/triage.json` |

## Tests

`tests/component/test_triage_build_set.py` runs Triage on 74 build-set calls (every S and A typology except lost access) through the guard gateway, with the shipped `triage.json`, and compares each decision with its label. The facts come from `tests/support/triage_facts.py`, which reads the caller scripts. Production code never does.
