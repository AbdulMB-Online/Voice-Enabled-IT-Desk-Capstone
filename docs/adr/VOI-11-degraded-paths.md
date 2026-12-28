# Fallback behaviour when a dependency is down

**Date:** 2026-12-28 · **Status:** Accepted by Abdul in the grilling session, the assumptions included, three of them amended. Sanket still has to agree the change in Triage and the row that moves to VOI-24, and Dheepthi the spoken text and the row that moves to VOI-17. It builds on [VOI-6](VOI-6-resilience.md), [VOI-7](VOI-7-llm-adapter.md), [VOI-8](VOI-8-orchestrator.md), [VOI-9](VOI-9-database.md) and [VOI-22](VOI-22-incident-matching.md).

**Context:** The build plan's degradation table (Engineering standard 5) has nine rows. Most of the behaviour came with earlier tickets. Still open: what happens to history the database misses, whether a keyword table replaces the Triage models, who tests the parts that are not built yet, and what becomes of a handoff that cannot get through.

**Decision**

| Dependency down | What happens |
|---|---|
| Identity service | A second push at most, then a handoff to `Q-APP-FOLLOWUP`. The caller is told they can carry on in the employee support app |
| Every Conversation model | Code reads the replies (VOI-13, VOI-14) |
| Every Triage model | A need that depends on a model is handed off. There is no keyword table |
| Every Critic model | Nothing is written, and the need is handed off (VOI-10) |
| PostgreSQL | Private reads and writes are refused, as now. What was missed is saved to a file and replayed |
| Ticketing service | The breaker opens and the handoff is still tried (VOI-6). One that is not confirmed is listed for a person |
| Summary models, speech, ClickSend | Built and tested in VOI-24, VOI-12 and VOI-17 |

- **A database outage still stops private work,** also while the file is being written. The ticket and `decision.md` entry 7, row 14, stay as they are. The file only saves the history for later.
- **The file is replayed once,** after the last call and before the traces are exported, or by `--recover`. No replay runs beside live calls. If the database is still down, the file stays in the run folder and the history is reported as incomplete.
- **The build plan's keyword table is dropped.** Every link and new incident also needs the Critic's model, so a table would help only when both Triage models are down and the Critic's are not.
- **VOI-11 covers the six rows that exist.** The fault test of each other row becomes part of "Done when" on the ticket that builds it, so VOI-11 needs no more blockers.
- **One whole-call fault test for each row:** build-set calls through the real app and the mock service, with one dependency broken. Each checks the outcome, the service's own audit and the writes. They run in `make check`, except the PostgreSQL row, which runs in `make check-db`. The chaos run over the whole build set belongs to VOI-26.
- **A handoff says how to reach the desk,** as `DESK-AUTH-2026` section 3 requires for `Q-APP-FOLLOWUP`. Every queue but security uses the same words, because the app is also where identity recovery is finished (`DESK-SECURITY-2026` section 2). Published incident status for an unverified caller is optional there and needs a contract change, so it is a follow-up of its own.
- **Handoffs that were not confirmed are listed in the run folder,** and the run prints how many there are. The desk never promises a callback: no policy covers one, and there is no number or queue for it.

**Confirmed after the session**

1. **The file holds enough to rebuild each step, call record and trace exactly:** every structured field, such as sequence numbers, times and durations, and the key the database stores it under. It never holds caller speech, secrets or raw service responses. Reference records are not saved, because the service is asked again. For the same reason a failed save of one is no longer counted as lost, as it was under VOI-9. Otherwise hardly any run with an outage could end with a complete history. Incident signals wait for VOI-25.
   Each entry is on the disk before it counts as saved, so a crash of the machine cannot leave a finished history with nothing to add.
2. If the file cannot be written either, what was missed is counted as lost, as now.
3. `--recover` replays the file before it touches any call, because a recovered call goes on from the last step number the database holds.
4. A trace gets its ID before it is first sent, so one that did arrive is not kept twice. The export is sorted by time, because replayed traces arrive last.
5. **The file is deleted only after PostgreSQL has confirmed every entry.** One it refuses keeps the file, and is reported. A full replay does not make the history complete by itself: the run must also have finished, with nothing counted as lost and no other known gap. `history.json` keeps what a recovery can still add (`to_finish`) apart from what is lost for good. An entry lost under point 2 stays lost, even when every line in the file replays.
6. With no Triage model, the handoff gives the reason `dependency_down` instead of `cannot_decide`. Two existing tests change with it.
7. **With no Triage model, a compromise is looked for by the word lists alone** ([VOI-23](VOI-23-security-lost-access-self-help.md)). On held-back wording they caught 7 of 28. The Critic checks again before a write, but a call that ends without one can still miss a compromise.
8. **The list of unconfirmed handoffs gives the call, the queue, the reason, the case type and the delivery status.** The reason says why the caller needed a person. The status is `not_received` when the handoff never left or the service refused it, as it does after a hang-up. Otherwise it is `may_have_arrived`. The gateway says which, from its own memory of the last try. The journal is not asked, because one that failed still tells of the try before. After a crash that memory is gone, so recovery says `may_have_arrived` for any unconfirmed handoff sent before it.
   - The orchestrator records it in the run folder when it learns how the handoff ended, from the `HandedOff` it already receives. No shared contract changes.
   - A later confirmed handoff for the same call and queue clears the entry.
   - Otherwise the first reason is kept. After a crash the gateway refuses to resend a handoff that may have arrived, and that refusal must not replace the caller's reason with `dependency_down`. For the same reason, "may have arrived" never goes back to "not received".
   - Recovery also lists an escalation it finds unconfirmed in the journal, and a call that ended with no handoff.
   - The list does not change the exit code.
9. There is no `resilience/degrade.py`. Each path stays where it is used, and `docs/components/resilience.md` lists each row with its code and its test.
10. No shared contract changes.

**Rejected:** private work going on while the file is written (the ticket and entry 7 say to fail closed); a keyword table that may only link (a word list to maintain for a rare case); three more blockers (VOI-11 would wait for live voice); stubs for parts nobody has designed; a replay as soon as the database is back (a background task beside live calls); a replay command (someone has to remember it); a fault option in the harness (overlaps VOI-26); offering a callback.

**Consequences**

- A database outage still hands off every call that needs a private record or a write.
- Until the replay, the dashboard and the comparison of calls (VOI-25) do not see what was missed.
- With both Triage models down, a shared problem that has a possible incident is handed off even when the match looks obvious.
- With no Triage model, a compromise in words the lists do not know can go unnoticed on a call that writes nothing.
- A crash after a handoff was sent and before its result was recorded loses the original reason. Recovery then lists the call with its own.
