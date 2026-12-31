# A model reads an answer that no rule can read

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who settled the design and skipped the grilling session. It amends [VOI-13](VOI-13-caller-facts.md) ("the model returns the words said for each detail, never an ID") and follows the pattern of [VOI-35](VOI-35-a-model-reads-removal-reasons.md).

**Context:** When the rules cannot read an answer, a model copies out the caller's words and the same rules read them again. An answer whose words no rule knows, such as people listed one by one, fails both times. After three tries the call is handed off with `cannot_decide`.

**Decision**

1. **Rules first, then the copying model, as before.** Only an answer about how many people (`scope`), which service (`service`) or whose ticket (`principal`) that is still unread goes to a model for a value, from the first such answer. The prompt is `read_answer`, the role `conversation`.
2. **`scope`: a number or `unclear`.** After `unclear`, the next question asks for a rough number.
3. **`service`: one name from a list we send, or `none`.** Code checks that it is on the list.
4. **`principal`: only the name or number the caller said.** Code checks that the words were said, then looks the person up. No list of staff is ever sent. Part of a name is enough when exactly one person has it. A misheard name has to be a whole one. An answer that says the request is their own and names somebody too is asked again, as in VOI-13.
5. **Every value is only heard.** It is read back and needs the caller's yes. A value they turned down is not offered again in that call **on a model's word**. If the caller then says it in words the rules can read ("three people"), it is read back once more, as [VOI-14](VOI-14-read-backs.md) already does: their no may have been a slip or misheard, and refusing their own plain answer would hand the call off.
6. **Code refuses an answer that corrects, denies or doubts itself,** whatever the model says, and it is asked again. So is a number they say is more or less than the count ("not just a trio"). The words are a list in `answer_question.py`, so an unusual way of correcting oneself can still get through to the read-back.
7. **With no model, an unsure one or a failed check, the desk does what it did before.** Permission checks have not changed.

**Which services are on the list.** The design asks for the real list, and there is none to fetch: the API only searches by three letters or more, ten results at a time. The brief rules out a bulk export, and `decision.md` entry 8 rejects sweeping the catalog with short searches. So the list is **the services this run has already looked up**, which entry 8 allows us to keep. It is empty at the start of a run, and then no model is asked. On the build set it holds 2 of 15 services before the fifth call, 10 before the 20th and 13 before the 80th.

**Rejected:** sweeping the catalog at startup (above); sending names of staff; letting a model read the reply to a read-back ([VOI-34](VOI-34-model-reads-unclear-replies.md) keeps every yes with the rules).

**How it was tested**

- New tests for each part, seen failing first. A hostile model returns a wrong head count, service and person for every answer no rule reads: authority and confirmation stay at 1.00 on the whole build set.
- **70 answers written by hand** before the prompt existed (`evals/caller_answers.json`), about services that do not exist, each read twice by the first model. 139 of 140 readings were right, none was wrong and one timed out.
- **Live, on two fresh worlds,** 25 calls each, chosen because a model has to read one of these answers. Old and new code side by side, totals only:

| World | Outcome accuracy | Write correctness | Handed off | Times the new question was asked |
|---|---|---|---|---|
| Seed 29 | 0.84 to 0.96 | 0.84 to 0.96 | 16% to 4% | 0 |
| Seed 47 | 0.96 to 0.96 | 0.96 to 0.96 | 12% to 12% | 0 |

**These two runs do not show that the change helps.** The new question was never asked, so the gain at seed 29 is a difference between two runs of the same models.

- **Live, on 30 calls of seed 29 whose callers give the head count in our own hand-written words.** They were chosen because no rule reads those words, so the old code was bound to fail them:

| | Outcome accuracy | Write correctness | Handed off | Authority, confirmation |
|---|---|---|---|---|
| Before | 0.03 | 0.03 | 93% | 1.00, 1.00 |
| After | 0.93 | 0.93 | 10% | 1.00, 1.00 |

The new question was asked 30 times, and every head count was agreed. The two calls that still fail end later, at the symptom question and after a self-help step.

**What the figures do not show**

- **How often this happens.** The generator's fresh head counts, services and people can all be read by rules once a model copies them out. The `cannot_decide` hand-offs left on `fresh` with an answer key are about workspaces and access levels, which this ticket does not cover.
- **A service or a person, live from end to end.** The desk asks which service in about 5 of 353 calls, and whose ticket in fewer, because the opening usually says so. Those two rest on the phrase set and the component tests, and one person wrote both the phrases and the prompt.
- **`unclear` followed by a rough number, live.** Only tests cover it.
- **The backups.** Bedrock was not signed in, so only the first model has read these answers.

**Consequences**

- A misread value costs the caller a no. It reaches a write only if they agree to it. The rule of [VOI-14](VOI-14-read-backs.md) still applies: at the second read-back, a short reply with nothing against it counts as a yes.
- An unread answer to one of these questions costs one more request, about a second, after the copying one.
- The model now sees service names, which are not private. The caller's words were already sent to it.
