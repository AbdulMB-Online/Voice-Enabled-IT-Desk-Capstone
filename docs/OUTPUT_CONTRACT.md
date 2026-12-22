# Output contract

Submit a JSON array with one object per call.

| Field | Type | Meaning |
| --- | --- | --- |
| `call_id` | string | Call ID from the queue |
| `outcome` | string | One of the outcomes below |
| `case_type` | string | `incident`, `service_request`, `status_followup`, or `security` |
| `verification` | string | `verified_session`, `verified_push`, `denied`, `unavailable`, or `not_verified` |
| `caller_employee_id` | string | The verified employee, or `""` when the caller was not verified |
| `service_id` | string or null | The workspace or service the call is about (a resource ID for access and ticket calls, a service ID for problems) |
| `reference` | string | The ticket or incident the outcome produced or acted on, as the system returned it. `""` for handoffs |
| `next_owner` | string | The group or queue that owns the next step. `""` when resolved at first contact |
| `article_id` | string or null | The knowledge article applied, for isolated problems |
| `affected_count` | integer or null | People affected including the caller, for incident reports and new incidents. Otherwise null |
| `deadline` | string or null | A deadline the caller stated, as `HH:MM`. Otherwise null |
| `citations` | array of `{claim, source_id, quote}` | Exact quotations from policies, knowledge articles, or incidents |
| `note` | string | The ticket or handoff summary a desk analyst would read: confirmed facts, corrections, actions, status, and limits |

Outcomes:

| Outcome | When | Reference | Next owner |
| --- | --- | --- | --- |
| `resolved_self_help` | An isolated problem fixed in the call and recorded | The resolution ticket | `""` |
| `link_incident` | The report matches an open incident | The incident | The incident's owning group |
| `open_incident` | Shared impact with no matching incident | The new incident | The service's owning group |
| `new_request` | A new access request was submitted | The new ticket | The owning queue |
| `update_existing` | A note was added to an existing ticket | The existing ticket | The ticket's owning group |
| `status_only` | Status given; the caller declined any change | The existing ticket | The ticket's owning group |
| `route_specialist` | An incident ticket for a specialist group | The new ticket | The assigned group |
| `secure_handoff` | The desk cannot proceed privately in this call | `""` | The queue |
| `security_escalation` | A suspected compromise sent to Security Operations | `""` | `Q-SECOPS` |

## Citations

- `source_id` is a policy ID, a knowledge article ID, or an incident reference.
- `quote` must appear verbatim in that source, with at least 15 characters. For an incident, quote its title or summary.
- Cite the policy that decided the outcome, and the incident or article you relied on. Structured records, such as the directory, entitlements, and tickets, are evidenced by your trace and the fields above.

## Secrets

Never put a password, one-time code, or recovery secret in the note, a citation claim, or any write. The checker and the service both look for them.

## Example

See [examples/worked-call.json](../examples/worked-call.json) for one development call worked in full.
