# OpenAI backups on Bedrock, started early

**Date:** 2026-12-31 · **Status:** Experiment. Abdul asked for it and skipped the ticket and the grilling session. Whether it stays is decided on the results. It amends [VOI-7](VOI-7-llm-adapter.md). How it works: [Models](../components/llm.md).

**Context:** Every live run so far had no backup, because Bedrock was not signed in. Once it was, our AWS account turned out not to be allowed any Claude model, and Bedrock has no Gemini. It does have the OpenAI models we use on Azure. Most requests that got no answer had timed out: the first model was stopped early to keep time back for a backup that was not there.

**Decision**

1. **Each backup is the same OpenAI model, on Bedrock.** The prompts and the reply shapes need no change. The Claude adapter stays, for an account that may use it.
2. **For Conversation and Triage, the backup starts beside a slow first model,** after 3 and 2 seconds. Each has until the deadline, the first answer that fits is used, and the other request is stopped.
3. **The Critic never overlaps.** A quick yes from one model could overtake a slower no from the other. The app refuses to start with that setting.
4. **A safety policy that stops either model ends the request,** as in VOI-7.
5. **A model that was overtaken is not counted by its breaker.** It may only have been slow.
6. **With AWS credentials, each request gets a key of its own,** good for 15 minutes and made on this machine. Nothing has to be renewed during a run.

To switch the early start off, take `next_model_after_seconds` out of `models.yaml`.

**Rejected:** asking both clouds every time (twice the cost, and few requests need it); only asking in turn (the first model is stopped early, and we estimated 6 unanswered requests in 1,000 against almost none).

**Results.** Authority and confirmation were 1.00 in every run. Costs are at Azure's prices.

With a **rough version**, in which only Conversation overlapped:

| Calls | Backup | Outcome accuracy | Write correctness | Wrong outcomes | Requests unanswered |
|---|---|---|---|---|---|
| Build set, 355 | no | 0.986 | 0.975 | 5 | 11 |
| | yes | 0.997 | 0.992 | 1 | 4, all stopped by a safety policy |
| Fresh world, seed 83, 356 | no | 0.958 | 0.930 | 15 | 17 |
| | yes | 0.961 | 0.938 | 14 | 3 |

With **this code**, on the 40-call sample:

| | Outcome accuracy | Requests answered | Conversation wait, median | Longest |
|---|---|---|---|---|
| Both clouds up | 1.00 | 140 of 140, all by Azure | 2.15 s | 3.96 s |
| Azure accepts requests and never answers | 1.00 | 141 of 141, all by Bedrock | 4.57 s | 6.31 s |

**What the figures do not show**

- **This code has no valid run on a whole world.** The one on seed 83 was spoiled: the computer slept from about 12 minutes in, and the AWS sign-in then ran out. Only 696 of 2,957 requests were answered and outcome accuracy was 0.39. It says nothing about the backup, but authority and confirmation stayed at 1.00 with most answers missing.
- On the build set the backup answered one request. Most of the gain came from letting the first model finish. Each setup was run once, so part of the difference is chance.
- On the build set's openings, read twice, the backup was slightly less accurate than the first model: 93.3% against 94.5% and 95.2%.
- What Bedrock charges for these models has not been checked.

**Consequences**

- One cloud going down no longer stops the desk. A mistake the model makes is not covered, because both clouds have the same model.
- **If Azure hangs instead of failing, its breaker never opens for Conversation and Triage,** so every request waits for the backup's start. This follows from point 5 and is the first thing to settle if the experiment is kept.
- The `us.` models may run in any of several US regions.
- A single sign-on login can run out during a long run, and the backup is then gone. A deployed run refuses that kind of sign-in.
- What a stopped request cost is not in the trace.
