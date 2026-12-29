# Conversation: speaking self-help steps

**Date:** 2026-12-29 · **Status:** Accepted by Abdul in the grilling session. Review by Dheepthi (Conversation) and Sanket (VOI-23) is still to come. Points 6 and 7 change shared contracts and wait for all three to agree. It builds on [VOI-23](VOI-23-security-lost-access-self-help.md), [VOI-14](VOI-14-read-backs.md) and [VOI-16](VOI-16-silence-interruptions-injection.md).

**Context:** Triage asks for one article step at a time (`TryStep`), but Conversation gave up on every one, so each call about a problem only the caller has was handed off. `DESK-TRIAGE-2026` section 5 asks for one step at a time, a test after each, and a record only once the caller confirms that the original task works.

**Decision**

1. **Rules read the answer first, and a model reads only what they cannot.** This departs from VOI-14, where no model decides a yes. "Fixed" writes nothing: the caller must still say a clear yes to "I can record that the problem is solved", and rules alone read that. The model cannot overrule a denial or a doubt in any guess.
2. **The step's question names the original problem, and a plain yes to it counts as fixed.** Not when it was said over the step. "Done", "okay" and "I did that" are about the step, so the caller is asked again.
3. **Steps are said word for word, and all of them are checked before the first.** An article is data. A step that names a password, a code or a recovery secret, or tries to give the desk orders, means that no step is given and a person takes over. The check is on every step up front, so nobody starts on an article that was tampered with.
4. **An answer that settles nothing is asked about once more,** and then has no answer, which hands the call off. A first "okay" or "one moment" is free.
5. **A new head count, place or service stops the steps,** and Triage decides again. "Others have it too" with no number clears the count. A symptom told again in other words changes nothing, or Triage would choose the article anew in the middle of it.
6. **To come: a step the caller could not or would not do is its own result.** Triage then gives no more steps, because steps build on each other, and proposes the specialist ticket with what was and was not tried. It is never recorded as a step that failed. Until then it has no answer, and the call is handed off.
7. **To come: "no, still broken" to recording the fix goes back to the steps.** The corrected result is added to the step log, and the last result for a step counts. Until then the call is handed off.

**Delivery:** two pull requests. The first is points 1 to 5 and changes no contract. The second is points 6 and 7.

**Rejected:** rules alone (unusual wording is handed off); the model first (a call and a wait for every step); asking twice before a plain yes counts (one more turn on many calls, just before a third question like it); counting a step nobody tried as failed (the record would be untrue); going on to the next step after one was not done (it often makes no sense without it); checking each step only as it comes; a model putting the step in its own words.

**Consequences**

- Many first steps only open a page, so "yes" may mean "I did it". The question about the record is then the check.
- A step about a password or a code in an honest article is held back too, unless it is an error or fault code. No list of the kinds of code is complete, so any other code counts. No current build-set article has one.
- The model has not been run on real answers yet. Offline there are no recordings for the `step_result` prompt, so an unusual answer is asked about once more and may be handed off.
- The rules cannot read every wording, and the lists are not meant to grow until they do. The model is there for the rest.
