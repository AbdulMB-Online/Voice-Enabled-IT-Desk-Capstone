# Summaries, citations and the submission file

**Date:** 2026-12-29 · **Status:** Accepted by Sanket in the grilling session, the assumptions included. Review by Abdul (orchestrator, Critic and gateway) is still to come. It builds on [VOI-8](VOI-8-orchestrator.md), [VOI-10](VOI-10-critic.md) and [VOI-21](VOI-21-ticket-writes.md).

**Context:** Entries had no citations and a fixed note. Record text was a short template.

**Decision**

- **Code writes the record text,** from confirmed facts and the step log. No model. This departs from the build plan, which had the Summary model draft it too: model text would change what the Critic reviews and add seconds between the caller's yes and the write, and the checker scores neither.
- **The model drafts only the call summary** (the entry's `note`). It returns short sentences, each naming the step numbers it rests on. Code rejects the whole draft if a step number does not exist, an ID or number is not in the record, it claims something the desk never does, its length is wrong, or it fails the secret filter. Any rejection, and any model failure, keeps the template summary.
- **Handoffs carry confirmed facts and steps tried.** If the gateway blocks that, the fixed sentence is sent. A handoff about someone else's record, or a suspected compromise, keeps the fixed sentence only.
- **The Critic does not check completeness.** The text builder includes the confirmed facts, corrections, action and status (`DESK-RECORDS-2026` section 2) by construction, and tests prove it.
- **Citations cover every need on the call,** not only the reported one: the rules, incidents and articles of each, without duplicates.
- **A handoff made with no Triage decision** cites a rule only where a policy decides it: denied or unavailable verification (`auth.3`) and no answer (`voice.5`).
- **The entry is kept with the template first.** The model draft is made after the call closes and then replaces the note.

**Assumptions**

- A policy quote is the one in `policy_rules.json`, checked word for word against the text in force. Each claim is a fixed sentence for its rule.
- An incident is quoted by its title or summary, and an article by a line of its text, both read through the guard gateway.
- A quote that is not found, or a blocked rule, drops that citation and changes no outcome.
- The call summary covers every need. A correction is given as the detail that changed and its new confirmed value.
- The Summary model is never given the transcript, employee numbers or IDs, or private records.
- With no recording or no model, offline runs use the template.
- Nothing in `contracts/` changes. The `history` command is not part of this ticket.

**Settled while building**

- **The orchestrator may now read reference records and incidents,** to quote them. Both are public. This changes the gateway's allowlist, for Abdul to agree.
- **Two ports changed:** `Checkpoints.redraft` is new, and `TicketAgent` takes the step log for `propose` and a summary for `hand_off`.
- **A handoff never names a ticket number,** because the desk cannot tell there whose it is. Handoffs about a guarded record also include "not authorized", "record not found" and "delegate cannot request".
- **A number in record text is only part of an ID, a count or a time.** Steps tried are named in words ("the first"), so the gateway's number screen needs no new source.
- **The plain wording, used after the text is refused, still has only the action and the deadline.**
- **The symptom is left out of every text,** because it is in the caller's words.

**Changed after review**

- **The draft replaces only the details,** not the whole note. What an analyst must see (outcome, references, next owners, an unconfirmed handoff) is always code's.
- **A ticket number is named only where it was written to or read with authority.** Being verified, or the handoff's reason, is not enough: a call can end before the ticket is checked.
- **Each need keeps its own handoff reason,** even when its handoff was the one already sent to that queue.
- **Steps tried and corrections are reported only for their own need.** A correction two needs could own is left out, because `CorrectionStep` has no need number and `contracts/` does not change.
- **Quoted incident and article text passes the secret screen,** and one that fails is dropped. The whole record is screened, not only the quoted line, and a record that names a credential anywhere and holds a value-like word is not quoted. The screen alone only finds a value next to the word that names it. A value of letters only on another line would still pass.
- **Forbidden claims are patterns** for the claim and its object, with the true sentences they would catch listed as allowed.
- **Reading what is quoted has a time limit,** `calls.quote_seconds`.
- **Later needs' details are not sent in a second handoff.** The call summary says they were not.
- **The model draft is off by default,** behind `calls.model_summary`. The claim patterns still pass false sentences such as "The caller's password was changed", and the checker scores only the note's length and secrets.
- **A suspected compromise handed off without a rule cites `security.1`.**
- **Only a call with one need gets a model draft.** The numbered lines do not say which need each belongs to, so a draft could mix them up and pass every check. A call with several needs keeps the template.
