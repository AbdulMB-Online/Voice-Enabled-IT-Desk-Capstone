# Two answers to the write question that were misread

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fix. It builds on [VOI-14](VOI-14-read-backs.md) and [what the client's callers say](VOI-29-what-the-clients-callers-say.md).

**Context:** On one of the client's development calls the caller spoke over the question "Shall I do that?" to say that it was not just them: two colleagues had the same fault. The count was already three. Two rules then cost the call, one after the other.

- The reader of a yes or no takes "not" and the two words after it as a refusal. Nothing had changed, so the write was held as declined, Triage proposed it again and the desk handed off.
- With that put right the question is asked again, and the caller answers "yes please add that". A yes to a write may have only filler words beside it. "Add" is not one, so the answer was unclear twice and the desk handed off.

The label expects the new incident.

**Decision**

1. **"Not just me" counts people.** In an answer to a write question, "not just me", "not only me" and the same with "us" or "myself" are not a refusal. The reply is then unclear: a count in it is read as before, and if nothing changes the question is asked once more, in plainer words.
2. **A yes may tell us to carry the write out.** Beside a yes to a write question, "add that", "log it", "report that" and the like (ten verbs, each with "it" or "that") count as filler. They name what was just read out.

**What does not change**

- A write still needs a listed yes that was not said over the question. "Add that" with no yes is not one.
- Any other word beside the yes still makes it unclear: "yes add contributor", "yes but add that later" and "yes and add my colleague too" are asked again.
- "No, it's not just me" is still a no.
- In answer to a read-back ("That is only you. Is that right?") "it's not just me" still denies it.

**Rejected:** treating any no that restates a detail already in the record as unclear ("No, not Team Chat" names the service in the record and is a refusal). Also rejected: counting the verbs as a yes on their own.

**Consequences**

- A caller who means no with "not just me" is asked once more, and then handed to a person. Nothing is written either way.
- The yes rule of VOI-14 is wider by those ten verbs. The question read the whole write out, so the yes is still to that exact action and target.
- Run live with the labels, that call now opens the incident, and the client's 49 development calls pass every gate at 1.00, 48 of them on every check.
- The build set replays as before, 351 of 355, with confirmation discipline at 1.00.
