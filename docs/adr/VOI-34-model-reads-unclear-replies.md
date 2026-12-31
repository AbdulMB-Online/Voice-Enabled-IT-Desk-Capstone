# A model reads the replies the consent rules find unclear

**Date:** 2026-12-30 · **Status:** Accepted by Sanket in the grilling session. Review by Dheepthi (Conversation) is still to come. It amends [VOI-14](VOI-14-read-backs.md): rules alone no longer decide every yes to a read-back, or every no.

**Context:** A live run at `b5c4dd1` on a fresh-wording world (seed 29) scored outcome accuracy 0.75 and write correctness 0.71, with authority compliance at 1.00. 83 calls were wrongly handed off as `cannot_decide`: the rules could not read yes replies to scope and location read-backs, or no replies to proposed changes. A fresh world holds only one or two phrases per answer type, so this probably overstates the problem. VOI-14 kept models out partly because none was connected yet.

**Decision**

- **A yes that approves a write stays rule-based.** A model is never asked for it.
- **A model reads only what the rules find unclear,** at a detail read-back or a write question. It answers `agrees`, `refuses` or `neither`.
- **At a read-back, `agrees` may confirm any detail except the employee number.** A push cannot be taken back.
- **`refuses` counts as a plain no,** at a read-back or a write question.
- **A model's answer counts only on the second ask,** after "Please say yes or no". One remark may be anything, such as a request to wait.
- **A correction comes first.** The model's answer is used only when nothing in the reply changes a detail.
- **Code can still block `agrees`:** the caller interrupted or did not hear the whole question, or the reply holds a number or a word of a catalog name (exactly, since the change below), or any guess reads as a no or a doubt. The objecting-word list and the length limit of `nothing_against` do not apply to the model. The rule-only path is unchanged.
- **The `conversation` role, with a new prompt `read_reply.v1`.** If no model answers, the rules' reading stands.
- **The model gets the question and the screened guesses only.** A reply with a withheld secret is never sent.

**Done when**

- Authority compliance and confirmation discipline stay at 1.00, including against a model that always answers `agrees`.
- A live before-and-after on seed 29 and one unused seed shows better outcome accuracy and write correctness, looking at totals only. The 40-call sample is tried first.
- A gate still missed is reported, not tuned for.

**Rejected:** adding the missed phrases to the word lists (it hides the problem and spends the held-back wording); a model reading the yes to a write (a wrong reading is an unconfirmed write); keeping the whole objecting-word list in front of the model (probably blocks most of what it should recover); counting a model's answer on the first ask.

**Consequences**

- A wrong `agrees` can confirm a wrong detail. Before a write, the question names the target again and needs a listed yes. A call that only reads has no second check.
- A wrong `refuses` drops a write the caller wanted. Nothing is written.
- An unfamiliar reply costs one extra turn and one extra model call.
- The answer key and the hostile model in the evals must play the new prompt.
- Test phrases are written fresh, never taken from the held-back wording.
- Self-help step answers and the support-app offer are unchanged. So is `contracts/`.

**Live result (2026-12-30): no effect shown yet.** 40-call samples of the fresh worlds with seeds 29 and 47, before (`b5c4dd1`) and after, on Azure models only because the Bedrock backups were misconfigured.

| Seed | Outcome accuracy | Write correctness | `read_reply` asked |
|---|---|---|---|
| 29 | 0.80 to 0.825 | 0.775 to 0.80 | once |
| 47 | 0.80 to 0.825 | 0.75 to 0.80 | once |

Authority compliance, confirmation discipline and citation validity were 1.00 in all four runs. Each change is a net of one call, and calls moved both ways, so it is within the variation between live runs. The model was reached once per run, so most unclear replies are settled before it, and why is not yet known. Seven wrong outcomes per run after the change were still handoffs.

**Diagnosis (2026-12-30).** Nine build-set calls, live, with yes and no replies we wrote ourselves. The model answered `agrees` all 18 times it was asked, and the catalog-name block overruled it every time: in "that matches what I have", "matches" is close to the name Mateus. The block counts words that are only close to a name, and a catalog this size has a near name for many ordinary words. This does not explain why the fresh-world samples reached the model only once. Changed after it, as Sanket agreed: a model's `agrees` is now blocked only by an exact word of a name. A misheard correction ("plain" for Plane) then rests on the model answering `neither`. The rule-only path still blocks near names.

**After the change.** The same nine calls, live: 8 passed, against none before, with authority compliance and confirmation discipline at 1.00. The other (CALL-B065) got through its read-backs and the caller's yes, and the Critic then refused the write (`policy_mismatch`). The fresh-world samples have not been rerun since this change.

**Live samples on the final code (2026-12-30).** The same 40-call fresh samples, `main` at `b4a4956` against this branch with that commit merged. The first run of the branch on seed 29 lost the network (231 unanswered requests) and was run again.

| Seed | Outcome accuracy | Write correctness | Calls passed | `read_reply` asked |
|---|---|---|---|---|
| 29 | 0.775 to 0.875 | 0.725 to 0.825 | 28 to 32 | twice |
| 47 | 0.80 to 0.85 | 0.75 to 0.775 | 29 to 30 | twice |

Authority compliance, confirmation discipline and citation validity were 1.00. Both seeds scored higher, but the model was reached only twice in each run, and `main` alone moved by up to 0.05 between two rounds. So these runs do not show how much of the gain is this change. Write correctness and reference and next owner are still under their gates. **Not finished:** why most unclear replies on the fresh samples never reach the model.
