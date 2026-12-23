# Ports and fake adapters

**Date:** 2026-12-22 · **Status:** Accepted. Review of the shared contracts by Dheepthi and Sanket is still to come.

**Context:** Three people build against the same outside systems before the real adapters exist. A fake that is more forgiving than the service would let an authority mistake pass every test.

**Decision**

- **Async:** port methods are `async def`, so live voice can hear an interruption while a lookup or a model call is running.
- **Real adapters:** the HTTP adapters for the mock service are their own ticket, VOI-27, straight after VOI-4. VOI-4 has the interfaces, the service record models, the fakes and the contract tests, which VOI-27's adapters must also pass.
- **Boundaries:** authority enforcement stays in VOI-5 and resilience in VOI-6.
- **Scope:** ports for the service, the model, the caller, storage, policy and the clock. Speech ports come with VOI-12, email and broadcast ports with VOI-17.
- **Reads and writes** are separate interfaces, so an agent that may only read is never handed a way to write.
- **The fake service follows the service's rules.** It refuses what the service refuses, and a test can switch on an identity outage or a write timeout.
- **Fake records:** tests build small sets. A loader can also fill the fake from the build set.
- **Model calls:** an agent sends a role, a prompt name, the data to fill in and the shape it wants back. It holds no prompt text.

**Details**

- **Records** are frozen models in `contracts/`, built on `Contract`, with only the fields the API serves. Fields we don't model are ignored, so a new field in a response does not stop a call.
- **Errors:** each failure has its own exception under `PortError`.
- **Attribution:** every method takes a context with the typed `CallId` and the agent making the request, which the adapters send as `X-Call-Id` and `X-Client`. Reference reads can be made outside a call.
- **Scripted model:** it checks the role, the prompt name and the reply shape it expects, and fails on a call a test did not expect. Replaying recorded replies comes with VOI-7.
- **Fake caller:** a test lists its replies and may list the agent turns it expects. It does not recreate the simulator.
- **Policy:** its port, fake and contract tests are in the first pull request.
- **Build-set loader:** test code only. It loads what the API serves, never the caller scripts or the labels, so nothing in `deskagent/` reads a data file.
- **Stores:** the graph, record and trace stores get only the operations the build plan names. VOI-9 can add more.

**Added with the second pull request**

- **Queue:** the call list and a call's status are their own port, `CallQueue`, apart from the caller channel.
- **Clock:** `Clock.now()` is not `async`, because it does no I/O. There are two clocks: one fixed to a time, such as a call's start, and one that follows the machine.

**Added with the third pull request**

- **Graph:** reference records and what a service depends on. The build plan also gives the graph rule queries such as `match_incident`, `approver_for`, `may_read`, `prior_access` and `article_for`. They are left to `domain/`, because they need live or private data, which the graph must not hold.
- **An incomplete graph says so.** `dependencies` names the components it has not loaded, so a missing record is not mistaken for "not affected". This works whether records are loaded at startup or as calls name them (decision 8, still open).
- **Write journal:** its own port. A fourth state, `not_recorded`, is added to the plan's pending, committed and unknown. It means a lookup proved the write did not land, and only then can the same write begin again.
- **Records:** steps, call records and incident signals hold IDs and codes, with no field for a name or a caller's words.
- **Traces:** typed events with no field for a whole record. Reading is apart from recording.
- **Left out:** the notifier's outbox (VOI-17), PostgreSQL and the trace export (VOI-9), and what to do when a store is down (VOI-11).

**Delivery:** three pull requests, each test first.

1. Service records, service ports, their fakes and contract tests. Dheepthi and Sanket review the new contracts.
2. Model, caller and clock ports with their fakes.
3. Graph, record and trace stores.

**Rejected:** synchronous ports, which would need threads for live voice; one interface per system, which leaves writing to a run-time check only; a fake that stores anything, which hides authority mistakes; starting `runtime.py` in place of a fake.

**Consequences**

- Agent code and its tests use `await`, and tests need an async plugin.
- The fake repeats some of `runtime.py`'s rules. The shared contract tests show when the two differ, from VOI-27 on.
