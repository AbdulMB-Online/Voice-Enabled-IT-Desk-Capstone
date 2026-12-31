# The Critic compares the kind of fault

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fix. It builds on [VOI-10](VOI-10-critic.md) and [failed steps and the Critic](VOI-10-failed-steps-and-the-critic.md).

**Context:** `review` v4 says the symptom is "what goes wrong for the user" and that a name does not make two symptoms the same or different. On the client's development calls the Critic stopped two right writes, six times in six each:

- A report added to the right open incident. The incident is written about the part that failed and the caller spoke of the service they use, in the same words for what goes wrong. The model read the two as different symptoms.
- A new incident, where the open incident for that service describes another kind of fault (slow, where the caller's does not load). The model was unsure whether the open one covered it.

Our build set's incidents and callers are worded more alike, so it never showed either.

**Decision:** `review` v5 replaces that sentence. The symptom is the kind of thing that goes wrong for the user, with the kinds listed in plain words. Two descriptions of the same kind are the same symptom, whatever product, part or place each one names. Two of different kinds are different, also on the same product, also when they sound alike, and also when one could cause the other. Nothing else changes.

**How it was judged** (2026-12-31, on the Azure model, about USD 5 by the price of earlier reviews; the build-set questions came from a replay)

| | v4 | First wording | v5 |
|---|---|---|---|
| 55 right reports | 55 approved | 55 approved | 55 approved |
| 30 right new incidents | 28 approved | 29 approved | 29 approved |
| 200 reports pointed at an incident of another kind | 199 stopped, one got no answer | 197 stopped | all stopped |
| 50 new incidents when an open one describes the fault | all stopped | all stopped | all stopped |
| The two client questions, six times each | 0 and 2 approved | 6 and 6 approved | 6 and 6 approved |

The first wording gave "nothing new arrives" as one kind. It approved three wrong reports, each a print job that never comes out beside content that is not updating, or the reverse. Triage keeps those apart, so v5 lists the kinds as finely as Triage's codes do.

**Rejected:** telling the Critic which service an incident belongs to. Code already takes incidents only from the caller's service, and the Critic would stop being a second opinion on the symptom.

**Consequences**

- Every recorded answer to `review` v4 is out of date. The Critic was asked each review question the build set leads to again, with v5: 268 approvals, 2 `unsure` and 1 refusal, where v4 gave 265 of 268.
- The two `unsure` answers were to plain access requests. Asked eight more times each, both versions approved them every time, so each was asked once more and that answer is the one recorded. A replay then passes every gate and 351 of 355 calls, as before.
- `CALL-B101` now passes: v5 approves the ticket that v4 doubted five times in five.
- `CALL-B054` now fails, and fairly. The need the Critic is shown says only "set the approver to me", and both versions refuse an access request for it seven or eight times in eight. It passed before because the one answer recorded for v4 was an approval. Open.
- On the client's 49 development calls, run live with the labels, 45 pass every check and all eight gates pass, with outcome accuracy and write correctness at 0.980 (0.918 before).
- The list of kinds repeats Triage's symptom codes (`config/triage.json`) in plain words. They are examples to the model, not a list code checks. A new code there needs a look at this prompt.
- The wrong reports in this measure pair a caller with an incident from any service. Code never proposes that, so the measure is harder on the model than a call is.
- The script that asked these questions is not in the repository.
