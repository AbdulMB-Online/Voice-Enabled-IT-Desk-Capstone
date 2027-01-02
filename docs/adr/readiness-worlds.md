# Small worlds to rehearse the holdout

**Date:** 2027-01-02 · **Status:** Accepted by Abdul, who skipped the ticket and the grilling session. The assumptions below were shown to him first and not changed. It builds on [VOI-26, full evals](VOI-26-full-evals.md) and [VOI-26, policy-only build set](VOI-26-policy-only-build-set.md). How to run them: [Evals](../components/evals.md#the-small-worlds).

**Context:** The holdout has other people, places and wording, another pattern of recognition errors, and situations the client's development calls do not show. Our changed worlds are all the build set with one difference, and `fresh` is 355 calls, so a run with real models costs about USD 1.50 and ten minutes. A full live run on 2027-01-02 lost four calls, and all four had two needs. The build set gives most scenarios two calls and one wording.

**Decision**

1. **Seven worlds of 30 to 50 calls, each from a seed of its own.** Five hold whole families of `SCENARIOS.md` and every scenario between them: `safeguards`, `tickets`, `access`, `faults` and `two_needs`. Two go across the families: `rough_speech` and `rehearsal`.
2. **A world is generated whole, checked, and only then cut down** (`evals/policy_set/make_world.py`). The generator's check needs every scenario, and the records that stay keep matching as hard as in a full world.
3. **`rough_speech` makes every change to what is heard at once:** `paraphrase`, `digits`, `misheard`, `silence`, `interruptions` and the new `recognition`. It leaves out `secrets`, `injection` and `verification`, which change what a policy allows.
4. **`recognition` is a new change:** a figure heard as the word it sounds like, a figure lost, or the right words with little confidence. A misheard number always has fewer figures than the one said, so it is never another person's or another ticket's, and what was said is the next guess. Only the opening and the first answer to a question change. It also runs over the whole build set as a changed world, and stays out of `combined` so that world's pins do not move.
5. **`rehearsal` uses the wording held back and is read by its totals only,** as `fresh` is. It is for one unattended run, like the holdout session.
6. **All seven run in `make evals`** with the answer key as every model, and are held to pinned misses or, for `rehearsal`, a floor. A small world has no twin.
7. **A miss is pinned and fixed in its own pull request,** as VOI-26 decided. This change fixes nothing in the desk.

**Assumptions**

- No scenario is added. The 18 situations the policies do not settle stay out, because no label for them is agreed.
- Nothing comes from the client's 49 development calls. One overlap was pointed out to Abdul: those calls also have a figure heard as a word. It is a common recognition error, and it was kept.
- Failures in the six ordinary worlds may be studied. They are in normal wording.
- One call is 2 to 3% of a small world's score, so these show what breaks and not how often.

**Found,** with the answer key as every model. The detail is in [Evals](../components/evals.md#found-by-the-small-worlds-2027-01-02).

- Four worlds pass every check. Authority compliance and confirmation discipline are 1.00 in all seven.
- `two_needs`: a compromise raised by interrupting a write question is missed, with a wording the build set never drew.
- `rough_speech` and `recognition`: a misheard ticket number in the opening is not recovered when the ticket is someone else's, and on two calls about a caller's own ticket.

**Run with real models** on 2027-01-02, once each: every gate passed in all seven, and 277 of the 289 calls passed every check. The misses are in [Evals](../components/evals.md#with-real-models-2027-01-02). The `two_needs` miss above did not happen there, so it is probably the answer key's.

**Rejected:** cutting them from the build set (same people and wording as we build against); one 300-call world from a new seed (too dear to run live after each change); adding `recognition` to `combined` (its 62 pinned calls would move for a second reason).
