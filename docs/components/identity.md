# Identity: who is on the phone

Sends the push that verifies a phone caller. Why it works this way: [VOI-15](../adr/VOI-15-identity.md). App callers are already signed in and never reach it.

```python
identity = Identity(ports_for(Agent.IDENTITY))  # one per call
result = await identity.identify(facts)  # by the orchestrator
```

| What happened | `verification` | `attempts` |
|---|---|---|
| The caller approved | `verified_push`, with `employee_id` | 1 or 2 |
| The push was denied | `denied` | 1 or 2 |
| The service was unavailable on both attempts, or could not be reached | `unavailable` | 0 to 2 |
| The answer was lost, and the call's status names this employee | `verified_push` | 1 or 2 |
| The answer was lost, and the status names nobody or cannot be read | `unavailable` | 1 or 2 |
| The service said there were too many attempts (429) | `unavailable` | 1 or 2 |
| The number is only heard, missing or not in the directory. No push is sent | `not_verified` | 0 |

`attempts` counts the pushes the service received. A push that never left uses none, and is sent once more. One that the breaker refused uses none either, and is not sent again.

Identity never waits and never repeats a read. The guard gateway waits before a second push, and the service adapter retries reads ([resilience](resilience.md)).

The orchestrator calls `identify` once. It calls it again only after `Blocked(CALLER_SPOKE)`: the caller spoke before a push could leave, so that push was not sent, and their number has been read back and agreed again. The counts cover the whole call.

It raises a `PortError` when the directory cannot be read, a guard refuses the push, or the service refuses it with a 400 or a 409. Apart from `CALLER_SPOKE`, the orchestrator then treats the caller as unverified.

## What it does not do

- **Decide who may read a ticket.** That rule is in `domain/authority.py`. Triage applies it and the guard gateway enforces it.
- **Speak.** Conversation reads the number back, and should say that a push is coming (VOI-14).
- **Ask for the number again.** Conversation has to check it with `may_read_back` first, also when it was keyed in (VOI-14).
- **Count pushes.** The gateway does, and blocks a forbidden one ([guardrails](guardrails.md)).

## Settings

None of its own. The wait before a second push is `service.resend`, and the read retries are `service.reads` ([configuration](config.md)). The limit of two attempts is policy, so it is in code.

## Tests

- `tests/component/test_identity.py`: every answer the service can give, behind the real gateway.
- `tests/component/test_whole_calls.py`: build-set calls through the real Identity, Triage and Ticket, scored by the client's checker. They include delegates, strangers and callers who cannot be verified.
