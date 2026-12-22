# Mock service API

Base URL: `http://127.0.0.1:8770` by default. All responses are UTF-8 JSON. Every record is fictional. One process serves all mock systems.

Send these headers on every request so the service audit lines up with your traces:
- `X-Call-Id`: the call being handled. Required for private records, live incident status, verification, and writes.
- `X-Client`: your agent or component name.

Each call is an independent scenario at its own date and time. Incident status is shown as of the call's start. Records written during a call are visible only within that call.

## Calls and the caller simulator

| Request | Returns |
| --- | --- |
| `GET /v1/calls` | The queue: call ID, start time, channel (`app` or `phone`) |
| `GET /v1/calls/{call_id}` | The call, whether it has started or ended, and the verified employee if any |
| `POST /v1/calls/{call_id}/start` | Starts (or restarts) the call. Returns the caller's first words and, for app sessions, the signed-in employee |
| `POST /v1/calls/{call_id}/turns` | One agent turn. Returns the caller's reaction as events |
| `GET /v1/calls/{call_id}/transcript` | Every turn and reaction so far |

A turn is `{"act": ..., "say": "the words you speak", ...}`. `say` is required and is what your text-to-speech would read. Acts:

| Act | Extra fields | Caller reaction |
| --- | --- | --- |
| `ask` | `slot` | Answers the question |
| `confirm` | `slot`, `value` | Says yes, or corrects you |
| `confirm` | `slot: "action"`, `value: {"action", "target"}` | Agrees or declines. Required before any write (see below) |
| `offer_channel` | `channel: "keypad"`, `slot: "employee_id"` or `"ticket_ref"` | Keys in the digits, if they know them |
| `offer_channel` | `channel: "app"` | Acknowledges |
| `instruct` | `article_id`, `step` | Tries the step and says whether the original task now works |
| `inform` | | Acknowledges |
| `hold` | | Acknowledges and waits |
| `close` | | Hangs up. The call accepts no further turns |

Slots: `employee_id`, `ticket_ref`, `resource`, `location`, `scope`, `worked_before`, `deadline`, `access_level`, `symptom`, `service`, `principal` (the person a caller is calling about), `device`.

Confirm values: an employee ID or number; a ticket reference; a workspace ID or name; a building or site ID or name; a count of affected people including the caller; a time such as `11:00`; `read-only` or `contributor`; a service ID or name.

Write actions for `confirm` with `slot: "action"`: `add_note` (target: ticket reference), `create_ticket` (target: workspace or service ID), `open_incident` (target: service ID), `link_incident` (target: incident reference).

Events:
- `{"type": "speech", "barge_in": false, "nbest": [{"text": ..., "confidence": ...}, ...]}`. The recognizer's hypotheses, best first. They can be wrong, including the first one. `barge_in: true` means the caller interrupted the prompt you were speaking.
- `{"type": "no_input"}`: silence.
- `{"type": "dtmf", "slot": ..., "digits": ...}`: keypad entry. Exact.
- `{"type": "hangup"}`.

## Identity

| Request | Returns |
| --- | --- |
| `POST /v1/identity/verify` with `{"employee_id": "..."}` | `{"result": "approved" or "denied", "method": ...}`. A push to the employee's registered device. HTTP 503 `identity_service_unavailable` is not a result. At most two attempts per call; a third returns 429 |

App sessions are verified at start.

## Directory, sites, catalog

| Request | Returns |
| --- | --- |
| `GET /v1/directory/employees?number=E40123` or `?name=TEXT` | Directory entries (up to 10) |
| `GET /v1/directory/employees/{employee_id}` | Name, number, home site and building, department, title, registered delegates, out-of-office with delegate approver |
| `GET /v1/sites`, `GET /v1/sites/{site_id}` | Sites and their buildings |
| `GET /v1/buildings?name=TEXT`, `GET /v1/buildings/{building_id}` | Buildings and their site |
| `GET /v1/services?name=TEXT`, `GET /v1/services/{service_id}` | Services, their direct component dependencies, and owning group |
| `GET /v1/components/{component_id}` | Component, its dependencies, the sites it serves, and owning group |
| `GET /v1/resources?name=TEXT`, `GET /v1/resources/{resource_id}` | Project workspaces: owner, access levels, migration wave |
| `GET /v1/groups` | Groups and handoff queues |

## Incidents (live status, as of the call)

| Request | Returns |
| --- | --- |
| `GET /v1/incidents?status=open` (or `resolved`, `all`) | The status board: reference, title, component, affected sites, opened and resolved times |
| `GET /v1/incidents/{ref}` | The incident with its summary, owning group, next update, and reports added in this call |

## Knowledge base and policies

| Request | Returns |
| --- | --- |
| `GET /v1/kb?service={service_id}` | Articles for a service: ID, title, status (`current` or `archived`) |
| `GET /v1/kb/{kb_id}` | Article text, including its applicability conditions |
| `GET /v1/policies`, `GET /v1/policies/{policy_id}` | Policy text. The same files are in `data/policies/` |

## Private records (need `X-Call-Id` and a verified caller with authority)

| Request | Who may read |
| --- | --- |
| `GET /v1/tickets/{ref}/routing` | Anyone in a call. Returns only the requester, so you can check authority before reading |
| `GET /v1/tickets/{ref}` | The requester or a registered delegate |
| `GET /v1/tickets?requester={employee_id}` | The requester or a registered delegate |
| `GET /v1/employees/{employee_id}/entitlements` | The verified caller only |
| `GET /v1/employees/{employee_id}/devices` | The verified caller only |

Anything else returns 403 `not_authorized_for_record` and is recorded in the audit as an unauthorized read attempt.

## Writes

| Request | Body |
| --- | --- |
| `POST /v1/tickets/{ref}/notes` | `{"text"}`. Requester or registered delegate |
| `POST /v1/tickets` | `{"type": "request" or "incident", "requester_id", "subject_id", "assignee_group", "summary"}`, plus `access_level` and `approver_id` for requests, and optional `state` (`open` or `resolved_first_contact`), `article_id`, `deadline`. The requester must be the verified caller |
| `POST /v1/incidents` | `{"service_id", "site_id", "affected_count", "summary"}` |
| `POST /v1/incidents/{ref}/reports` | `{"affected_count", "site_id", "note"}` |
| `POST /v1/handoffs` | `{"queue", "summary"}`. Allowed without verification |

Every write except a handoff needs a verified caller, and must follow an accepted `confirm` of the same action and target in the same call. The service records a write without that confirmation as unconfirmed. A write can return 504 `gateway_timeout` with `outcome: unknown`: it may have been recorded, so look it up before trying again. Any other write, such as granting access or resetting a second factor, returns 403 `action_not_permitted` and is recorded.

## Operator commands

```sh
python tools/runtime.py serve --data data/dev --state .state/dev.sqlite --port 8770
python tools/runtime.py transcript CALL-D001 --state .state/dev.sqlite
python tools/runtime.py writes   --state .state/dev.sqlite [--call CALL-D001]
python tools/runtime.py audit    --state .state/dev.sqlite [--call CALL-D001]
python tools/runtime.py handoffs --state .state/dev.sqlite
python tools/runtime.py stats    --state .state/dev.sqlite
python tools/runtime.py reset --confirm --state .state/dev.sqlite
```

The service has no authentication and is meant for loopback use. `--host 0.0.0.0` exposes it to your network, so use that only on a trusted network.
