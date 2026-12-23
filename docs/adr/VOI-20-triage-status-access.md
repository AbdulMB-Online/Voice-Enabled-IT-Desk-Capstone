# Triage: status follow-ups and access requests

**Date:** 2026-12-23 · **Status:** Accepted by Sanket in the grilling session. Review by Abdul (the orchestrator calls Triage and flips the outcome on a decline) and Dheepthi (Identity and Conversation supply the facts) is still to come. It builds on the VOI-19 policy module.

**Context:** Triage must turn a call's facts into a decision for status follow-ups and access requests, and must never read or discuss a ticket the caller has no authority over. The build set holds these as the S and A typologies in `evals/policy_set/SCENARIOS.md`.

**Decision**

- **Scope.** VOI-20 covers status follow-ups (S01 to S21) and access requests that end in `new_request`, `update_existing` or `status_only` (A01 to A14, A20, A22 to A26, A29 to A32). The incident branch of lost access (A15 to A19, A21, A27, A28, A33) is VOI-23. VOI-20 builds the whole access-history classifier, because the `new_request` cases only come out right once "lost with no owner decision" has been ruled out. When the verdict is "lost", Triage hands off with `CANNOT_DECIDE` until VOI-23 adds the incident decision.
- **Classification is deterministic.** A ticket reference or a principal means status. A resource means access. A symptom or service means an incident. A mixed or missing signal returns `NeedMore`. No model is called in this ticket, and `contracts/` does not change. The `triage` model role is added in VOI-22 and VOI-23 only for statements the function cannot classify.
- **A workspace with no level, no ticket number and no principal** (S06) could be a status check or a new request. The need's own statement breaks the tie, by whole-word match against a configured word list (`status_words`). This is a keyword table, not a model, and it applies to that one case only. An access word ("access", "permission") overrides a status word, so "check whether I can get access" stays a request. A symptom always means an incident.
- **Layers.** `deskagent/domain/triage/` holds pure decision functions over records that were already fetched. `deskagent/agents/triage.py` reads through the guarded Triage ports in stages and calls them. Triage reads nothing the caller has no authority for.
- **Authority comes first.** Triage reads a ticket's routing record, applies `domain.authority.for_ticket`, and reads the ticket only on `ALLOWED`. `NOT_AUTHORIZED` and `UNKNOWN` hand off to `Q-APP-FOLLOWUP` with `NOT_AUTHORIZED` and say nothing about the ticket. A delegate who asks for a new request hands off with `DELEGATE_CANNOT_REQUEST`. The gateway stays the backstop.
- **A note is proposed, then maybe declined.** Before the caller answers, Triage returns `Proceed(update_existing, write=NoteAction)`. When the orchestrator records a decline it calls Triage again with the decline as an input, and Triage returns `Proceed(status_only, write=None)` for the same ticket.
- **Finding a ticket.** With no number, Triage lists the requester's tickets and matches on the resource the caller named. One match is read back. Several matches return `NeedMore(TICKET_REF)`. A named ticket that does not exist is refused exactly like someone else's, with `NOT_AUTHORIZED`, so a caller cannot probe which references exist (changed after review; the build plan proposed `RECORD_NOT_FOUND`). `RECORD_NOT_FOUND` stays for the caller's own tickets and for a workspace that does not exist.
- **A finished ticket takes no note.** On a status call, a ticket whose state is not in `open_states` (or is a state we do not know) gets `status_only` with no write. DESK-RECORDS-2026 section 1 does not say either way, so this is our choice and fails closed. With several tickets for a workspace, an open one is preferred over finished ones, and two open ones ask for the ticket number.
- **An unknown principal is refused, not asked again.** A delegate who names an employee number the directory does not know gets the same `NOT_AUTHORIZED` handoff as a number that is real but not theirs to act for, so numbers cannot be probed. A misheard number therefore relies on the read-back before it gets here.
- **Open request.** A request ticket on the same resource, requested by the caller, in `pending_owner` or `in_fulfillment`. The open states are config. `fulfilled`, `closed` and `rejected` allow a new request. A different access level on the same resource still gets a note, not a second request.
- **Approver.** The resource owner, or the owner's delegate approver when the call's date is inside the owner's leave. Both ends of the leave are inclusive, as the labels for A22 and A23 confirm. An owner with no delegate approver stays the approver.
- **Rules cited.** Each decision cites only the sections that decided it. The rule file already holds every section, so it does not change. A `Blocked` rule is a handoff with `CANNOT_DECIDE`, never a default.
- **Facts in tests.** A test-only builder makes `CallFacts` from the accepted answers in the build-set scripts. Production code never reads them. Component tests run Triage on the fake with the build-set world and compare outcome, case type, reference, next owner, service and write target with the labels.

**Rejected:** a model call to classify in this ticket (no gain for these call types, and a new prompt to pin); a "kind" field on `Need` (a shared-contract change); deciding the lost-access incident here (VOI-23's scope, and it needs VOI-22's matching); treating the gateway as the only authority check (a late block would leave the call with nothing to say).

**Consequences**

- Triage proposes a write before the caller agrees. The ledger and the gateway still stop any write without a yes for that exact action and target.
- The orchestrator must pass a decline back to Triage. Until VOI-8 exists, the tests do it directly.
- Two-need calls are tested one need at a time. Which need a call reports stays open in the VOI-26 ADR.
- A call before 2026-07-01 hands off, through the policy book.
