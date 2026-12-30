# Database: graph, call records, traces

**Date:** 2026-12-26 · **Status:** Accepted by Abdul, who also reviews the pull request alone. The shared contracts it changes are in a commit of their own. It builds on [VOI-4](VOI-4-ports-and-fakes.md), [VOI-6](VOI-6-resilience.md), [VOI-8](VOI-8-orchestrator.md) and `decision.md` entries 1, 3, 4 and 8.

**Context:** The stores were in memory only, so a crash lost every step and trace. Nothing filled or read the reference graph, and nothing recorded turns, steps or requests as traces, although the brief asks for all of them. We don't know if Docker is allowed on the holdout machine. Every run uses the same call IDs.

**Decision**

- **The database is optional.** With an address set, the stores use PostgreSQL. With none, they stay in memory and the run says so. If an address is set and the database cannot be used at the start, the run stops before any call.
- **Everything belongs to one run.** A run has an ID, kept in its run folder, so `--recover` goes on with the same one. The graph starts empty, and records are read only within the run. Old runs stay until someone deletes them ([how](../components/database.md)).
- **The run folder stays the authority for recovery.** The write journal and each call's result are files there, with or without a database. The build plan put the journal in PostgreSQL.
- **The graph fills as calls need records,** and later calls in the run read from it. This accepts decision 8. It sits below the guard gateway, so every check still applies. Name searches always go to the service, because saved records cannot show that a search is complete.
- **Triage asks the graph what a service depends on.** The Critic keeps its own walk, so a mistake in the query cannot approve itself.
- **When the database stops answering during a run:**
  - Reference records come from the service.
  - Private reads and every record write are refused with `cannot_keep_records`, and the call is handed off. That covers a record the call already holds: the overlay answers nothing meanwhile, so the gateway decides again. It also covers records that go down after a private read: Triage's decision is used only if the steps behind it were saved and the database still answers. A handoff is always used, and so is a decision on a call that read nothing private. A handoff is still made, as when the journal is down ([VOI-5](VOI-5-guard-gateway.md)).
  - What could not be kept is counted, and the run reports that its history is incomplete.
  - Work goes on as usual after the next request the database answers.
- **Only operations that are safe to repeat are retried:** 3 attempts from 50 ms with full jitter, inside one short deadline, behind a breaker of the database's own. Every operation is written to be repeatable, so that is all of them.
- **A trace holds no spoken words,** only codes, lengths and timing. The service keeps the transcript.
- **A request and a graph answer are different traces.** Each request sent to the service has one `RequestTrace`, a retry included, so they line up with the service's audit. A read the graph answered has a `GraphTrace`.
- **Traces are exported to `traces.jsonl`** in the run folder. Without a database each event is written as it happens, so a crash keeps them. With one, they are exported at the end.
- **Traces have their own access.** The app's login adds traces and cannot read them. The export and the dashboard use a second login. (Changed for the dashboard: it reads the run folder, see [VOI-18](VOI-18-dashboard.md).)
- **Plain SQL through `psycopg` 3,** with numbered schema files that `init-db` applies. A run refuses a schema that is not the one it knows.
- **Database tests have their own command,** `make check-db`, and their own CI job. `make check` stays offline.

**Settled while building**

- **The database's own retries and breaker changes are logged, not traced.** A trace of the outage would go to the database that is down.
- **The service's list of sites is never saved,** because it leaves out their buildings.

- **An operation is given up at its deadline, not when the driver has cleaned up.** The driver takes up to 10 seconds more when a database freezes, and a caller would wait through it. The clean-up goes on in the background.
- **A run that began without a database is finished without one,** because the export would replace the traces already in its folder. The other way round is allowed.
- **A run is recovered only in the database that holds it.** If its records were deleted, or the database is another one, the recovery is refused and the run folder is left as it was. Otherwise the export would replace its traces, and an empty history would pass for a whole one. It can still be finished without a database.
- **A run folder from before VOI-9 can be recovered.** It has no `history.json`, so it counts as a run without a database whose history is incomplete. One with a damaged `history.json` is refused, because its ID is lost.
- **A recovered call goes on with the step numbers it had,** and leaves a call record unless one was saved just before the crash. Starting at 1 again would lose its steps to the ones already in the database.

**Follow-ups**

- **VOI-11:** write what the database missed to a JSONL file, and replay it when it is back. Until then it is counted and lost. (Done: [VOI-11](VOI-11-degraded-paths.md).)
- **The `history` command** of the build plan, `deskagent.cli history --service --symptom --image`, is its own deliverable. It is listed in `PLAN.md`. The query behind it, `similar_cases`, is built. It finds nothing yet, because the orchestrator does not put the service, symptom or laptop image in a call record.
- **VOI-17** adds the notifier's outbox (changed: it is a file in the run folder, see [VOI-17](VOI-17-notifier.md)), **VOI-25** records incident signals, and **VOI-28** needs a way to list the whole graph.

**Rejected:** a database required for every real run (the holdout may not allow Docker); a graph shared by runs at the same address (our mock service serves different data at one address); searching for every name at the start (close to the bulk export the brief rules out); one run at a time (starting a run would delete the last one's traces); an ORM (the queries are few, and the recursive one is clearer in SQL); keeping what was said in traces, screened (the secret filter does not know every wording).

**Consequences**

- A database outage hands off calls that would have been resolved. That is the price of never acting on private records without keeping a history of it.
- A run refused at the start may leave an empty run in the database.
- Without a database, call records and incident signals last only as long as the process.
- Two logins must be set up, not one.
