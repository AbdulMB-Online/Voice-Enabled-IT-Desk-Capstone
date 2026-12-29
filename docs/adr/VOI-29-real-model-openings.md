# Conversation with the real model: recording and judging the openings

**Date:** 2026-12-28 · **Status:** Accepted for VOI-29. The team reviews it in the pull request.

**Context:** A model reads every opening ([VOI-13](VOI-13-caller-facts.md)), and until now only a scripted one has. [VOI-7](VOI-7-llm-adapter.md) built recording and replay, and left the openings to this ticket. A live harness run could record them, but it works whole calls and pays for Triage and the Critic as well. A backup model must pass the same evals as the first ([decision 9](../../decision.md)), and a recording is found by its question, whichever model answered.

**Decision**

- **Only the openings are worked.** One command starts each call on a scratch service, reads its opening through the guard and Conversation, and stops there. The question is the one the app asks, so a recording always fits.
- **Each model is asked on its own,** never as a backup for the other. The first model's answers go in `evals/recordings`, which offline runs replay. The backup's go in `evals/recordings/backup`, which only its own test reads. This command ignores an answer in the folder from any other model. An ordinary offline run does not check the model.
- **A slow answer is kept, and counted.** Recording allows more time than a call does, and reports how many answers would have come too late. Failed requests and calls that could not start are counted too, so an outage does not look like a bad model.
- **What an opening should give is worked out from the call script.** A recorded value that the script does not accept is wrong. A value that was said and not recorded is missed. The number of needs is checked. When a name was misheard, code cannot tell whether it was said, so the call is listed to check by eye. Symptoms have no single right wording, so only their presence is checked.
- **CI pins the exact misses.** A new one fails the test, and so does a listed one that now passes.
- **A prompt change also has to hold on wording we have not seen.** Each version is run on openings held back from the build set, and only the totals are looked at. A version that does worse there is not kept.
- **We stop** at 95% of the expected details for each model, with no wrong value that skips the read-back, or after three new versions. What is left is listed with a reason.
- **An opening split by pauses is joined before the model reads it.** The likeliest guess of each piece comes first, then the other guesses, one changed at a time. A joined guess is never more likely than one made of likelier pieces. This needs no new prompt.
- **A limit that records a wrong fact is fixed. One that only makes us ask again stays,** with its reason in [conversation.md](../components/conversation.md).
- **The results are evidence for the model order, not a change to it.** `models.yaml` changes only when the team agrees.

**Rejected:** recording through a full live run (several times the cost, again for every prompt change); one folder for both models (the later answer would replace the earlier one); a hand-written answer key (slow, and redone with every new build set); a minimum share instead of a list (other calls could start failing unseen); sending the pieces of an opening as a list (a new input shape and prompt, for the same result).

**Consequences**

- Every prompt change means recording all openings again, for both models.
- If no model answers a joined opening, all of it is kept as one need. Before, the pieces that were read stayed separate.
- Every build-set opening is one unbroken utterance, so the recordings say nothing about pauses. Those have tests of their own.
