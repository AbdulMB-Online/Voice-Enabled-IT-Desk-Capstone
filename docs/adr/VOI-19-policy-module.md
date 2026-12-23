# Policy module

**Date:** 2026-12-23 · **Status:** Accepted by Sanket in the grilling session. Review by Abdul (the gateway and the Critic read policy text) and Dheepthi is still to come. It builds on two earlier team decisions that are still Proposed, from the team's decision log (not in this repository): policies are enforced by code through a rule file, not stored in the graph (decision 1), and the policy version is chosen by the call's date, never the ticket's (decision 6). Both are repeated in the build plan. Nothing here depends on them being accepted.

**Context:** Rules that decide an outcome must follow the policy in force on the day of the call, and must stop when the text behind them changes. One rule applied from a policy that is not in force, or from a section that has since been reworded, is a wrong answer given with confidence. Every policy except `DESK-TRIAGE-2025` takes effect on 2026-07-01, so a call before that date has no full set of policies.

**Decision**

- **The call's start date decides.** `PolicyBook.for_call(started_at)` is built once per call. It never reads the machine clock or a ticket's date. A replayed call gets the policies of its own day.
- **Policy families.** Policies that replace one another are listed together in the rule file, such as the two triage policies. Within a family, the in-force policy is the one with the latest effective date that is not after the call's start. The dates are parsed from each policy's header. A policy in no family is not selectable.
- **A rule applies only when its own policy is in force.** `DESK-TRIAGE-2025` has no rules, so it is never applied. Before 2026-07-01 the in-force triage policy is the 2025 one, which no rule names, so every triage rule is blocked. The other policies are not yet in force either, so every rule is blocked. A start date that is missing blocks everything too. A date far in the future keeps the latest policy in force, because policies have no end date: only a newer policy in the family can replace one.
- **A changed section blocks only the rules that cite it.** Each rule holds its policy, section, a verbatim quote and the section's hash. The header block is section `0` and is hashed too. A changed header blocks every rule in that policy's family, because it may have moved the effective date and so which policy is in force. A header that cannot be parsed, or a policy that cannot be read, blocks the family for the same reason.
- **The hash** is SHA-256 over a section's text, from its `## N.` heading to just before the next one. Only line endings and trailing whitespace are normalized, so a Windows checkout does not change it.
- **When it is checked.** The policy text is read through `PolicyReader` at boot, as `Agent.TRIAGE`, and again at the start of each call from that same snapshot. If the boot read fails, every rule is `BlockedRule(policy_unavailable)`. A failure to load never means "assume unchanged".
- **Rules live in `deskagent/config/policy_rules.json`,** loaded into frozen Pydantic models and validated at startup. A script seeds it from `data/policies/`. This ticket adds a rule for each section that a build-set scenario cites. The tickets that use a rule (VOI-20, 23, 24) add their own as they need them.
- **What the book returns:** a `RuleRef` carrying the real `section_hash`, or `BlockedRule` with a reason: `not_in_force`, `section_changed`, `header_unreadable`, `policy_unavailable` or `unknown_rule`.
- **A blocked rule means a handoff** to `Q-APP-FOLLOWUP` with `HandoffReason.CANNOT_DECIDE`. No policy names a queue for this case. The choice is ours, not the client's, and the queue name is in the rule file.
- **Where the code lives:** pure functions in `deskagent/policy/`, with no I/O, under `mypy --strict` and with 100% line and branch coverage. Only a thin loader touches `PolicyReader`. `contracts/` does not change: `RuleRef.section_hash` stays a `Token`.

**Rejected:** applying `DESK-TRIAGE-2025` to matching and isolated problems before the cutover, since its rules contradict the 2026 labels and no other policy would be in force beside it; handing off the whole desk when one section changes, which turns a wording fix into an outage; hashing the whole file, which blocks every rule for any change; reading the policy again on every call, which adds a request to each call and changes nothing; keeping the date range in the rule file, where a typo moves the cutover without anyone noticing; hard-coding 2026-07-01.

**Consequences**

- Calls before 2026-07-01 always hand off. The build set has none, and the plan left that case out of the dataset (G19). A client answer for it is a business decision.
- A deliberate edit to a policy blocks its rules until someone re-seeds the rule file and reviews the new quote. This is the intended behaviour.
- A long-running process sees a changed policy only on restart. An operator who changes a policy must restart the app.
- Triage, Ticket and the Critic must handle `BlockedRule` as a handoff and never fall back to a default.
