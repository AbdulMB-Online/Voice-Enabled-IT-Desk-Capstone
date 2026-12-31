# Critic

Reviews every write after the caller's yes and before it is sent. Why it works this way: [VOI-10](../adr/VOI-10-critic.md).

```python
critic = Critic(ports_for(Agent.CRITIC), llm, load_critic_config(), book)  # one per call
verdict = await critic.review(request)   # recorded with the gateway, then returned
```

What a refusal leads to is in [orchestrator](orchestrator.md#critic).

## The order of checks

It stops at the first step that finds something wrong, and only the last one asks a model.

1. **The proposal:** it is the write Triage decided, on the facts as they are now.
2. **The rules:** each one cited is in force and can apply to this kind of write. Every section that can apply is unchanged.
3. **The text:** the model screen finds no secret in it.
4. **The records,** which it reads itself through its own guarded ports.
5. **The model,** with the prompt `review`. `unsure` is a no, and so is an approval that gives reasons.

A record it cannot read, or no model, raises a `PortError`. There is then no verdict, nothing is written, and the need is handed off.

## What code checks

Every field of the write is checked against what the caller agreed to: the target, the level, the count, the place and the deadline. The queue or group must be the right one.

| Write | On top of that |
|---|---|
| Note | It is the ticket the caller meant, and that ticket is still open. Without its number, no other open ticket fits what they named, and they agreed to what they named |
| Request | The caller does not hold the access, did not lose it, and has no open request for it. The approver is right for the day. It is for the caller |
| Lost access | The history shows the access was removed with no decision by the owner. No ticket is open for it |
| Own problem | Only the caller is affected. The article is current and fits their laptop. The steps went as the ticket says, going by the last result of each. An open ticket may end on a step the caller could not do |
| New incident | The desk has not already opened one for the service and site |
| Report | The incident was open, on a part the service depends on, and at the caller's site |

## What the model sees

The write and its text, this need's words and agreed details, the steps tried, the title and text of the article they come from, and the policy sections. Whether the article is for the caller's symptom is its call, as no field says so. With an incident, also the title and summary of each one that passes every check code can make. All of it is screened for secrets on the way out.

For a write about access to a workspace, also `history`: one word for what the entitlements say of the caller's own access to it (`never_held`, `ended_by_owner`, `holds` or `lost`). The caller's words can say otherwise, and the history decides ([VOI-10](../adr/VOI-10-access-history-for-the-critic.md)).

When no marker matches the reason access was removed, a separate request comes before the review: the reason alone, with the prompt `removal_reason`. The Critic asks for itself and is not told what Triage read, so it refuses the write when the two differ ([VOI-35](../adr/VOI-35-a-model-reads-removal-reasons.md)).

Apart from that reason, it never sees an entitlement. Nor does it see employee numbers or IDs, devices, tickets, the caller's other needs, or the time a step was tried. The caller's deadline is kept.

## Changing it

- **A policy section, a group or a word list:** `config/critic.json`. The service's own words are shared with Triage, in `triage.json`.
- **A policy rule:** change it in Triage and here. If only one changes, writes are refused, not wrongly made.
- **The prompt:** as in [llm](llm.md). Every recorded answer to it is then out of date.

## Where things are

| What | Where |
|---|---|
| The order of checks, and the question | `agents/critic.py` |
| The reads | `agents/critic_evidence.py` |
| The checks, one file for each kind of write | `domain/critic/` |
| What the model is asked and may answer | `domain/critic/question.py` |

## In a test

- **One review:** `tests/support/critic.py` has a correct write of each kind to break. `SaysYes` is a model that approves whatever code passed.
- **The build set:** `tests/component/test_critic_build_set.py` reviews every write the labels expect, and each one again with a single mistake in it.

## Limits

- **How well the model judges** was measured on made-up build-set writes (prompt `review` v2, 204 questions in three draws, the last with the final wording). It approved 105 of 108 right writes and stopped all 96 with one mistake that only judgement can find: another symptom, an incident that already covers it, a text that claims too much, or a sign of a compromise. Self-help tickets were not among them.
- **Offline runs hand off a write** whose review is not recorded. The reviews of one live run of the whole build set with `review` v3 are.
- **`review` v3 and v4 were not run on the made-up writes** above: the script is not in the repository. v4 was judged on the build set's own self-help tickets, right ones and ones given an article for another symptom ([VOI-10](../adr/VOI-10-failed-steps-and-the-critic.md)). Asked every review question the build set leads to, it approved 265 of 268.
- **`review` v5 compares the kind of fault,** not the words or the part named ([VOI-10](../adr/VOI-10-the-kind-of-fault.md)). It was judged on the build set's reports and new incidents, right ones and ones made wrong: it approved 84 of 85 right ones and stopped all 250 wrong ones. Asked every review question the build set leads to, it approved 268 of 271. The kinds it lists repeat Triage's symptom codes in plain words, so a new code needs a look at the prompt.
- **A report of one is a loss in a migration.** It passes only when the verified caller's history shows the loss and the open incident it names is the only one that covers the workspace's wave. An incident whose waves cannot be read refuses the write. The Critic reads waves with the same code as Triage (`domain/waves.py`), so a fault there passes both.
- **Two laptops:** when the facts name none, the Critic matches the caller's own words (`ReviewRequest.unresolved`) against the requester's laptops with its own code (`domain/critic/laptop.py`), not Triage's choice. A reply counts only when every word besides the laptop's name is known to be harmless or a fault. Otherwise it settles nothing, and a write whose article fits only some laptops is then refused.
- **"Applies to" lines:** only two forms are understood, "all laptops." and "laptops on the X image, models Y and Z only." with either condition left out. Any other wording refuses the write.
- It does not notice that Triage missed an article that fits, or that steps of an article were left out.
- Whether a record says everything the policy asks for is VOI-24's check. The deadline on a note is checked now.
