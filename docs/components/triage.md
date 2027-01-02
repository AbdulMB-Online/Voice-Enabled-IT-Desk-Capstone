# Triage: status, access, lost access, shared problems and security

Decides what to do about one need on a call. Why it works this way: [VOI-20](../adr/VOI-20-triage-status-access.md), [VOI-22](../adr/VOI-22-incident-matching.md) and [VOI-23](../adr/VOI-23-security-lost-access-self-help.md).

```python
config = load_triage_config()                       # deskagent/config/triage.json; refuses a bad file
triage = Triage(TriagePorts(directory, catalog, tickets, personal, incidents, knowledge, llm), config)
book = PolicyBook.for_call(snapshot, rules, facts.started_at)
handoff = await triage.urgent(context, facts, book)     # a compromise, or None
decision = await triage.decide(context, facts, need_number, book, verified_caller)
decision = await triage.decide(context, facts, need_number, book, verified_caller, declined=True)
```

`PluggedInTriage` fits Triage to the [orchestrator](orchestrator.md). It adds the `case_type` seen so far to every `NeedMore`, so a call that ends early still reports one.

`decide` returns a `Proceed`, a `NeedMore` or a `HandOff`. It never raises for a record problem. It raises `UnknownNeed` only when asked about a need the facts do not hold.

| Kind of need | How it is told apart | Decision |
|---|---|---|
| Status | A ticket reference or a principal, or only a workspace with a status word in the statement. Also a workspace with no access level that the caller has an open request for, unless they asked for access or part of what they said was withheld ([why](../adr/VOI-23-their-own-request.md)). An access word said of a ticket they already have, such as "the access ticket I opened", does not ask for access. For a caller who was not verified, such a phrase makes the handoff a status follow-up ([why](../adr/VOI-23-a-ticket-they-say-they-have.md)) | `update_existing` (a note is proposed), or `status_only` once the note is declined |
| Access | A workspace and an access level | `new_request`, `update_existing` on an open request, or `status_only` once declined. Access that was lost goes the way below |
| Incident | A symptom or a service | `link_incident` or `open_incident` for a shared problem. A problem only the caller has goes to self-help |
| Nothing recognisable | | `NeedMore(RESOURCE)` |

## Compromise and resets

Both are answered before identity, and neither reads a record.

| What the caller said | Answer |
|---|---|
| A shared password or code (not an offer to give us one), a sign-in prompt they did not start, or a contact claiming to be IT | `security_escalation` to `Q-SECOPS`, rule `security.1`. The call ends |
| A forgotten, expired or broken password or second factor, with no ticket, workspace, service or other people named, and not a follow-up, an unwanted reset or one already done | `secure_handoff` to `Q-IDENTITY-RECOVERY`, rule `security.2` |

`urgent` checks the words in `security` in `triage.json` (`domain/triage/security.py`), then asks the `triage` model role about what they passed (prompt `compromise`). The model can raise a concern, never clear one, and `unsure` counts as yes. A rule that is blocked drops the citation and keeps the handoff. When you change the words, add the sentence to `tests/domain/triage/test_security_signs.py` first.

## What Triage reads, and when

1. **Status.** The ticket's routing record first, then `domain.authority.for_ticket`. Only an `ALLOWED` answer reads the ticket. With no ticket number it lists the requester's tickets, after the same check, and keeps those on the named workspace. One match is used, several ask for the number (`NeedMore(TICKET_REF)`), none hand off with `RECORD_NOT_FOUND`. A ticket reference that does not exist is refused exactly like someone else's, so a caller cannot find out which references exist. A number settles whose ticket it is, so a principal named with it is not used ([why](../adr/VOI-23-anothers-ticket.md)).
2. **Access.** The workspace, its owner, the caller's own entitlements and the caller's own tickets. Never anyone else's.

## A shared problem

1. It needs a service, a symptom, an affected count and where the caller is today. A missing one is asked for. A heard symptom is used; the others must be confirmed, and a keyed count is not enough.
2. Triage asks the catalog for every component the service relies on ([VOI-9](../adr/VOI-9-database.md)), then keeps the incidents on one of them, at the caller's site, open when the call started.
3. If any are left, the `triage` model role sorts the caller's symptom and each incident into a code from `symptom_codes` (prompt `symptom`). The caller's symptom is sorted in the sentence it was said in, when the words copied out are part of that sentence ([VOI-23](../adr/VOI-23-symptom-in-its-sentence.md)). If either is `other`, it asks the model whether the two describe the same symptom (prompt `same_symptom`). Model input is screened in the [model adapter](llm.md), not here.

