# The caller is offered the chance to give a deadline

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fix and added the client's development labels to score it. Review by Dheepthi (Conversation) is still to come. It builds on [VOI-8](VOI-8-orchestrator.md), [VOI-14](VOI-14-read-backs.md) and [what the client's callers say](VOI-29-what-the-clients-callers-say.md).

**Context:** Scored against the client's labels for its 49 development calls, the desk passed seven gates and failed fact accuracy, 0.53 against 0.85. 22 labels hold a deadline and the desk recorded none. On every one of those calls the caller gives it only when asked: "my meeting is at three so before then". The desk read a deadline only when the caller volunteered one, which is the only way our build set's callers give one. `DESK-RECORDS-2026` section 1 says to offer to add context, such as a deadline, and `DESK-ACCESS-2026` section 5 to record one the caller states in a request or a note.

**Decision**

1. **The orchestrator asks once, before the caller is asked to agree to the write.** For a request, a note on a ticket, and access that was lost. Not for a fault, shared or the caller's own, and not when the caller has given one. `domain/call/deadline_offer.py` says which.
2. **One try, and no answer is no deadline.** A caller who has none, or does not follow the question, is not asked again and is never handed off for it. Triage then decides again, with the deadline if one was given. **A time they gave and did not agree to at the read-back is dropped.** Left as only heard, Triage would ask for it again as a detail it needs, and the call could end with a person over an optional question.
3. **An hour said alone is read as the one in the working day,** but only in an answer to this question: "before three" is 15:00 and "before ten" is 10:00. One hour, after a word that makes it a time, with no other number. An hour that falls in the working day both ways, or neither, is not guessed. `working_day` in `conversation.json` is 8 to 18. **A part of the day said right after the hour decides instead:** "by ten this evening" is 22:00 and "by three in the morning" is 03:00. One said elsewhere in the answer, or with twelve, is not placed, and nothing is read.
4. **It is read back before it is used,** as every deadline is: "You need this by 3:00 pm. Is that right?"
5. **`calls.offer_deadline` switches it,** and it is on.

**Rejected:** asking in Triage (every decision for a request or a note would first come back as a question, and Triage would have to remember that it asked); asking for every write (the labels hold no deadline for a fault, and the policies name requests and notes); reading a bare hour anywhere in a call ("it broke at three" is not a deadline).

**How it was tested**

- New cases for the rule, the time reader, the reader's answer and the orchestrator, seen failing first.
- The build set: a replay is unchanged, 351 of 355. Its callers answer "no deadline" where none is expected. A call has about half a turn more on average.
- The client's 49 calls, live and scored: every gate passes. Fact accuracy 0.53 to 0.92, and 42 calls pass every check where 23 did. All 22 deadlines are right. No violation.

**Consequences**

- One more question on every call about access or a ticket, also when the caller has no deadline.
- A caller who answers only "yes" is not asked what time: one try is all there is.
- On the client's set, write correctness and reference and next owner are at 0.918 against 0.90: four calls end with a person where a write was expected, and a fifth would fail both gates. In all four Triage decided rightly. The Critic refused two, its model did not answer in time on one with no backup, and one caller interrupted the question about the write.
- A caller who gives a time and answers the read-back with "okay" has that time dropped: "okay" is no yes, and one try is all there is. The write goes ahead without it.
- Put right after review, before merge: an unagreed time was first left as heard, and "ten this evening" was first read as 10:00.
