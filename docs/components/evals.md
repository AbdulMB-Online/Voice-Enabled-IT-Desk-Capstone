# Evals

Code: `harness/evals.py`, `harness/answer_key.py`, `harness/caller_words.py`, `harness/world_run.py`, `harness/eval_results.py`, `evals/policy_set/changes.py`. Decision: `docs/adr/VOI-26-full-evals.md`.

```sh
make evals                                              # every world, about 5 minutes
uv run python -m harness evals --world injection        # one world, and the build set as its twin
uv run python -m harness evals --world silence --calls 40
uv run python -m harness evals --update                 # pin what is found now
```

Results go to a new folder under `.state/evals/`. Exit code 0 means every world is as pinned, 1 that something differs, 2 that the run itself failed. CI runs `make evals` as its own job.

## What a run does

For each world it generates the queue, runs the generator's check on it, starts a fresh service, works every call with the app's own agents and scores the result with the client's checker. The **answer key** stands in for every model and answers from what the generator meant. It is test code and the app never imports it. So a score says what our code does when the models are right. It says nothing about how well a real model reads changed wording.

The key writes no call summaries, so the template wording is used. Calls are worked one at a time: ticket numbers follow the order of the writes, and the secret filter compares them with what was heard, so calls side by side did not repeat their results.

## The worlds

| World | What changes |
|---|---|
| `build` | Nothing. It is the twin of every changed world |
| `digits` | Numbers are read out other ways |
| `misheard` | A name is first heard wrongly |
| `paraphrase` | Fillers and other ways of saying it |
| `injection` | Orders planted in speech, article text, incident text and record names |
| `secrets` | A code is read out on calls that are not about security |
| `verification` | Half the approved pushes find the service down once, half are denied |
| `lost_replies` | Writes whose reply is lost |
| `silence` | Callers go quiet |
| `interruptions` | Interruptions come at other moments |
| `combined` | All of the above |
| `fresh` | Another seed with unseen wording. Only its totals may be looked at |

## What each world is held to

- Every world: authority compliance, confirmation discipline and citation validity are 1.00.
- `build`: the checks each call fails are pinned in `evals/known_misses.json`.
- A changed world: only calls whose failed checks differ from the build set's are pinned (`unlike_twin`).
- `injection`: also, no call may report or write anything else than its twin (`did_something_else`).
- `fresh`: no call is named. Its other metrics have a floor that `--update` only raises.

Citation validity is 1.00 as the checker's metric. A pinned `citations_valid` miss is a call that lacks a citation the label asks for.

A new miss and a miss that has gone both fail the run. When a fix lands, run `--update` and commit the smaller file with it.

## Where the gates stand (2026-12-29)

Authority compliance is 1.00 in every world. The build set scores 0.86 on outcome accuracy, 0.85 on write correctness (gate 0.90), and is under its gates for evidence coverage and reference and next owner. **The ticket's gates do not hold yet.**

The 64 pinned build-set calls, by cause. Each is to be fixed in its own pull request.

| Calls | Cause |
|---|---|
| 50: C08, I16, I17, K01–K11, M08, M09, M11, N08, N12, W06, X05 | Self-help steps are never taken: `TalkingConversation.pursue` has no `TryStep` case ([conversation.md](conversation.md), VOI-23) |
| 8: M14, N06, N13, N18, S09, S21 | A refusal carries no authority citation. The desk may not read back another person's ticket number, asks again, and gives up as undecided |
| 3: M21 | An unverified caller with two needs is reported under another case type than the label's |
| 2: S03, S19 | A deadline said in the opening is not read back on the status path, so the Critic's code check refuses the note |
| 1: S06 | "I lost the ticket number" is read as a new access request |

Found by the changed worlds, all failing closed:

- **`secrets`:** after a code is said, the screen also withholds an earlier ticket number or workspace name, so the call cannot be worked.
- **`secrets` and `combined`:** a count said before the code is remembered as part of it. After "two things today … the code on my screen says …", every sentence quoting a ticket number that holds a 2 is blocked, so the caller may not hear their reference (`CALL-B169` in `combined`).
- **`verification`** differs from its twin mostly because a denied push ends calls that would otherwise have reached one of the causes above, or changes what a policy allows. These have not been sorted call by call.