| What is left | Decision |
|---|---|
| Exactly one with the same symptom | `link_incident`, owned by the incident's group. Rules `triage.2`, `triage.3` |
| None, or only different symptoms | `open_incident`, owned by the service's group. Rules `triage.2`, `triage.4` |
| `unsure` with no match, when the caller's own symptom is `other` | The symptom is asked for again, once for each need ([VOI-23](../adr/VOI-23-asking-what-goes-wrong.md)). The same result a second time hands off |
| Two with the same symptom, any other `unsure` with no match, or a component that did not load | A handoff with `CANNOT_DECIDE` |
| The model failed | A handoff with `DEPENDENCY_DOWN` |

## Lost access

A workspace whose latest grant was removed with no owner decision (DESK-ACCESS-2026 section 4). The entitlement history decides, never the caller's memory. It applies to a need Conversation recorded as access and to one recorded as a fault ("it says I have no access"), and no access level is needed. A fault that two or more people share stays a shared problem unless the words are about access (`access_words`). When the words are not about access and no count is confirmed, Triage asks how many are affected first. This path asks the caller to confirm only the workspace, a principal and a deadline.

A removal reason is matched against the markers first. One that has words and matches none goes to a model, which says only whether the owner decided it and quotes the words that show it (`domain/removal.py`, prompt `removal_reason`). With no model, no quote or no clear answer, it is unclear ([VOI-35](../adr/VOI-35-a-model-reads-removal-reasons.md)).

1. Triage walks the components of the workspace's service and reads the incidents on them that were open when the call started. There is no site test.
2. `waves_named` reads the wave numbers in each one's title and summary.

| What is left | Decision |
|---|---|
| One incident names the workspace's wave | `link_incident` for one person, owned by the incident's group |
| None, and no open incident ticket of the caller's for the workspace | `route_specialist` with an incident ticket for `GRP-IAM` (`iam_group`) |
| None, and one such ticket | `update_existing` with a note, or `status_only` once declined |
| Two incidents or two tickets, a wave that cannot be read, or a component that did not load | A handoff with `CANNOT_DECIDE` |

A range, "and later", words after a number where punctuation or the end is expected, a sentence that leaves a wave out, a wave written in words, or any other number or number word after the first list, even in a later sentence, counts as unreadable. The policy fixes the count at one, so the [guard](guardrails.md) accepts it on a report with no site about a workspace the caller confirmed, whatever count they confirmed. `domain/lost_report.py` says when, for the guard and the ticket agent alike. A stated deadline goes on the report as well as on a ticket (section 5). A removal with an unclear reason hands off, told as a fault too. A fault with no agreed count and no access words is asked how many are affected first, because it may be shared.

## A problem only the caller has

DESK-TRIAGE-2026 section 5. A need naming another person is refused before anything is read, as on every incident path. It needs a service, a symptom and a count of one, and reads the caller's own tickets and devices.

A fault on a named workspace the caller never held, or that its owner removed, is decided as an access request before any of this when the caller is the only one affected: only a new request can give it (DESK-ACCESS-2026 sections 3 and 4). So does a level the caller names and does not hold, when they hold the workspace and nothing of theirs on it was ever removed. The history decides this, not the caller's words, and the level is asked for when none was given ([VOI-23](../adr/VOI-23-request-from-a-fault.md)). Words about a workspace or permissions with no workspace named (`workspace_words` with `access_words`, or `permission_words`) ask which one first. With no confirmed count, an unnamed workspace asks how many are affected before that, and so does a named one the caller is not owed when their words are not about access ([VOI-29](../adr/VOI-29-what-the-clients-callers-say.md)). A count of two or more stays a shared problem.

1. **An open incident ticket** of the caller's for the workspace they named, or else the service, gets a note. Two or more hand off, and so does any other open ticket of any type on the same workspace or service, because the Critic would refuse the note. A named workspace with a ticket only on its service hands off, because the Critic would refuse both a note and a second ticket.
2. **The laptop.** The only one on record, or else the one the caller identifies. Triage asks `NeedMore(DEVICE)` and matches `unresolved` words against their own devices. A reply counts only when every word besides the laptop's name is known to be harmless or a fault. "Using", "on" and "this is" must come right before the name, so "I am using this one" settles nothing. Still unclear hands off.
3. **The article.** Current ones for the service that have steps or a condition line, and whose condition line the laptop meets (`domain/triage/articles.py`), then the symptom, compared as for incidents. An article is known by its title, and by its `Symptom:` line when it has one. Its steps are the lines after `Steps:`, or else its first run of numbered lines ([VOI-23](../adr/VOI-23-the-services-own-formats.md)). That includes asking for the symptom again when the caller's words are too thin to compare.
4. **One step at a time,** as `NeedMore` with a `StepWanted`. `decide` takes the answers in `tried`, where the last one for a step counts.

