# Identity: who is on the phone

Sends the push that verifies a phone caller. Why it works this way: [VOI-15](../adr/VOI-15-identity.md). App callers are already signed in and never reach it.

```python
identity = Identity(ports_for(Agent.IDENTITY), pauses, settings.identity)  # one per call
result = await identity.identify(facts)  # called once, by the orchestrator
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

`attempts` counts the pushes the service received. A push that never left, the directory lookup and the status read are repeated when the service cannot be reached, and use no attempt.

It raises a `PortError` only when the directory still cannot be read or a guard refuses the push. The orchestrator then treats the caller as unverified.

## What it does not do

- **Decide who may read a ticket.** That rule is in `domain/authority.py`. Triage applies it and the guard gateway enforces it.
- **Speak.** Conversation reads the number back, and should say that a push is coming (VOI-14).
- **Ask for the number again.** Conversation has to check it with `may_read_back` first, also when it was keyed in (VOI-14).
- **Count pushes.** The gateway does, and blocks a forbidden one ([guardrails](guardrails.md)).

## Settings

| Under `identity` | Default | What it does |
|---|---|---|
| `retry_wait_seconds` | 2, and 0 offline | The wait before the second attempt, after an outage |
| `tries_when_unreachable` | 3 | How often a request that did not reach the service is sent |
| `unreachable_wait_seconds` | 0.5 | The longest wait before the next of those. It doubles, and the real wait is random |

The limit of two attempts is policy, so it is in code.

## Tests

- `tests/component/test_identity.py`: every answer the service can give, behind the real gateway.
- `tests/component/test_whole_calls.py`: build-set calls through the real Identity, Triage and Ticket, scored by the client's checker. They include delegates, strangers and callers who cannot be verified.
