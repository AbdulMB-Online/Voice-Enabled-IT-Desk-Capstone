# Build against calls generated from the policies

**Date:** 2026-12-22 · **Status:** Accepted for the approach. The points marked open are Proposed.

**Context:** One fixed set of calls invites tuning to it. The earlier 80 calls were also shaped by the client's file format and world size (`decision.md` entry 12).

**Decision:** Build and test against calls generated from the policies alone. The earlier 80 calls are removed from the repository (they remain in Git history), so the only independent check is the hidden 49.

- Each scenario comes from a policy section and is listed in `evals/policy_set/SCENARIOS.md`.
- A seed picks people, places, service names, some dependencies, record IDs, dates and phrasing. `--fresh` uses only names and phrases held back from normal worlds.
- 18 situations the policies do not settle are left out.
- Calls with two needs are included.

**Proposed: which need a two-need call reports.** The contract allows one outcome per call.
1. A suspected compromise wins, and the other need is dropped.
2. Otherwise, the first need that changes a record.
3. Otherwise, the first need raised.

**Limits**
- The labels and the check that confirms them were written by the same author. They can share a misreading of a policy, so a person must review the labels.
- Phrasing comes from a fixed bank. `--fresh` tests unseen phrases, but one author wrote them all.

**Changed after an outside review (2026-12-22)**
- Record IDs followed the order of the scenarios, so callers with neighbouring IDs were in the same kind of scenario 97% of the time, against 11% by chance. IDs are now random, and a check guards this.
- Callers approved some actions on any target. Each yes now names its targets.
- Every seed shared the same sites, services, dependencies, articles and outcome mix. These now vary.

**Open**
- Does the client expect the same rule for two-need calls? Ask before the holdout.
- `CALL-B001`, `B011` and `B033` are the same kinds of call as before, so the milestones in `PLAN.md` still hold.
