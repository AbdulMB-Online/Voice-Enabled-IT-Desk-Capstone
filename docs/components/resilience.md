# Resilience

Retries a read that got no answer, stops sending to a service that has stopped answering, and lets calls wait for it to come back. Why it works this way: [VOI-6](../adr/VOI-6-resilience.md).

`resilience/` has no vendor code. An adapter applies it where it sends, so nothing above the adapter needs to retry or time anything.

```python
resilience = ServiceResilience.build("service", settings.service, timer, chance, listener)
async with service_ports(settings.service, resilience) as service: ...
```

`open_backing` in `bootstrap.py` does this for the app. In a test, use `connected(url)` or `resilience_for(settings)` from `tests/support/service.py`.

| Part | Where | Used by |
|---|---|---|
| Wait with full jitter | `backoff.py`, `full_jitter` | the two below |
| Read retry | `retry.py`, `ReadRetry` | the service adapter, for every `GET` |
| Wait before a resend | `resend.py`, `ResendWait` | the guard gateway |
| Breaker | `breaker.py`, `Breaker` | the service adapter, for every request |
| Waiting out an outage | `outage.py`, `OutageWait` | the queue runner |
| Time limit on a piece of work | `deadline.py`, `within` | the read retry's last attempt |
| Who is told | `events.py`, `ResilienceListener` | `observability/resilience_report.py` |

## What is sent again

| Request | Sent again? |
|---|---|
| A read with no answer (`ServiceUnreachable`) | Up to 3 times, within 12 seconds in all |
| A read that was answered, even with a refusal or a reply we cannot read | No |
| A push, a write, a handoff | Never from here. The one counted resend is made above the gateway, which waits first |
| A call start that never left, or that the breaker refused | Yes, once the service answers, within the outage budget |
| A call start whose answer was lost, or any other turn | No |
| Anything else the breaker refused (`CircuitOpen`) | No. Nothing was sent, and it is not tried again |

## The breaker

One for each outside system. Only the mock service has one so far.

- **It counts** each request once. A read counts once, after its retries, so one broken record cannot open the breaker by itself in two reads. A `TransportFailure` is a failure. A record or a documented refusal is an answer, so the service's scripted 403, 429, 503 and 504 never open it. A reply to a read that we cannot understand is neither.
- **It opens** after 5 failures in a row, or once at least half of the last 20 counted requests failed.
- **While open** it refuses reads, pushes, record writes, call starts and ordinary turns with `CircuitOpen`. A handoff and a closing turn are still sent.
- **After 30 seconds** it lets one read through as a probe. Only a probe that is answered closes it. One that fails leaves it open for another 30 seconds.

## Waiting for the service

Before a call starts, the queue runner asks `OutageWait.over`. With the breaker closed it returns at once. Otherwise it waits and probes with a status read for that call. One outage has one budget of 5 minutes, shared by every waiting call. When it is spent, calls not yet started are left unfinished: run again with `--recover`.

A call can also run into the outage with its start. The orchestrator starts it through `OutageWait.until_sent`, which waits the same way and tries again. It does so only after `ServiceUnreachable`, which proves the start never left.

## When a dependency is down

Each path is in the code that uses the dependency. Each has a test that works whole calls with only that dependency broken, and checks the outcome, the service's own audit and the writes. Why: [VOI-11](../adr/VOI-11-degraded-paths.md).

| Down | What happens | Code | Whole-call test |
|---|---|---|---|
| Identity service | Two pushes at most, then a handoff to `Q-APP-FOLLOWUP`. The caller can carry on in the app | `agents/identity.py` | `test_dependency_down.py` |
| Conversation models | Code reads the replies. What it cannot read is handed off | `agents/talking.py` | `test_dependency_down.py` |
| Triage models | A need that takes a model is handed off with `dependency_down`. Word lists still look for a compromise | `agents/triage.py` | `test_dependency_down.py` |
| Critic models | Nothing is written, and the need is handed off | `agents/critic.py` | `test_dependency_down.py` |
| Ticketing service | The breaker opens and each handoff is still tried. One that is not confirmed is listed | `breaker.py`, `orchestration/handoff_review.py` | `test_dependency_down.py` |
| PostgreSQL | No private read or write. What was missed is [saved and added later](database.md#when-the-database-stops-answering) | `guardrails/gateway.py`, `adapters/postgres/` | `tests/database/test_database_down.py`, `test_database_run.py` |
| Summary models | The template summary stands | `agents/summary.py` | `tests/orchestration/test_call_citations.py` |
| Speech, on a live call | The other vendor takes over and the question is asked again. With none left, a saved clip plays and the call goes to `Q-APP-FOLLOWUP`: [voice](voice.md#when-speech-fails) | `adapters/voice/`, `adapters/live/` | `tests/voice/test_live_whole_calls.py`, `test_speech_faults.py` |
| ClickSend | A banner file and one text message to the person on call. The email stays in the outbox, and no call is affected: [notifier](notifier.md) | `notifier/delivery.py`, `adapters/messages/` | `test_incident_email_runs.py`, `tests/notifier/test_incident_emails.py` |

`test_dependency_down.py` is in `tests/component/`. To add a dependency to it, add a `Row`.

## For your own adapter

- Turn the library's own retries off, and build a `Breaker` with your dependency's name. The name goes into traces, so it must be a short lowercase name and never an address.
- Wrap each request in `breaker.send(context, kind, work)`, with any retries inside `work`, so that it counts once. Raise a `TransportFailure` for "no usable answer" and nothing else, or the breaker will count refusals.
- Use `ReadRetry` only for requests that are safe to repeat.
- Take the `Timer` and `Chance` ports, never `asyncio.sleep` or `random`, so tests do not wait.

The [model adapter](llm.md) is an example. Its breakers are per model, and a rate limit has its own `Cooldown`, because a 429 is an answer.

## In a test

`ManualTimer` and `ScriptedChance` in `tests/support/timing.py` make waits instant and fixed: `timer.waits` lists them, and `timer.advance(30)` moves time on. `Heard` in `tests/support/resilience.py` is a listener that keeps what it was told.

## Seeing it

Each retry and breaker change is logged as `service: retry, attempt 2` or `service: opened`, and traced as a `ResilienceTrace` with the agent and call whose request caused it.

## Limits

- State is kept per process and is safe within one event loop, not across threads.
- A service that answers reads with replies we cannot understand never opens the breaker. Each such read fails closed in its own call.
- While the breaker is open, a call that ends still tries its handoff and its closing turn, at up to one timeout each.
- An outage is noticed after five failed requests, and a read that hangs takes up to 12 seconds to fail. On a single live call that can be a minute.
- A probe that hangs holds the waiting calls for its own deadline, so a wait can run over its budget by up to 12 seconds.
- There are no bulkheads. `calls.at_once` is the only cap on requests to the service.
