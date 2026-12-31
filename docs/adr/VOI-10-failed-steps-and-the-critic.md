# Steps that failed do not make the article wrong

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fix. It builds on [VOI-10](VOI-10-critic.md) and [the access history](VOI-10-access-history-for-the-critic.md).

**Context:** `review` v3 names, as a `policy_mismatch`, a ticket with an article that is for a different symptom from the caller's, "even if its steps helped". When every step had failed, the model took that as a sign that the article was for another symptom, and answered `unsure`. `DESK-TRIAGE-2026` section 5 says the opposite: when the steps do not fix it, the ticket names the article and the steps attempted. Asked five times about each of two such build-set writes, v3 approved 3 and 1.

**Decision:** `review` v4 adds one clause to that example: steps that did not help are no sign of a different symptom, because the policy asks for a ticket that names the article and the steps tried when they fail. Nothing else changes.

**How it was judged** (2026-12-31, on the Azure model, about USD 1.10; the questions came from a replay of the build set)

| | v3 | v4 |
|---|---|---|
| 47 right self-help tickets, asked once | 44 approved | 46 approved |
| The two hesitant ones, asked five times each | 3 and 1 approved | 5 and 4 approved |
| Three other right ones, asked five times each | 15 approved | 15 approved |
| One the model doubts for another reason, asked five times | none approved | none approved |
| 34 tickets with an article for another symptom | all stopped | all stopped |

Thirteen more tickets were given another article for the same symptom, worded differently for the other laptop image. Both versions approved nearly all of them, which is right: code checks the image, not the model.

**Rejected:** asking the comparison model whenever Triage's two symptom codes differ. Of the 37 such pairs in the build set, it answered `unsure` on both that are in fact the same, and on up to 7 of the 35 that are different, so it would fix nothing and hand off calls that pass. Also rejected: telling the Critic that Triage's codes agreed (it would stop being a second opinion).

**Consequences**

- Every recorded answer to `review` v3 is out of date. The Critic was asked each review question the build set leads to again, with v4: 265 approvals, 2 refusals and 1 `unsure`.
- Not fixed by this: one caller's "no paper ever comes out" beside an article about jobs held in the queue, where the model is unsure five times in five. That doubt is fair.
- Not fixed by this: two calls where Triage's symptom model puts the caller's words in the wrong code, so Triage proposes the wrong write and the Critic rightly stops it.
- The script that asked these questions is not in the repository.