| What happened | Decision |
|---|---|
| A step fixed it | `resolved_self_help`: a resolved ticket for `GRP-DESK` (`desk_group`) with the article |
| Every step failed, or no article fits | `route_specialist`: an open ticket for the service's group |
| A step the caller could not or would not do | The same, with no more steps |
| No answer to a step | A handoff with `NO_RESPONSE` |
| Two articles fit, or a symptom, a condition line or the steps of the one that fits cannot be read | A handoff with `CANNOT_DECIDE` |
| The model failed | A handoff with `DEPENDENCY_DOWN` |

Conversation gives the step and hears how it went ([conversation.md](conversation.md)).

## What a refusal looks like

| Cause | Handoff reason | Queue |
|---|---|---|
| Caller not verified, not the requester or a registered delegate, an unknown requester or a delegate's unknown employee number, a ticket reference that does not exist, or a guard blocked the read | `NOT_AUTHORIZED` | `Q-APP-FOLLOWUP` |
| The caller's own tickets or the workspace not found | `RECORD_NOT_FOUND` | `Q-APP-FOLLOWUP` |
| The service or the Triage models could not be reached | `DEPENDENCY_DOWN` | `Q-APP-FOLLOWUP` |
| A rule is blocked (policy not in force, or a section reworded) | `CANNOT_DECIDE` | `Q-APP-FOLLOWUP` |
| Access already held, or a removal whose reason neither the markers nor the model can settle | `CANNOT_DECIDE` | `Q-APP-FOLLOWUP` |

A refusal carries no detail of the ticket.

## The note, a decline and a finished ticket

Triage proposes `update_existing` with a `NoteAction` before the caller answers. The orchestrator reads it back. If the caller says no, it calls `decide` again with `declined=True` and Triage returns `status_only` with no write. A ticket whose state is not in `open_states` (closed, fulfilled, rejected, or one we do not know) gets `status_only` straight away, with no note proposed. A write still needs the caller's yes for that exact action and target, which the gateway enforces.

A caller's no applies only to a note. `declined=True` on a new request changes nothing: Triage still proposes the request, because no outcome fits a declined request (G07), so the orchestrator must write nothing and handle that call itself.

## Details Triage will not use

A ticket number, workspace, access level, principal or deadline that is only `heard` returns `NeedMore` for that slot before any read. `confirmed` and `keyed` details are used, except an affected count or a deadline, which must be `confirmed`: the write guard accepts nothing else. On the status path a deadline is asked about only when a note will be proposed. Two exceptions: a principal named with a ticket number is not asked about, and a number that arrives as `unresolved` was given twice and could not be read back, so it is checked and may only be refused.

## What the caller is told

A decision about a ticket the caller may hear about carries a `ticket_status`: the reference, the state and who owns the next step. It is filled only after the authority check.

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
| `domain/triage/access_history.py` | Never held, held, owner removed, lost, unclear. The latest grant decides. The lost, owner-decision and job markers are config. A statement that no owner decided is checked first, then the owner's decision, then a job alone, which is lost. A reason matching none is read by a model, or else unclear. Also whether the caller holds a workspace only at other levels than the one named, with nothing ever removed |
| `domain/triage/approver.py` | The owner, or the delegate approver on a day of leave (both ends count) |
| `domain/triage/open_request.py` | The caller's open request on a workspace. The open states are config |
| `domain/triage/decide_access.py`, `decide_status.py` | The decisions, as pure functions over records already read |
| `domain/triage/incident_match.py`, `decide_incident.py` | The four match tests, and link or open |
| `domain/triage/lost_access.py` | Reading wave numbers, the covering incident, and link, note or ticket |
| `domain/triage/articles.py`, `devices.py` | Who an article is for and its steps, and which laptop the caller means |
| `domain/triage/self_help.py` | Note, next step, resolved or specialist |
| `domain/triage/symptom.py` | What the model is asked about symptoms, and its replies |
| `domain/triage/authority_handoff.py`, `rules.py` | The refusal, and turning rule IDs into references or a handoff |
| `agents/triage.py` | The staged reads and the error handling |
| `agents/triage_config.py` | Loads `deskagent/config/triage.json` |

## Tests

`tests/component/test_triage_self_help_build_set.py` runs Triage on every build-set call where only the caller has the problem, answering each step as the script says.

`tests/component/test_triage_build_set.py` runs Triage on every S and A build-set call through the guard gateway, with the shipped `triage.json`, and compares each decision with its label. The facts come from `tests/support/triage_facts.py`, which reads the caller scripts. Production code never does.

`tests/component/test_triage_incident_build_set.py` does the same for the 78 shared-problem calls, with the generator's own answers in place of the model.
