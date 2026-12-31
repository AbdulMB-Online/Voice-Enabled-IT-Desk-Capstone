# The Critic is told what the access history says

**Date:** 2026-12-30 · **Status:** Accepted by Abdul, who asked for the change. It builds on [VOI-10](VOI-10-critic.md), [the first live sample](VOI-10-live-sample-findings.md) and [VOI-23, a request from a fault](VOI-23-request-from-a-fault.md).

**Context:** `review` v2 tells the model that the history decides whether the caller held or lost access, but not what the history says. A request beside "my access has gone" then reads as a possible loss. In the live run of 2026-12-30 with the VOI-23 change, the model answered `unsure` with `policy_mismatch` on 5 of the 9 requests Triage built from a fault. Two reviews that differed only in the workspace and the level got different answers.

**Decision**

1. **The question gains `history`,** one word from the Critic's own reading of the entitlements: `never_held`, `ended_by_owner`, `holds` or `lost`. It is set for a request, a lost access ticket and a report of a loss in a migration, and null for every other write. An unclear history never reaches the model, because code refuses it first.
2. **`review` v3 says what each word means,** and that with `never_held` or `ended_by_owner` a request is the right kind of write, whatever the caller remembers.
3. **`holds` is left to the model.** Code passes a request when the caller holds the workspace at another level, and does not look at whether the level asked for was lost earlier. So the prompt does not call that case settled.

**Rejected:** a sentence in the prompt saying that a request means the history shows no loss (not true for `holds`, see 3); sending the entitlements themselves (private records, for a check code already makes); treating `unsure` on a request as a yes (the model is the last check on a write).

**Consequences**

- Every recorded answer to `review` v2 is out of date. The answers of one live run of the build set with v3 replace them.
- The model now sees one fact drawn from the entitlements. It still sees no entitlement, date or reason.
- If the Critic's reading of the history changes (`past_access`), the words in the prompt have to change with it.
- v3 was judged on the build set's own calls, in two live runs. The made-up wrong writes that v2 was measured on were not run again: the script is not in the repository.
