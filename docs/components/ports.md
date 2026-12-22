# Ports and the fake service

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

## Using them

- Every method is `async` and takes a context first: `CallContext(call_id=..., client=Agent.TRIAGE)`, or `RequestContext(client=...)` for reference records outside a call.
- Ask only for the readers you need. Only Ticket takes a writer.
- Failures are exceptions under `PortError`. `WriteOutcomeUnknown` means look the record up before any retry.
- **Nothing here checks authority for you.** That is the guard gateway (VOI-5). The fake refuses what the service refuses, so a missing check shows up as an exception.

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

## Limits

- The fake does not look for secrets in what is written, which the service does. Tests of the secret filter (VOI-5) need their own checks.
- A record ignores fields it does not model, including a misspelled one when you build it by hand.
- A value outside a fixed list, such as a new access level, makes reading that record fail.

## Contract tests

`tests/ports/` runs each test once per harness in `tests/ports/conftest.py`. VOI-27 adds a harness over the mock service, and its adapters must pass the same tests. The world they use, `tests/support/world.py`, is in the mock service's own format.
