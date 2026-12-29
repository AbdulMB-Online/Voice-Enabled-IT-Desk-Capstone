# Faults compared across calls

Suggests to the desk lead that several calls look like one fault. It only advises: it writes nothing in the service and changes no decision. Decisions: [VOI-25](../adr/VOI-25-cross-call-reports.md).

## What happens after a call

1. The call is closed and its result kept. Nothing below can change either.
2. For each need about a fault with a confirmed service and a confirmed location, the `triage` model sorts the symptom into a code. Lost access and security needs are left out, as is a symptom that fits no code or one listed under `codes_not_compared` in `triage.json`.
3. An incident signal is recorded: service, site, code, how many are affected and the reference, with no words of the caller's. A call counts once for a fault: with the most people any of its needs counted, and a reference if any has one.
4. The signals with the same service, site and code are grouped. A group is a run of calls each within the window of the one before it.
5. Groups big enough are listed, unless all their calls were linked to the same incident.

A live call compares nothing and asks no model, because its run holds that call only.

A step that fails is logged by its kind and skipped. If the list cannot be written when a run starts, the run goes on without comparing. A call finished by recovery records nothing, because what its caller said was not kept.

## Where to read it

`possible_incidents.json` in the run folder: one entry for each group, with its service, site, symptom code and calls (call ID, start, affected count, reference). The counts are not added up, because two callers may be counting the same people. It is `[]` when there is nothing to suggest.

## Settings

| Under `signals` | Default | What it sets |
|---|---|---|
| `mode` | off | `advisory` records and lists. `off` does neither, and asks no model |
| `window_hours` | 4 | How far apart two calls about one fault may start |
| `minimum_calls` | 2 | Calls before they are suggested as one fault |

## With a database

A signal the database missed waits in `missed_history.jsonl`. It is added after the last call, and the faults this run saw are compared again. After `--recover`, a signal added from before the crash is compared when another call reports the same fault.

## Limits

- Calls are counted, not callers, so one person calling twice can be listed as a possible incident.
- It is off until a live run has been made: its model request shares a rate limit and a breaker with calls still in progress. Set `DESK_SIGNALS__MODE=advisory` to turn it on.
- Without a database, a restart keeps the groups already listed. A call that was not yet in a group is forgotten.
- On or off is tested to give the same entries over the 230 build-set calls the scripted agents decide, one call at a time.
- A call asks one extra model request for each need about a fault.
- The extra model request counts towards that model's rate limit and breaker, like any other.
- Sorting quality with a real model has not been measured.
