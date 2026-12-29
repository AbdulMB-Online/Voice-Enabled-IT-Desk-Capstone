# Ticket writes, with lookup before retry

**Date:** 2026-12-23 · **Status:** Accepted by Sanket in the grilling session. Review by Abdul (the orchestrator calls Ticket and collects both approvals) is still to come. It builds on the [VOI-5 guard gateway](VOI-5-guard-gateway.md).

**Context:** A write can return 504 with an unknown outcome. DESK-TRIAGE-2026 section 6 and DESK-RECORDS-2026 section 3 require a lookup before any retry and no second record for the same report.

**Decision**

- **Scope.** Ticket sends all four record writes (note, ticket, incident, report) and the handoffs Triage decides on. The orchestrator keeps its own handoffs, such as a silent caller.
- **Two steps.** `propose` turns a decision and the facts into a `WriteProposal`. `send` takes an approved proposal. The orchestrator collects the caller's yes and the Critic's approval in between, so Ticket never approves its own write.
- **Text.** A fixed template built from confirmed details and record IDs, with none of the caller's own words and no model. It sits behind a small text builder that VOI-24 replaces.
- **Records are noted before the first send,** so only new ones can be ours. An identical note, report or ticket from an earlier call is not taken for this one. If they cannot be read, a lost answer stays unknown.
- **Lookup has three answers.** *Found:* exactly one new record matches the fields and the text, ignoring spacing. *Not found:* the read succeeded and no new record could be ours: for a note or a report, none at all on that ticket or incident; for a ticket or an incident, none for the same subject or site. *Still unknown:* anything else, including a failed read. Only *not found* allows a resend.
- **Resend only when the service itself gave up** (504) and the record is not found. After a dropped connection or a client timeout the service may still be recording it, so the record is looked up once and, if not found, handed off.
- **Two sends at most** of one proposal. If the second answer is also lost, Ticket looks up again and never sends a third time.
- **Still unknown** hands off to `Q-APP-FOLLOWUP` with `DEPENDENCY_DOWN`, as `secure_handoff` with no reference.
- **A request that never left** (service unreachable) is tried once more, within the two sends. If that fails too, hand off with `DEPENDENCY_DOWN`.
- **A definite refusal** (not authorized, invalid request and the like) is never resent. Hand off with `CANNOT_DECIDE`.
- **No read retries in Ticket.** VOI-6 adds them under the gateway, so they never stack.
- **No crash resume here.** The gateway holds write state in memory. A leftover `pending` journal entry already stops a resend. Resume is a follow-up for VOI-8 and VOI-9.

**Settled while building**

- **A new ticket's state is not compared,** because the service moves it on.
- **An incident that names no service** could be ours, so a new one at the site leaves the answer unknown.
- **Handoffs use the fixed text for their reason.** VOI-24 adds summaries. A handoff that never left is tried once more, and a second one to the same queue is answered with the first receipt.
- **A write the journal already holds** is treated as unknown and handed off.
- **A rebuild is offered only when the words can be the cause,** not for a count or deadline the caller never confirmed.
- **Sending a written action again** returns the first result and sends nothing. The same target with different fields is still handed off, because the change was not recorded.
- **Three changes to the VOI-5 gateway:** a record the lookup found stays committed when the journal is down; a write stopped at the last check gets its approvals back; and a no from the caller or the Critic cancels a reserved write, so it is neither sent nor given its approvals back. The second of these does not only withhold a send: it gives the caller's yes and the Critic's approval back, for a write proved not to have left.
- **The send limit stays in code,** because "never a third" is a safety rule and not a setting. There is no backoff between the two sends until VOI-6, an exception to the resilience standard. *([VOI-6](VOI-6-resilience.md) puts that wait in the guard gateway, and has Ticket hand off after `CircuitOpen`.)*
- **The result types are still local to the agent.** They move to `contracts/` in their own pull request, agreed with Abdul. *(Moved in [VOI-8](VOI-8-orchestrator.md).)*

**Also settled**

- Ticket does not search for existing records before the first write. That is Triage's job (open requests now, incidents in VOI-22).
- If the gateway blocks the text, Ticket returns one plainer proposal for a fresh review, then hands off.
- The reference returned is the ticket for a note, the incident for a report, and the new record otherwise.
- Matching rules are pure functions in `domain/ticket/`; reads and sends are in `agents/ticket.py`. `contracts/` does not change.
- Ticket returns what happened, and the orchestrator records the steps.
- The build plan's payload-hash idempotency key is not used: VOI-5 keys a write on kind and target.

**Changed after review:** records are compared with those there before the send, replacing a 24-hour window on their timestamps. A transport loss no longer leads to a resend.

**Changed after Abdul's review:** any new note or report that is not an exact match leaves the answer unknown, because a service that reworded ours would otherwise get it twice.

**Changed by [VOI-12](VOI-12-live-voice.md):** on a live call, late speech can stop a second send, and the caller then agrees again. The two sends are now counted for the record over the whole call, so a new yes, or a corrected detail, does not allow a third. After a timeout, Ticket also looks again before the later send, comparing with the records there before the first one. If anything may be ours, it hands off.

**Rejected:** resending whenever no exact match is found (a changed or reshaped record would be duplicated); matching on timestamps (an earlier call's identical record passes).

**Consequences**

- A write that landed but cannot be proved is handed off, and is scored as the wrong outcome.
- Every record write costs one extra read beforehand.
- Another call making an identical record between that read and a lost answer could still be taken for ours.
- The mock service always records before a 504, so the not-recorded path is tested with a fake that drops the write.
