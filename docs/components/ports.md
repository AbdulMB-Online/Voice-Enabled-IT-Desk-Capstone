# Ports, the fake service and the in-memory stores

`deskagent/ports/` holds the interfaces for everything outside the app. Agents import from there, never from `adapters/`. Why they look like this: [VOI-4](../adr/VOI-4-ports-and-fakes.md).

| Port | What it does | In `ServicePorts` as |
|---|---|---|
| `DirectoryReader` | Employees, delegates, out-of-office | `directory` |
| `CatalogReader` | Sites, services, what a service depends on, workspaces, queues | `catalog` |
| `KnowledgeReader` | Articles | `knowledge` |
| `PolicyReader` | Policy text | `policy` |
| `IdentityVerifier` | Push verification | `identity` |
| `TicketReader`, `TicketWriter` | Tickets and notes | `tickets`, `ticket_writes` |
| `PersonalRecordsReader` | Entitlements and devices | `personal` |
| `IncidentReader`, `IncidentWriter` | Incidents and reports | `incidents`, `incident_writes` |
| `HandoffWriter` | Handoffs | `handoffs` |
| `CallerChannel` | Start a call, take a turn, and say whether the caller has spoken since | `caller` |
| `VoiceLine` | On a live call only: say this, and tell me what the caller did ([voice](voice.md)) | used by the live `caller` |
| `CallQueue` | The calls waiting, and a call's status | `queue` |
| `LLMPort` | A model reply in a shape you give ([models](llm.md)) | passed on its own |
| `MessageSender` | Emails about new incidents, and a text message ([notifier](notifier.md)) | used only by the notifier |
| `IncidentListener` | Hears from the guard gateway that an incident is recorded | passed on its own |
| `Clock` | The time | passed on its own |

The stores are grouped in `StorePorts`:

| Port | What it holds | In `StorePorts` as |
|---|---|---|
| `GraphReader`, `GraphWriter` | Reference records, and what each service depends on | `graph`, `graph_writes` |
| `RecordsReader`, `RecordsWriter` | Steps, call records, incident signals | `records`, `record_writes` |
| `WriteJournal` | Each write, before it is sent and after | `journal` |
| `TraceSink`, `TraceReader` | What happened on a call | `traces`, `trace_reads` |
| `TraceMirror`, `ModelTexts` | Shown each event the trace file holds, with its line number, and the text of each model request. Only [Phoenix](phoenix.md) is one | none |

`PossibleIncidentList` is passed on its own. It holds what the desk lead is told: [signals](signals.md).

A run keeps them in memory, or in PostgreSQL when it is given a database: [database](database.md). It reads `catalog` and `knowledge` through the graph, so a record is asked for once.

`Checkpoints` holds each call's result, so a run can be finished after a crash. `redraft` replaces only the summary of a kept result. It and the journal are kept in memory for tests, and in the run folder (`adapters/files/`) for a real run. `Outbox` and `Banner` are the notifier's own, and live in the run folder too. The interfaces of the agents themselves are in `ports/agents.py`: see [orchestrator](orchestrator.md).

## Using them

- Every method is `async` and takes a context first: `CallContext(call_id=..., client=Agent.TRIAGE)`, or `RequestContext(client=...)` for reference records outside a call.
- Ask only for the readers you need. Only Ticket takes a writer.
- `caller.has_spoken(context)` is the exception: it is not `async`, because it asks no outside system. Only the guard gateway calls it. The simulator always answers no. A channel that answers yes gives what was said back from the next turn, as an interruption, and still speaks a closing turn.
- Failures are exceptions under `PortError`. `WriteOutcomeUnknown` means look the record up before any retry.
- `catalog.dependencies(service)` gives every component a service relies on, through any number of others. `missing` names the parts that have no record: treat the answer as incomplete, and hand off.
- **These ports check nothing.** Agents get checked ones from the guard gateway: [guardrails](guardrails.md). Do not give an agent `ServicePorts`.

## Using the stores

```python
stores = MemoryStores().ports()

await stores.journal.begin(call_id, key, WriteKind.TICKET, "RES-1")  # before sending
await stores.journal.settle(call_id, key, JournalState.COMMITTED, "IT-1")  # after the receipt
```

