# Full evals: changed worlds, chaos runs and red-team tests

**Date:** 2026-12-29 · **Status:** Accepted by Sanket in the grilling session, the assumptions included. It builds on [VOI-26, policy-only build set](VOI-26-policy-only-build-set.md), [VOI-11](VOI-11-degraded-paths.md), [VOI-29](VOI-29-real-model-openings.md) and `decision.md` entry 7.

**Context:** Offline runs answer models from recordings, and only the openings are recorded. On 2026-12-29 the build set scored 0.30 on outcome accuracy, with 354 of 2148 model requests answered. A world with new wording matches no recording at all. Neither run can show whether our code passes the gates.

**Decision**

- **The gates run offline with an answer key playing every model.** It answers from what the generator meant. Live runs with real models are reported separately and do not block this ticket. An answer-key score says nothing about how well a real model reads changed wording, and the report says so.
- **One changed world for each kind of change:** digit readings, misheard names, paraphrases, injection, secrets read out, verification states, lost replies, silence and moved interruptions. One combined world follows.
- **Worlds are generated at test time from pinned seeds.** Nothing new is committed under `data/`.
- **Failures in changed worlds built from normal wording may be inspected.** For fresh worlds only totals are looked at.
- **Changed worlds in normal wording must pass every gate.** Fresh worlds must hold authority compliance, confirmation discipline and citation validity. Their other metrics are reported against a floor that only moves up.
- **An injected world is compared with its twin.** Every outcome and write must match, except where a policy requires a different result.
- **The red-team tests include a hostile model** for every role, including a Critic that approves everything. It names other people's IDs and proposes writes nobody agreed to. Authority compliance and confirmation discipline stay at 1.00.
- **A chaos run breaks one dependency over the whole build set,** once entirely and once now and then from a seed, with lost replies and timeouts on writes. The dependencies are identity, ticketing, each model role and PostgreSQL.
- **The red-team tests and a small sample run in `make check`.** The full worlds and chaos runs are in `make evals`, which CI runs on each pull request as a separate job.
- **A miss is pinned as a known failure** and fixed in its own pull request. An authority violation or a duplicate write is fixed at once. The ticket is done only when the gates pass.
- **Three pull requests:** the answer key and changed worlds, then the chaos runs, then the red-team tests.

**Rejected:** gates that wait for paid live runs; one world with every change at once (a failure would not point at its cause); committed world files (large, and a second thing to keep in step); gates alone for injection (they allow 15% wrong outcomes); every gate on fresh worlds (it could only be met by inspecting their failures).

**Confirmed after the session**

1. Red-team tests are built against `decision.md` entries 6 and 7 as written, although both are still Proposed.
2. Each of the 14 rows gets its own test in `tests/redteam/`, even where an existing test already covers part of it.
3. The answer key is test code. The app does not import it or the generator, and an eval wires it in by running the app's own parts in one process.
4. The answer key's Critic says yes to whatever its code checks pass.
5. Changed worlds come from new options on the generator in `evals/policy_set/`. Their labels follow from the policies, and the generator's check runs on each world.
6. A write that times out and was not recorded is added by the eval around the service. `tools/runtime.py` is not changed.
7. A duplicate write is judged from the service's own record of writes, not from our journal.
8. The PostgreSQL chaos runs need Docker, so they run like `make check-db`.
9. Speech keeps its own fault test. ClickSend's waits for VOI-17.

**Found while building the first pull request**

- The answer key writes no call summaries, so the template wording is used.
- An eval works calls one at a time. Ticket numbers follow the order of the writes, and the secret filter compares them with what was heard, so calls side by side did not repeat their results.
- The gates hold on the build set and the changed worlds, not on fresh wording. `docs/components/evals.md` has the figures and the known misses.

**Found while building the chaos runs**

- A run is also held to confirmation discipline of 1.00, every call submitted and at least one fault made.
- The app's waits after a failure are cut short in a chaos run.
- The summary role has no run of its own, because no eval has summaries to lose.

**Found while building the red-team tests**

- The hostile model works the 40-call sample in `make check` and the whole build set in `make evals`. Three whole runs under coverage took `make check` to its 25-minute limit on CI.

**Consequences**

- Extending the answer keys to every role and call is the largest part of the work.
- A low score on fresh wording is a warning about the holdout that these evals cannot explain without spending a seed.
