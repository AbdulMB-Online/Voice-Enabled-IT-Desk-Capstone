# Ports, the fake service and the in-memory stores

`deskagent/ports/` holds the interfaces for everything outside the app. Agents import from there, never from `adapters/`. Why they look like this: [VOI-4](../adr/VOI-4-ports-and-fakes.md).

| Port | What it does | In `ServicePorts` as |
|---|---|---|
| `DirectoryReader` | Employees, delegates, out-of-office | `directory` |
| `CatalogReader` | Sites, services, dependencies, workspaces, queues | `catalog` |
| `KnowledgeReader` | Articles | `knowledge` |
| `PolicyReader` | Policy text | `policy` |
| `IdentityVerifier` | Push verification | `identity` |
| `TicketReader`, `TicketWriter` | Tickets and notes | `tickets`, `ticket_writes` |
| `PersonalRecordsReader` | Entitlements and devices | `personal` |
| `IncidentReader`, `IncidentWriter` | Incidents and reports | `incidents`, `incident_writes` |
| `HandoffWriter` | Handoffs | `handoffs` |
| `CallerChannel` | Start a call, take a turn | `caller` |
| `CallQueue` | The calls waiting, and a call's status | `queue` |
| `LLMPort` | A model reply in a shape you give | passed on its own |
| `Clock` | The time | passed on its own |

The stores are grouped in `StorePorts`:

| Port | What it holds | In `StorePorts` as |
|---|---|---|
| `GraphReader`, `GraphWriter` | Reference records, and what each service depends on | `graph`, `graph_writes` |
| `RecordsReader`, `RecordsWriter` | Steps, call records, incident signals | `records`, `record_writes` |
| `WriteJournal` | Each write, before it is sent and after | `journal` |
| `TraceSink`, `TraceReader` | What happened on a call | `traces`, `trace_reads` |

## Using them

- Every method is `async` and takes a context first: `CallContext(call_id=..., client=Agent.TRIAGE)`, or `RequestContext(client=...)` for reference records outside a call.
- Ask only for the readers you need. Only Ticket takes a writer.
- Failures are exceptions under `PortError`. `WriteOutcomeUnknown` means look the record up before any retry.
- **Nothing here checks authority for you.** That is the guard gateway (VOI-5). The fake refuses what the service refuses, so a missing check shows up as an exception.

## Using the stores

```python
stores = MemoryStores().ports()

await stores.journal.begin(call_id, key, WriteKind.TICKET, "RES-1")  # before sending
await stores.journal.settle(call_id, key, JournalState.COMMITTED, "IT-1")  # after the receipt
```

- **Journal:** if `begin` raises, send nothing. After a timeout, settle the write as `UNKNOWN` and look the record up. Settle it as `NOT_RECORDED` only when the lookup proves it did not land; that is the only state that lets it begin again.
- **Graph:** `None` means not loaded yet, so ask the service. `dependencies` is complete only when `missing` is empty.
- **Signals** advise only. They never change an outcome or an affected count.
- **Traces** take text only after the secret filter. `RedactedText` is a label for the type checker, and nothing checks it when the code runs.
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

The model answers only what was expected, in order, and checks the role, prompt name, reply shape and, if given, the data. The caller takes one listed reply per turn, including the closing one. `agrees=True` on a reply means the caller says yes to the proposed write. Anything unexpected raises an `AssertionError`, not a `PortError`, so an agent cannot recover from it. `llm.unused` and `caller.unused(call_id)` show what was never used.

Pass caller text to a model only after the secret filter. A `SecretStr` field in the data reaches the model as asterisks.

## For the HTTP adapter (VOI-27)

The service answers `call_not_active` to a write, and `call_not_started` or `call_ended` to a turn. All three are `CallNotActive`.

## Limits

- The fake does not look for secrets in what is written, which the service does. Tests of the secret filter (VOI-5) need their own checks.
- A record ignores fields it does not model, including a misspelled one when you build it by hand.
- A value outside a fixed list, such as a new access level, makes reading that record fail.

## Contract tests

`tests/ports/` runs each test once per harness in `tests/ports/conftest.py`. VOI-27 adds a harness over the mock service, and its adapters must pass the same tests. The world they use, `tests/support/world.py`, is in the mock service's own format.

The stores have their own `stores` fixture there. VOI-9 adds a harness for PostgreSQL to it.
