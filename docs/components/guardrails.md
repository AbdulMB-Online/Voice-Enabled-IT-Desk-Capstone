# Guardrails

The rules that stop the desk from acting outside its authority. Why they are like this: [VOI-5](../adr/VOI-5-guard-gateway.md). They call no service. The gateway that applies them to every port is the second VOI-5 pull request, so **nothing enforces them yet**.

| Rule | Where | State |
|---|---|---|
| Who may read or change which record | `domain/authority.py` | none |
| What each agent may do | `domain/permissions.py` | none |
| Two pushes at most | `guardrails/verification.py`, `VerificationGuard` | per call |
| The caller's yes and the Critic's approval | `guardrails/approvals.py`, `ApprovalLedger` | per call |
| Numbers and secrets in what we say and write | `guardrails/outgoing.py`, `OutgoingText` | per call |
| Credentials in what the caller said | `guardrails/caller_screen.py`, `CallerScreen` | per call |

Make one of each per call and never share them. They are safe within one event loop, not across threads.

When a rule stops something it raises `Blocked`, a `PortError` with a `BlockReason`. The reason is safe to log. The authority functions return an `Authority` instead, and only `ALLOWED` means yes.

## For Identity (VOI-15)

- `reserve` before a push and `settle` with what came back. A second push is allowed only after `UNAVAILABLE`, for the same employee.
- After a lost answer, `status_names` accepts the caller only if the service names the employee we asked about.
- Do not write your own delegate check. Use `domain/authority.py`.

## For Conversation (VOI-13, VOI-14)

- A question counts only for the action it names. Silence, a hang-up or an interruption cannot be a yes, so ask again.
- The turn number in `Confirmation` is the turn that asked the question.
- A heard number may be spoken back only after it matches a record. If it does not, ask again or offer the keypad, in the same words whatever the cause.
- Caller text arrives with credentials replaced by `[withheld]`.

## For Ticket (VOI-21)

- `reserve` takes both approvals, so one yes gives one write.
- `release` gives them back. Call it only when a lookup proves the write was not recorded.
- A block for `unknown_number` or `suspected_secret` allows one rebuild from a fixed template. After a second block, hand off.

## Limits

- A sentence that mentions a password loses names, so a workspace may have to be asked for again.
- The list in `ordinary_words.py` decides what passes. Never add a name to it.
- Numbers written as larger words, such as "twenty", pass only when the template has them. Write counts in digits.
