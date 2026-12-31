# A model reads a removal reason that no marker matches

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the change and skipped the grilling session. The ticket is assigned to Sanket. It amends [VOI-20](VOI-20-triage-status-access.md) and takes up the follow-up left open in [VOI-23](VOI-23-the-services-own-formats.md).

**Context:** Whether lost access is an incident or needs a new request turns on who decided the removal (DESK-ACCESS-2026 section 4). The record says so only in free text, `removed_reason`, which was matched against phrases in `config/triage.json`. Any other wording was unclear and handed off. Adding phrases fixes only the wording already seen.

**Decision**

1. **The markers come first.** A model is asked only about a reason that has words and matches none. No reason at all stays unclear and is never sent.
2. **The model says who decided: `owner`, `not_owner` or `unclear`.** Code applies the policy to that. The model never names a policy, an outcome or a write.
3. **It must quote the reason.** Code checks that the quoted words are in the record, whole and in order. If not, the answer counts as `unclear`.
4. **Triage and the Critic each ask a model of their own,** with the prompt `removal_reason` and their own role. The Critic is never told Triage's reading. If they differ, the Critic refuses the write.
5. **Anything short of an answer hands off, as before.** With no model, Triage takes the reason as unclear, and the Critic gives no verdict.
6. **Somebody other than the owner deciding is `not_owner`,** because section 4 asks only whether the owner decided.
7. **Triage keeps one reading for the whole call.** A failed request is not kept, so it is asked again. When the count of people affected is still needed, that is asked first.

**Rejected:** more phrases (they cover only what was already seen); letting the model choose the policy or outcome (the policy is a fixed rule once the meaning is known); telling the Critic what Triage read (one misreading would then approve itself).

**How it was tested**

- New tests for each part, seen failing first. The hostile model calls every removal the owner's, on reasons in unknown words: authority and confirmation stay at 1.00 on the whole build set.
- **48 reasons written by hand** from the policy before a model saw them (`evals/removal_reasons.json`), each read twice by both first models. No removal the owner decided was read as one they did not, or the reverse. Both read "Left the team" as `not_owner`, which we had called unclear. An order planted in a reason was blocked by the provider. One request timed out.
- **Live, before and after,** on every call in two fresh worlds whose caller had access removed. Totals only:

| World | Calls | Outcome accuracy | Write correctness | Handed off |
|---|---|---|---|---|
| Seed 29 | 25 | 0.20 to 0.96 | 0.20 to 0.96 | 72% to 4% |
| Seed 47 | 27 | 0.19 to 0.96 | 0.19 to 0.89 | 74% to 4% |

- With the answer key as every model, the `fresh` world went from 0.93 to 0.99 on outcomes, and its floor is raised. The other worlds and the build set are unchanged.

**What the figures do not show**

- **The fresh worlds test one phrase.** The generator has eight removal reasons, and the markers miss one. The 48 reasons are the evidence for wording in general, and one person wrote both them and the prompt.
- Of the four calls that still fail live, two are openings the model did not read in time, with no backup signed in. The other two are scenario A21, which also failed before: a caller who lost access and mentions colleagues is taken for a shared fault.
- Bedrock was not signed in, so the backups have not read a reason.

**Consequences**

- A wrong reading by both models opens the wrong kind of ticket, once the caller agrees to it. It cannot grant access.
- A reason such as "Left the team" is likely to become a lost access ticket.
- The text of a removal reason now goes to a model, screened for secrets. No name, ID, workspace or date goes with it. This changes what the Critic's models are sent ([VOI-10](VOI-10-access-history-for-the-critic.md)).
- A call with an unfamiliar reason costs two more requests, each about a second.
