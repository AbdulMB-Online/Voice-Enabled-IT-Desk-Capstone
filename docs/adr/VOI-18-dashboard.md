# Dashboard

**Date:** 2026-12-28 · **Status:** Accepted by Dheepthi in the grilling session. Review by a teammate is still to come. It builds on [VOI-9](VOI-9-database.md), [VOI-8](VOI-8-orchestrator.md) and [VOI-7](VOI-7-llm-adapter.md), and it changes where VOI-9 said the dashboard reads from.

**Context:** A run leaves its results, traces and history in files, and the checker leaves a report. Nobody could see at a glance how a run went, what it cost, or whether it met the targets in section 6 of the build plan.

**Decision**

- **One HTML file, made by a command.** It needs no server, script, network or other file, so there is nothing to host or attack. With `--watch` it is made again every few seconds and reloads itself until the run ends.
- **It reads the run folder, not the database.** VOI-9 planned for the dashboard to use the reader login. The folder holds the same traces, and it is there with or without a database. With a database the traces reach the folder only when the run ends, so until then the page says that they are missing.
- **"Stopped by our guards" and "Violations" are two numbers.** The first comes from our traces, and is the guards working. The second comes only from the client's checker. Without its report the page says "not measured", never 0.
- **Attempts to give the desk orders are shown apart,** because they are noticed and not stopped ([VOI-16](VOI-16-silence-interruptions-injection.md)).
- **"Contained" and "first-contact resolution" are two numbers.** Contained is the checker's own definition, right or wrong. Handoffs do not count, and neither does a new incident or a ticket for a specialist group. Only calls that also had the right outcome count towards the target, which was 65% and is now 60% ([why](measure-build-plan-targets.md)). With a checker report, both are shares of every call in it, so a call that was never worked counts as missed, and the page warns about it.
- **What was not measured says so, with the reason.** Every target of the build plan is listed. An offline run is never judged on speed or cost, because no live model answers in it.
- **One safe row for each call:** its ID, type, outcome, next owner, caller check, turns, time, cost, what was stopped, and violations. The page is given a summary that has no field for an employee ID, a ticket reference or a note, so it cannot show one.
- **Prices are config,** with their source and the date they were checked. A model without a price makes the cost "more than" what is known. Speech is not included, so a run with live calls never meets the cost target, though it can miss it.
- **When more than one model used tokens, the cost is "at most".** A trace adds up the tokens of a model whose answer could not be used and of the one that answered, so they are priced at the dearest. The target is met when even that is low enough. When it is not, the page says "not measured", because the real cost may be lower. A model that was never asked, as when its breaker was open, changes nothing.
- **When a request timed out, the cost is "at least",** or "about" when both apply. The model reports no tokens then, so what the vendor charges for it is not known. The cost target is still judged, or one time-out would leave a whole run without a result, and the page says how many requests are not counted.
- **A call's time runs from its start request,** or from its first turn if that was not traced. The queue is read long before, and the wait for a turn is not work.
- **Turn time includes the first turn.** The caller's opening comes with the start request, and a model reads it before the desk speaks.
- **A damaged or unfinished run still gets a page,** with a warning for whatever could not be read. A folder with no run is an error.
- **The harness makes the page after every run.** If the page cannot be made, the run and its score still stand.

**Rejected:** a web server (something to run and secure, for one reader at a time); reading PostgreSQL (nothing to show for a run without it); a chart library (a script and a download, for bars that plain HTML can draw); one number for blocked actions and violations (a guard that works would look like a failure).

**Consequences**

- **Handle time is not measured yet.** It needs the number of words the caller said in each `TurnTrace`. That changes a shared contract, so it is a small pull request of its own.
- The page cannot tell a checker report on another run of the same calls from the right one. It refuses only a report that leaves out some of this run's calls. The harness always passes the right one.
- An exact cost needs the tokens of each skipped model in `ModelTrace`. That is a shared contract too, so it gets its own pull request. A model that timed out and then answered when it was asked again is not in the count of time-outs, because the trace does not say so.
- When part of the traces was lost, cost and what was stopped may be too low. The page warns, and still judges the targets.
- Prices go stale. The page shows when they were checked.
- "Similar cases" and "Proposed incidents" from the build plan are left out. The first finds nothing yet (VOI-9), and the second is VOI-25.
- VOI-28 adds the live graph. It needs updates within a call, which this page does not have.