- **Journal:** if `begin` raises, send nothing. The one exception is a handoff with a predefined text ([VOI-5](../adr/VOI-5-guard-gateway.md)). After a timeout, settle the write as `UNKNOWN` and look the record up. Settle it as `NOT_RECORDED` only when the lookup proves it did not land; that is the only state that lets it begin again.
- **Graph:** `None` means not loaded yet, so ask the service. `dependencies` is complete only when `missing` is empty.
- **Signals** advise only. They never change an outcome or an affected count.
- **Traces** hold no spoken words. A `TurnTrace` has the act, the slot, how many words the prompt had and the kinds of reply. `RequestTrace` is a request that was sent to the service, and `GraphTrace` is a read the reference graph answered instead. For the wording of a call, read the service's own transcript.
- `MemoryStores.go_down()` makes every store raise `StoreUnavailable`.

## Writing a test against the fake

```python
from deskagent.adapters.fake import FakeDesk, fake_ports
from support.loader import load_build_set  # tests only

desk = FakeDesk(load_build_set())
desk.set_caller(CallId("CALL-B011"), EmployeeId("EMP-6931"))  # who is on the line
desk.start_call(CallId("CALL-B011"))
ports = fake_ports(desk)
```

`deny_push`, `identity_outage` and `lose_next_acknowledgement` make things go wrong. `desk.violations`, `desk.writes` and `desk.requests` show what happened. The loader takes records only, so a test says who is on the line.

## Scripting the model and the caller

```python
llm = ScriptedLLM()
llm.expect(ModelRole.TRIAGE, "symptom", SymptomReply(code="save"))

caller = FakeCaller(desk)
caller.answers(CallId("CALL-B011"), CallerReply(events=(NoInputEvent(),), expect=my_turn))
ports = fake_ports(desk, caller)
```

The model answers only what was expected, in order, and checks the role, prompt name, reply shape and, if given, the data. The caller takes one listed reply per turn, including the closing one. `caller.speaks_late(call_id, event)` makes the caller say something while nobody is asking. `agrees=True` on a reply means the caller says yes to the proposed write. Anything unexpected raises an `AssertionError`, not a `PortError`, so an agent cannot recover from it. `llm.unused` and `caller.unused(call_id)` show what was never used.

Pass caller text to a model only after the secret filter. A `SecretStr` field in the data reaches the model as asterisks.

## Using the real service

```python
async with service_ports(settings.service, resilience) as ports:
    ...
```

`service_ports` gives the same `ServicePorts` as the fake, backed by `tools/runtime.py`. The timeouts are in `base.yaml`. A read that gets no answer is tried again, and every request goes through a breaker: see [resilience](resilience.md). Anything but a read is sent once.

When the answer to something we sent is lost, it may still have happened:

| Error | What to do |
|---|---|
| `WriteAnswerLost`, a kind of `WriteOutcomeUnknown` | Look the record up before any retry |
| `VerificationOutcomeUnknown` | **Never push again.** Read `queue.status`: carry on if it names the caller as verified, hand off if not |
| `TurnOutcomeUnknown` | The caller may have heard it. The agent decides |
| `ServiceUnreachable` | A read failed after its retries, or nothing was sent |
| `CircuitOpen`, a kind of `ServiceUnreachable` | The breaker refused it, so nothing was sent. Do not send it again; hand off |
| `AuthorityNotChecked`, not a transport failure | The gateway could not read who may make a write, so nothing was sent. Hand off |

Except for the last, these are all `TransportFailure`, the only errors a circuit breaker counts, apart from `CircuitOpen`, which it raises itself. `UnexpectedReply` is a read we could not understand. `desk.lose_next_push_answer(call_id)` makes the fake lose the answer to a push.

Cancelling a task does not recall a request already sent, so treat a cancelled write as one with an unknown outcome.

Restarting a call makes the service forget a denied push, so never restart one. Why it works this way: [VOI-27](../adr/VOI-27-http-adapters.md).

## Limits

- The fake does not look for secrets in what is written, which the service does. Tests of the secret filter (VOI-5) need their own checks.
- A record ignores fields it does not model, including a misspelled one when you build it by hand.
- A value outside a fixed list, such as a new access level, makes reading that record fail.

## Contract tests

`tests/ports/` runs each service test three times: against the fake, against `tools/runtime.py`, and against the fake read through the graph. `tests/component/test_build_set_records.py` also reads the build set through both and compares the answers. The world they use, `tests/support/world.py`, is in the mock service's own format.

The stores have their own `stores` fixture there: in memory, and in PostgreSQL with `make check-db`.
