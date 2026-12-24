# Policy

Decides which policy text is in force for a call, and stops a rule when the text behind it has changed. Why it works this way: [VOI-19](../adr/VOI-19-policy-module.md).

```python
rules = load_rule_file()                                  # at startup; refuses a bad file
snapshot = await load_snapshot(policy_reader, rules)      # once at boot, as Agent.TRIAGE
book = PolicyBook.for_call(snapshot, rules, call.started_at)   # once per call
found = book.rule("triage.3")      # a RuleRef to put in a decision, or BlockedRule(reason)
```

A `BlockedRule` means a handoff to `book.handoff_queue` (`Q-APP-FOLLOWUP`) with `HandoffReason.CANNOT_DECIDE`. Never fall back to a default or to another rule. A suspected compromise goes to `book.security_queue` (`Q-SECOPS`, from DESK-SECURITY-2026 section 1).

| Module | Job |
|---|---|
| `sections.py` | Cuts text into sections (`0` is the header) and hashes them (SHA-256, line endings and trailing spaces ignored) |
| `effective.py` | Reads the one "Effective YYYY-MM-DD" date from a header |
| `rules.py` | The rule file model. Refuses a policy in no family, a repeated rule ID, a missing header hash |
| `book.py` | `PolicySnapshot` (the text as read) and `PolicyBook` (the rules for one call) |
| `loader.py` | Reads the policies the rule file names through `PolicyReader`. One that cannot be read is left out |
| `files.py` | Loads `deskagent/config/policy_rules.json`. Errors have a fixed message |
| `seed.py` | Builds the rule file from policy text. Pure. `scripts/seed_policy_rules.py` does the file work |

## Why a rule is blocked

| Reason | When |
|---|---|
| `not_in_force` | No start date, the policy takes effect after the call, or a newer policy in its family has replaced it |
| `section_changed` | The section, or the header of any policy in the family, no longer matches its hash, or the policy gained or lost a section |
| `header_unreadable` | A policy in the family has no single readable effective date |
| `policy_unavailable` | A policy in the family could not be read, or has a repeated section number |
| `unknown_rule` | No rule has that ID |

The whole family is checked, because an unreadable or changed sibling could hide a newer policy.

## When a policy changes

1. Run `uv run python scripts/seed_policy_rules.py`.
2. Read the changed quotes in `git diff deskagent/config/policy_rules.json`.
3. Fix any rule whose logic depended on the old words, then commit the file with the code.

The app reads policy text once at boot, so restart it after the service's text changes. That read is not yet attributed to a call, because the gateway only hands out per-call ports. A call-less reference reader is planned.

## Adding a rule

You don't. The script makes one rule for every section of the newest policy in each family, and you use its ID, which is the policy's short name and the section, such as `triage.3`. A rule added by hand would be lost on the next run.
