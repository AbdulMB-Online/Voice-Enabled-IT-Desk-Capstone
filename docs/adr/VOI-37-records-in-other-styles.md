# Testing on records written in other styles

**Date:** 2027-01-02 · **Status:** Accepted by Abdul, who asked for it and skipped the grilling session. Review is still to come: it adds a trace kind and a port, which Triage (Sanket) and the contracts (Dheepthi) share. It takes up what [VOI-23](VOI-23-the-services-own-formats.md) left open and builds on [VOI-26](VOI-26-full-evals.md).

**Context:** Our generator wrote articles, removal reasons and update times in one style, and our readers were written to it. The client's were different, the desk could read none of their articles, and every check passed. Our tests could not see such a difference, and a run did not report it. One case did not even hand off: an article with steps numbered "1)" was taken for one without steps, so the caller was offered a ticket as if it did not exist.

**Decision**

1. **Two more changed worlds.** Same people, calls and labels. Only the words of articles, removal reasons and update times change, and a few articles that explain a policy are added.
   - `record_styles`: styles the desk must read, the forms of [VOI-23](VOI-23-the-services-own-formats.md) among them. Every call must end as in the build set. It is also part of `combined`.
   - `unseen_styles`: styles held back, as the wording of `fresh` is. **Nobody working on the desk reads `evals/policy_set/unseen_styles.json`, and only totals are looked at.** It has a floor that only rises.
2. **The held-back styles were written by a separate model session** that was given `docs/API.md` and the file format, and told to open nothing else. It reported only counts. Its author's idea of variety is still one model's, not the client's.
3. **What cannot be read is traced.** `UnreadTrace` holds the kind of record, the part and the ID, never the words. Triage reports what it reads itself, through a new port, `UnreadRecords`, once a call. The service client reports a record that does not fit its contract. The dashboard counts them.
4. **An article counts as one with steps however they are numbered,** or if it says which laptops it is for. If its steps cannot be read it is not taken for a missing article: the call hands off when it is the one that fits.
5. **An article passed over for having no steps is traced too** (`no_steps_found`). Most explain a policy, so this is a list to check, not a fault.
6. **A restyled world keeps the generator's words** in `_own_words`, which the service never gives out. The generator's check works the labels out from those, and checks that nothing but words changed.

**Rejected:** rewriting the build set (old scores could not be compared); putting the styles we know we cannot read in `record_styles` (one such article stops every search on its service, which would hide whether the client's forms still work); sending unreadable records to a guard trace (nothing was blocked).

**What it found**

| Held-back styles, with a model that is always right | Outcome accuracy | Write correctness | Tickets opened as if there were no article |
|---|---|---|---|
| Steps in another form taken for none, as before | 0.77 | 0.75 | 18 |
| **Now** | **0.76** | **0.74** | **6** |
| Tried and not kept: an incident's update time is never refused | 0.87 | 0.86 | 6 |

- **Both are below their gates** (0.85 and 0.90). Authority, confirmation and citations stay at 1.00.
- Outcome accuracy fell by five calls. In three, the ticket had been right by luck: the steps would not have helped. In two, the call now hands off before the caller comes to a compromise.
- **The largest cause is one field nobody uses.** 44 incidents were refused whole because `next_update` was written another way.
- The other causes: 16 articles whose condition line, and 10 whose steps, could not be read.
- All 86 calls with a wrong outcome have a trace of something unread.
- With the condition wording of before 2026-12-31 put back in a copy, 50 calls in `record_styles` fail. So that world would have shown the problem.

**Consequences**

- `no_steps_found` appears on every run that meets an article explaining a policy.
- Follow-ups, not decided: take `next_update` as any text or leave it out of the contract; read common numbering and punctuation; then perhaps a model for the condition line, checked by code. Judge each by the totals, never by reading the styles.
- The symptom text and wave numbers of incidents are still in our own style only.
- With a model that is always right, a removal reason is always understood. How a real model reads strange ones is measured by `evals.score_removal_reasons`.
