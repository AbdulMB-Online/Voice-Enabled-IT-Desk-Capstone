# Reports compared across calls

**Date:** 2026-12-29 · **Status:** The decisions and assumptions are accepted by Sanket in the grilling session. Abdul agreed the changes in the orchestrator and the database in the review of the pull request. It builds on [VOI-9](VOI-9-database.md), [VOI-11](VOI-11-degraded-paths.md) and [VOI-22](VOI-22-incident-matching.md).

**Context:** Outage reports that aren't linked to the open incident, and duplicate tickets, are two things the brief wants reduced. The build plan records an incident signal after each problem call and proposes a possible incident to the desk lead when several agree. A symptom is only sorted into a code when there is an open incident to compare it with, so the calls most worth flagging have no code.

**Decision**

- **Which calls.** Every call about a fault, including one only the caller has (a count of 1) and a caller who couldn't be verified, when the caller confirmed both a service and a location. No extra question is asked, and the directory office is never used instead.
- **Symptom code.** Sorted after the call is closed, with the `symptom` prompt, outside the call's time and step limits: at most one extra `triage` model call for each fault need. A failure, or `other`, records no signal.
- **When they are compared.** By the orchestrator, straight after it records a signal, both before and after that call's start. Triage does not read signals. This departs from the build plan.
- **Threshold.** 2 different calls within 4 hours. Both are config. No document gives a window.
- **What is suggested.** Every such group on the same service, site and symptom code, except one where all the calls were linked to the same incident. That covers reports with no incident, separate incidents the desk opened, and a mix of linked and unlinked calls.
- **Where it shows.** `possible_incidents.json` in the run folder: service, site, symptom code, call IDs, each call's count and references. VOI-18 shows it later.
- **Missed signals** are saved to `missed_history.jsonl` and replayed, like steps and call records.
- **Advisory.** A possible incident never changes a decision, outcome, count or submission entry, and the desk writes nothing because of one.

**Assumptions, confirmed**

1. The build plan's "checked again before it is created" is the desk lead's step. The desk runs no second match and no Critic review for a suggestion.
2. Lost access and security needs record no signal.
3. An interrupted call, finished by recovery, records none: what the caller said was not kept.
4. The file is updated as calls close, keeps what it already holds after a recovery, and is written empty when there is nothing to suggest.
5. Counts are listed per call and never added up, because two callers may be counting the same people.
6. A group is a run of calls each within 4 hours of the one before it.
7. The setting is `signals.mode`, `advisory` (the default when this was agreed) or `off`, the same in every run mode, live calls included.
8. Recording or comparing that fails is logged and changes nothing else.

**Changed after review:** a live call compares nothing, whatever the setting, because its run holds one call and a group needs two. This narrows assumption 7. A call counts once for a fault, and the calls already listed are kept when a restart without a database has emptied the store.

**Changed after Abdul's review:** `signals.mode` is `off` by default until a live run has been made, because the extra request shares the `triage` model's rate limit and breaker with calls still in progress. This replaces the build plan's "advisory by default" and narrows assumption 7. The dashboard ends a call at its goodbye, so the request is not counted as call time. Abdul agreed the new contracts staying in this change, and the orchestrator and database changes.

Chosen while building: a signal needs a confirmed count only to say more than 1, and a symptom sorted as a code in `codes_not_compared` (`access_missing`) records nothing.

**Rejected:** Triage reading signals during the call (it could not act on them, and it would add a way to change an outcome); sorting the symptom during the call (the extra model call could use up a limit); one comparison at the end of the run (nothing to see until then).

**Consequences**

- Calls are counted, not callers, so one person calling twice can be listed.
- With the setting on, a fault call can cost one more model call for each fault need.
- A fault whose code is `other` is never compared.
- Calls without a confirmed location are missed, which will include many one-person faults.
- "Turning it on or off changes no build-set outcome" is tested over the 230 build-set calls the scripted agents decide. The hook runs after a call is closed, which covers the rest.
- A real database keeps each signal, so `IncidentSignal` needed no change. `PossibleIncident` and `SignalledCall` are new contracts.
