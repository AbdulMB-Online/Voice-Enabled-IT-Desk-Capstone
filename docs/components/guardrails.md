# Guardrails

The one way to the service. Agents get their ports from the gateway, and it applies every rule before a request leaves. Why it works this way: [VOI-5](../adr/VOI-5-guard-gateway.md).

```python
gateway = GuardGateway(service, journal=stores.journal, traces=stores.traces,
                       clock=SystemClock(), screen_events=screen_events,
                       resend=resilience.resend, injection=load_injection_signs())
call = gateway.open(call_id)             # once per call
ports = call.ports_for(Agent.TRIAGE)     # give each agent only its own
```

`service` is the fake or the real one. For a ready-made call in a test, use `GuardedWorld` in `tests/support/gateway.py`.

| In `AgentPorts` | What it is |
|---|---|
| `directory`, `catalog`, `knowledge`, `policy`, `tickets`, `personal`, `incidents`, `identity` | The same ports as before, now checked |
| `line` | `start` the call, `say` a turn |
| `lookup` | `may_read_back` a heard detail |
| `status` | The call's status, after a lost push answer |
| `approvals` | `facts_are`, `caller_answered`, `critic_answered` |
| `writes` | `write`, `found`, `not_found`, `hand_off` |
| `unread` | `unread`: says that a record could not be read. It stops nothing, and traces each one once a call |

An agent that uses a port outside its job gets `Blocked`, and nothing is sent. Every block is traced.

| Rule | Where | State |
|---|---|---|
| Who may read or change which record | `domain/authority.py` | none |
| What each agent may do | `domain/permissions.py` | none |
| Two pushes at most | `guardrails/verification.py`, `VerificationGuard` | per call |
| The caller's yes and the Critic's approval | `guardrails/approvals.py`, `ApprovalLedger` | per call |
| Numbers and secrets in what we say and write | `guardrails/outgoing.py`, `OutgoingText` | per call |
| Orders to the desk in the raw words of the caller. Traced, not stopped | `guardrails/injection.py`, words in `config/injection.json` | none |
| Credentials in what the caller said | `guardrails/caller_screen.py`, `CallerScreen` | per call |

The gateway makes one of each per call. They are safe within one event loop, not across threads.

When a rule stops something it raises `Blocked`, a `PortError` with a `BlockReason`. The reason is safe to log. The authority functions return an `Authority` instead, and only `ALLOWED` means yes.

## For Identity (VOI-15)

- Call `identity.verify`. The gateway counts the pushes. A second is allowed only after `IdentityUnavailable`, for the same employee, and the gateway waits a moment before sending it.
- A push that never left (`ServiceUnreachable`) uses no attempt. After `CircuitOpen`, do not send it again.
- `Blocked(CALLER_SPOKE)` means the caller said something after agreeing to their number. No push left and no attempt was used. Let it through: the orchestrator has the number read back again ([VOI-12](../adr/VOI-12-live-voice.md)).
- After `VerificationOutcomeUnknown`, call `status.status()`. If it names the employee you asked about, they are verified.
- Do not write your own delegate check. Read the ticket and handle `Blocked`.

## For Conversation (VOI-13, VOI-14)

- Caller text arrives as `HeardSpeech` and `HeardKeypad`, with credentials replaced by `[withheld]`.
- Check a keyed employee number with `may_read_back` too, before returning it. Identity does not ask for it again (VOI-15).
- Before saying a heard number back, call `may_read_back`. If it says no, ask again or offer the keypad, in the same words whatever the cause. A ticket needs a verified caller first. One given in two replies goes to Triage, which refuses it.
- `say(turn, plain="...")` speaks the plain words if the first are blocked. Name the template the words came from, so its own numbers pass.
- To ask about a write, pass it as `about`. Silence, a hang-up or an interruption cannot be a yes, so ask again.
- `HeardReply.turn` is the turn number that goes into `Confirmation`.

## For the Orchestrator

- Give every new `CallFacts` to `facts_are` before anything uses it. A change needs a higher revision, and cancels both approvals.
- `hand_off` always has something to send. It uses the fixed text for the reason if the summary is blocked or the journal is down.
- Once a caller is verified, their own employee ID counts as a known number.
- The mock service queues only 5 new connections and refuses the rest, so `calls.at_once` limits how many calls run together.

## For Ticket (VOI-21)

- `write` needs both approvals and uses them up.
- After `WriteOutcomeUnknown`, look the record up, then call `found` with its reference or `not_found`. Only `not_found` lets the write be sent again. `found` holds even when the journal is down.
- Once an incident is known to be recorded, by its receipt or by `found`, the gateway tells the `incidents` listener it was given ([notifier](notifier.md)). A listener that fails never fails the write.
- A no that arrives before the write leaves stops it.
- So does anything the caller says after their yes, with `Blocked(CALLER_SPOKE)`. The yes is gone and nothing was written. The orchestrator asks them again, and what they said is heard first ([VOI-12](../adr/VOI-12-live-voice.md)). A handoff is not stopped.
- `Blocked(CANNOT_KEEP_RECORDS)` means the desk's own [database](database.md) is not answering, so private reads and record writes wait. It says nothing about the caller: hand off as `DEPENDENCY_DOWN`.
- `Blocked(ALREADY_SENT)` means this record already had a write of this kind on this call.
- A block for `unknown_number` or `suspected_secret` allows one rebuild, which the Critic must review again. After a second block, hand off.

## Resends ([resilience](resilience.md))

- Reads are retried underneath the gateway, in the service adapter. Nothing else is: a retried push or write would not be counted.
- The gateway waits a moment, with jitter, before a counted second send: a push after an outage, a write that never left or was proved not recorded, and a handoff that never left. It sends nothing again by itself. Call `verify`, `write` or `hand_off` again as before, and the wait happens inside.
- Every check runs again after the wait, so an approval cancelled meanwhile stops the resend.
- After `CircuitOpen` there is no wait and nothing to send again. Hand off.
- `write` raises `AuthorityNotChecked` when the read of who may write got no answer. It was already retried, so hand off.
- In a test, `GuardedWorld.timer.waits` lists the waits, and `no_wait()` in `tests/support/resilience.py` is a wait that takes no time.

## Limits

- A sentence that mentions a password loses names, so a workspace may have to be asked for again.
- The list in `ordinary_words.py` decides what passes. Never add a name to it.
- Numbers written as larger words, such as "twenty", pass only when the template has them. Write counts in digits.
- One count needs no source: a report of one person, with no site, about a confirmed workspace, whatever count the caller confirmed, because DESK-ACCESS-2026 section 4 sets it for lost access and colleagues do not change it. The number is allowed only in its own field and in the sentence "People affected: 1.". Any other count must be the one the caller confirmed, and a shared problem's report names a site, so it is checked that way. The guard does not check the entitlement history, so it cannot tell a lost-access report from a wrong report of one.
