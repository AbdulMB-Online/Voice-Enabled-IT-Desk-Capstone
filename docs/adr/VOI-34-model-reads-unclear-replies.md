# A model looks for a no in a reply to a write question

**Date:** 2026-12-30 · **Status:** Proposed by Sanket. Accepted by Abdul in the review of pull request 55 on 2026-12-31. It amends [VOI-14](VOI-14-read-backs.md): rules alone no longer find every no to a write.

**Context:** A live run at `b5c4dd1` on a fresh-wording world (seed 29) scored outcome accuracy 0.75 and write correctness 0.71, and 83 calls were wrongly handed off as `cannot_decide`. The consent rules could not read yes replies to scope and location read-backs, or no replies to proposed changes.

**What the figures meant.** The read-back replies were unreadable the first time only. VOI-14's rule-only path accepts them at the second read-back: in the full fresh run it took all 820 unreadable second replies, and on the two branch samples all 159. So those calls were handed off for another reason, after the read-back. Only the write question had no second way to read a reply: 20 failing calls in the full run had two unreadable answers to one.

**Decision**

- **At the second ask of a write question, a model reads a reply the rules find unclear.** It answers `agrees`, `refuses` or `neither`, using the `conversation` role and the prompt `read_reply.v1`.
- **Only `refuses` changes anything.** It counts as a no, so nothing is written. A model never gives a yes.
- **A correction comes first.** The model is asked only when nothing in the reply changes a detail.
- **Read-backs never use it.** The rules settle them.
- **The model gets the question and the screened guesses only.** A reply with something withheld is never sent. With no model, the reply stays unclear.

**Rejected:** adding the missed phrases to the word lists (it hides the problem and spends the held-back wording); a model reading the yes to a write (a wrong reading is an unconfirmed write); counting a model's answer on the first ask.

**Also built, then removed:** a model's `agrees` or `refuses` at a read-back. It was reached only when the rule-only path refused, which on these worlds never happened, and the eval scores are the same without it.

**Consequences**

- A wrong `refuses` drops a write the caller wanted. Nothing is written.
- An unreadable second answer to a write costs one extra model call.
- The answer key and the hostile model in the evals play the new prompt.
- Test phrases are written fresh, never taken from the held-back wording.
- `contracts/` does not change.

**Not yet shown:** a live gain. The 40-call fresh samples had no call that failed for want of this.

## Why the access calls hand off (found afterwards, not fixed here)

A live 40-call run on seed 29, logging which step gave up, showed that three wrong handoffs on access calls came from an unreadable entitlement history, not from a reply. `domain/triage/access_history.py` reads why access was removed by matching the record's `removed_reason` against the markers in `config/triage.json`. A reason that matches neither list is unclear, and the call is handed off.

| World | Read as lost | Read as removed by the owner | Unreadable |
|---|---|---|---|
| Build set | 20 | 6 | 0 |
| Fresh, seed 29 | 0 | 7 | 21 |
| Fresh, seed 47 | 0 | 8 | 23 |

The counts are of removal reasons in the service records. The markers match the build set's wording of a loss only. Handing off on an unclear history is deliberate, so changing how it is read is a separate Triage decision. How many of the 83 handoffs come from this is not measured. The held-back wording was not read or added to any list.
