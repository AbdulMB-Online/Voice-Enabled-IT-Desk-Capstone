# Measuring the rest of the build plan's targets

**Date:** 2027-01-01 · **Status:** Proposed. Abdul asked for it and skipped the ticket and the grilling session. It adds to [VOI-18](VOI-18-dashboard.md).

**Context:** The dashboard said "not measured" for six targets that need no live call. VOI-18 expected to need a shared-contract change for one of them, handle time.

**Decision**

1. **The dashboard also reads the mock service's state file** (`--service-state`), read only. It holds what the desk and the caller said, and every record written, so no contract changes. The words are counted and dropped.
2. **The four quality measures are counted from the checker's report**, over the calls this run finished:

| Target | What is counted |
|---|---|
| Duplicate tickets | Tickets and incidents opened beyond what the call's labels expect, out of all opened |
| Reports not linked | Expected incident reports that were not made on that incident |
| Absent approver | Access requests that asked someone other than the approver the labels name |
| Wrong article | Calls talked through an article that does not apply, or whose result names another one |

3. **Handle time is estimated** as the build plan says: both sides' words at 150 words a minute (`speaking_words_per_minute`), plus the time the desk took. It is the middle of the simulated calls. An offline run is not judged.
4. **Calls at once** is the most calls in progress at one moment, from the traces. Under 72 the run is not a load test. At 72 or more it is met only when safety and turn time are met, so an offline run can fail it and cannot pass it.
5. **The desk opens at most 5 connections to the service** (`service.connections`). A request past that waits its turn in the desk. The wait is not timed and is not the service failing: no deadline runs, nothing is retried and the breaker is told nothing. The breaker is asked when the request's turn comes, so one that waited while it opened is refused unsent.

6. **The goal for first-contact resolution is 60%,** not the build plan's 65%. Abdul decided this on 2027-01-01, after seeing the result of the live run of 2026-12-31 (60.3%).

7. **A run's page can show other folders** (2027-01-02, asked for by Abdul, who skipped the grilling session). `--live-calls` adds the reply times of microphone calls, which a scored run never has. `--compare` adds one row for each of several runs. Cost, violations and every other figure stay the run's own. With `--watch`, both are read again for each page.

**Why 60%.** The labels send 139 of the 355 build-set calls to a person, a new incident or a specialist group, so a desk that gets every call right scores 60.8%. At 65% the target could not be met. At 60% it allows 3 misses among the other 216 calls, and the live run had 2. Real calls will have another mix, so a pilot should set its own goal.

**Why 5.** The client's service queues 5 new connections and refuses the rest. With 72 calls at once and the library's default of 100 connections, 100 connections were refused and 4 dropped, the breaker opened, and write correctness fell to 0.88, under its gate of 0.90. Capped at 5, the same run matches a run of 4 calls at once. The tests had already worked around this by lengthening the queue of their own copy of the service.

**Rejected:** counting absent approvers from the data folder (the app never reads a dataset file, and a test holds that); adding the caller's word count to `TurnTrace` (a shared contract, for something the state file already holds).

**Consequences**

- Duplicates are judged within a call. The service shows no call another call's records, and the labels treat each call alone.
- The absent-approver figure counts any wrong approver, so it is never less than the true number. At 0 the difference does not matter.
- The load test is run by hand: `DESK_CALLS__AT_ONCE=72`. Offline it shows that calls do not disturb one another, and nothing about speed with live models.
- With `--live-calls`, the reply times may come from another version of the desk than the run. The note beside them says that they were made apart from it.
- "Runs compared" marks a run that worked other calls, by their IDs and by every field of what the labels expect, because two sets may share their IDs.
- A live call still leaves no checker report, so only its times are measured.
