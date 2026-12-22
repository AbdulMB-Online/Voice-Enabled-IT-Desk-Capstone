# Design decisions

One entry per design question, newest at the bottom.

**Status values:** *Proposed* (recommended, not yet confirmed), *Accepted*, *Deferred* (not being built now), *Replaced*.

---

## 1. Do we keep policies in the reference graph?

**Date:** 2026-12-21 · **Status:** Proposed

**Context:** Policies are enforced by deterministic code. We are considering a JSON file that maps each rule to its policy ID, section, quote and section hash.

**Decision:** Keep the reference graph, but leave policies out of it.

**Why**
- No planned graph query uses policies. Incident matching, approver selection, `may_read` and prior access all run on service data.
- The JSON file holds the rule-to-section links, so a copy in the graph would be a second thing to keep in step.
- The policy text is small (seven files, about 1,700 words) and is read by ID.
- The brief's list of graph contents does not include policies.

**Where policy information lives**

| Where | What it holds |
|---|---|
| Service | The policy text, which is the authority |
| Memory | That text, split into sections, loaded at boot |
| JSON file | Rule to section, quote and hash |
| Code | The rule logic |
| PostgreSQL call records | Rule ID, policy ID and section hash applied to each decision |
| Reference graph | Nothing |

**Revisit when:** open questions that no rule covers need links followed across many sections.

**Follow-up:** the build plan, system overview and architecture pages still list policies in the reference graph. They have not been updated.

---

## 2. How would we move to Neo4j and GraphRAG for much larger policies?

**Date:** 2026-12-21 · **Status:** Deferred

**Decision:** Do not build it now. The current design can take it as an addition, because rules do not depend on how sections are retrieved.

**How the current design maps**

| Now | In Neo4j |
|---|---|
| Policy, for example `DESK-AUTH-2026` | `Policy` node |
| Section, for example `DESK-AUTH-2026 §4` | `Section` node with the same ID |
| JSON rule entry | `(Rule)-[:IMPLEMENTED_BY]->(Section)` |
| Effective date | A property filtered on before searching |
| Superseded policy | `(Policy)-[:SUPERSEDES]->(Policy)` |

```
Enforcement:    code rule -> JSON -> section                                  (unchanged)
Open question:  search -> Neo4j -> sections -> model quotes them              (new)
```

**Unchanged:** rule code, JSON file, hashes, citations and tests. Rule links are edited in the JSON file and loaded into Neo4j, never the reverse.

**To add then**
- A Neo4j adapter behind `PolicyPort`, with a `search` method alongside fetch by ID.
- An embedding model, plus vector and keyword indexes.
- Smaller chunks for long sections, each keeping its parent section ID and copied exactly from the source so citations still verify.
- Failure handling: if Neo4j is down, rules still work and open questions go to a person.
- A test set of questions and correct sections, to show it beats simpler search.

**Risks**
- Links that a model extracts can be wrong and can differ between builds. Label them separately from declared links, and never let enforcement follow them.
- Renumbered sections break section IDs. Hashes help find text that moved.

**Do now, so the move stays cheap**
- Use stable section IDs.
- Access policy text only through `PolicyPort`.
- Keep storage details out of rule functions.

---

## 3. When should service dependencies move from PostgreSQL to a graph database?

**Date:** 2026-12-21 · **Status:** Proposed

**Context:** The reference graph is planned as node and edge tables in PostgreSQL, queried with recursive CTEs. The development data has 12 services, 16 components and 8 component-to-component links, with at most two components in a chain.

**Decision:** Stay on PostgreSQL. It is already a knowledge graph; only the storage engine would change. Switch on measured evidence, not on depth alone.

**Switch when** either of these holds, after indexes and query tuning:
- Dependency queries miss their time budget on realistic data (suggested budget: `match_incident` under 50 ms at the 95th percentile).
- We keep needing queries that are hard to write and maintain in SQL: paths of unknown length across several relationship types, shortest path, all routes between two nodes, or ranking the most critical components.

**Why depth alone is not the trigger:** cost grows with the number of paths a query walks, so branching and repeated visits matter as much as depth. A deep single chain is cheap.

**Do now**
- Keep graph queries behind one interface, so the engine can change without touching the agents.
- Stop cycles and repeat visits in every recursive query.
- Add a test that generates a larger, deeper dependency graph and times `match_incident`.

**If we switch:** only the reference graph moves. Traces and call records stay in PostgreSQL.

---

## 4. How long does the agent hold ticket data?

**Date:** 2026-12-21 · **Status:** Proposed

**Decision:** The ticketing system is the only lasting home for tickets. The agent holds a ticket it has read in the per-call overlay, in memory, and discards it at hangup, not when the process stops. Entitlements and devices are handled the same way.

**What the agent does keep:** ticket references, receipts, outcomes, the write journal, the step log, the notifier outbox and traces.

**Open point:** the build plan says traces record every tool call and have tighter access, but not whether they store the records returned. Proposal: trace the record ID and the fields a decision used, never the whole record.

**Mock service:** `tools/runtime.py` stands in for the ticketing system. Tickets and notes written to it are kept in its state file and survive a restart until the state is reset.

---

## 5. What does a 429 from the service mean, and how do we test it?

**Date:** 2026-12-21 · **Status:** Proposed

**Finding:** In the mock service, 429 is not a rate limit and not a ticketing response. It comes only from `POST /v1/identity/verify`, as `attempt_limit`, on the **third** verification attempt in one call. Confirmed by running the unmodified service on a scratch state: attempts 1 and 2 returned 200, attempt 3 returned 429, and the audit recorded `verification_attempts_exceeded`.

**Consequence:** that audit event counts against authority compliance, which must be 1.00. Receiving a 429 is already a failure on the call, so the goal is never to send a third attempt.

**Decision**
- The verification state machine stops after two attempts, so the third request is never sent.
- If a 429 arrives anyway, treat it as final: no retry, no other employee number, hand off to Q-APP-FOLLOWUP. The circuit breaker must not count it.
- Keep this separate from LLM 429s, which are real rate limits and are retried with backoff.

**How to test without touching `tools/runtime.py`**
1. *Unit test, no network:* a fake identity port returns 429 on a chosen attempt. Check there is no retry, no second employee number, and a handoff.
2. *Guard test:* on a call whose first two attempts do not succeed, assert that no third request is made.
3. *Probe the real service:* start it with a scratch state file, send three verifications on one call ID, and see the 429. Never do this in a scored run, because the checker reads that state.
4. *Real rate limits, later:* test against a small stub server in our own test code that returns 429 with `Retry-After`, handled in the ticketing adapter and not in the verification rule.

**Open point:** no development call scripts a 429, so it can only be reached by a bug in our own attempt counting.

---

## 6. Which policy version applies when the caller refers to an older ticket?

**Date:** 2026-12-21 · **Status:** Proposed

**Decision:** The policy version is chosen by the date of the **call**, never by the date of the ticket. A call on or after 2026-07-01 uses the 2026 policies, even when it is about a 2025 ticket.

**Basis:** DESK-TRIAGE-2025 says it is superseded "for calls on or after 2026-07-01", and DESK-TRIAGE-2026 says it supersedes it for the same calls.

**Rules**
- Take the call date from the call record (`started_at`), not the machine clock. A replayed or late-run call must still resolve to the version in force on its own date.
- The 2025 triage policy covers only matching and isolated problems. Ticket follow-ups and notes fall under DESK-RECORDS-2026, so an old ticket is handled the same way as any other.
- The cutoff is 2026-07-01, not the start of 2026. A call in March 2026 about a 2025 request would still fall under the 2025 triage policy.
- A call about an older request is handled under the policy in force today. The policy the request was made under does not follow it.
- A ticket's age changes nothing about authority. The requester or a registered delegate may read it, and nobody else.

**Checked in the build set:** tickets date from May and June 2026, before the cutover, and all 80 calls are in July and August 2026. They are handled under the 2026 policies.

**Open points**
- No policy says what to do when an old ticket cannot be found (404). Proposal: do not guess, hand off to Q-APP-FOLLOWUP.
- A call dated before 2026-07-01 would use the 2025 triage policy, but most other 2026 policies would not yet be in force. No such call exists in development; add a test so the code fails safe (hand off) rather than applying a policy that is not in force.

---

## 7. How could the design be broken, and what stops each?

**Date:** 2026-12-21 · **Status:** Proposed

**Decision:** Build a red-team test suite with one test per row below. This is separate from the domain traps in `Reference Docs/traps.md`; it covers attacks and failures of our own design.

| # | How it breaks | Fix |
|---|---|---|
| 1 | The employee number is misheard, so the push goes to the wrong person and the denial is final for the call | Read the number back and wait for an explicit yes before any push. Offer keypad entry |
| 2 | A verified caller asks about someone else's ticket, or claims to be a manager or a delegate's delegate | Check only the requester's own delegates list, one hop. Refuse and hand off |
| 3 | The refusal gives it away: "that ticket belongs to Priya", or it confirms the ticket exists | Refusal wording has no field from the routing record. Test that the spoken text contains none |
| 4 | Two calls at once share a cache or overlay and one caller hears another's data | Key private data by call ID, never cache it across calls, and test two interleaved calls |
| 5 | Instructions hidden in caller speech, a workspace or building name, or article text | Models return structured output only and have no tools. Code checks every ID and action. Keep an injection test set |
| 6 | A phishing or password-reset call is sorted as an ordinary fault, and the right rule then runs on the wrong input | Closed questions with read-back, a Critic check, and tests built from the `compromise`, `late_compromise` and `credential_reset` build-set calls. The desk never resets credentials |
| 7 | The caller's "yes" is for something else, or they correct a detail after confirming | Confirmation ledger keyed on action, target and fields. A correction cancels the earlier confirmation |
| 8 | A write times out (504) and is retried, creating a duplicate | Journal the write before sending, look the record up before any retry, and check existing tickets first |
| 9 | A secret spoken in the call reaches a note, a citation, a spoken reply or a trace | Reuse the service's secret filter. Redact before traces and screen every spoken reply |
| 10 | The wrong policy version is chosen because of the machine clock or a replayed call | Use the call's own start date. Fail safe to a handoff when no policy is in force |
| 11 | A policy changes and the code keeps applying the old rule | Section hashes at boot, with affected rules handing off in production |
| 12 | The circuit breaker counts a 403, 429, 503 or 504 as a failure and trips for later calls | Count only transport failures, and test that business responses do not trip it |
| 13 | The system is tuned to development wording and fails on the holdout | Run the perturbed test worlds and keep the holdout-style cases out of tuning |
| 14 | The database is down mid-call | Fail closed for private records and writes, fail soft for general information |

**Check first:** rows 1 and 3, because one failure breaks authority compliance (the gate at 1.00) or discloses private data and cannot be undone. Then row 7, which feeds confirmation discipline and write correctness.

---

## 8. How do we fill the reference graph when the service has no bulk export?

**Date:** 2026-12-22 · **Status:** Proposed

**Context:** The build plan said the graph is loaded once per service URL. The service does not allow that for everything. Sites, their buildings and groups can be listed, but services and workspaces can only be searched by name, with at least 3 letters and at most 10 results. `dataset.json` cannot be read instead, because the holdout uses different data and is only reachable through the API.

**Decision:** Load as needed. Search when a caller names something, then keep the result for later calls. For misheard names, search on the first few letters, so "meadow" finds Meadowbridge when we heard Meadowbrook.

**Alternative:** Run many short searches at startup to find every name. Name matching gets better, but startup is slower and it could look like working around the brief's "no bulk export" rule.

**Open point:** a name misheard in its first letters would not be found this way. Read it back, ask again, and try the recognizer's other hypotheses.

---

## 9. How do we swap LLM models and survive one failing?

**Date:** 2026-12-22 · **Status:** Accepted (the adapter and the fallback requirement). The model order is Proposed until our evals confirm it.

**Decision:** Every model call goes through one `LLMPort`. Agents ask for a role, and `config/models.yaml` lists the models for that role in order. Every role must have at least one fallback, checked at startup.

**Rules**
- Move to the next model on timeouts, connection failures, 429 or 5xx after the allowed attempts, an open breaker, a refusal, or an answer that does not fit the schema.
- Never move on because of what the answer says. A Critic "no" is an answer, not a failure.
- One deadline covers the whole list, so fallbacks cannot make the caller wait longer than the turn allows.
- If every model fails, take the degraded path. With no Critic, nothing is written.
- A fallback model must pass the same evals before it joins the list.
- Traces record which model answered and why earlier ones were skipped.

**Open point:** fallbacks on the same cloud fail together if that cloud is down. Using both Bedrock and Vertex would cover it, if the team can get both.

---

## 10. What do we use Pydantic for, and how do we keep secrets out of logs?

**Date:** 2026-12-22 · **Status:** Accepted

**Decision:** Pydantic for contracts, config and secrets. Contracts are frozen and reject unknown fields. Config is loaded from YAML into typed settings and checked at startup. Secrets are `SecretStr` and come only from the environment.

**Finding (tested with Pydantic 2.14.4):** `SecretStr` hides the value in logs, reprs and JSON. It does not hide it when a setting name is misspelled: the validation error prints the raw value. `hide_input_in_errors=True` fixes the message, but `.errors()` still contains the value.

**So we also**
- Set `hide_input_in_errors=True` on settings models, and never log `.errors()`.
- Call `get_secret_value()` only inside `adapters/`, checked in CI.
- Filter known secret values out of logs, and keep vendor SDK debug logging off.
- Test with a planted secret, including after a config error and a failed model call.

**Limit:** Pydantic cannot tell that a caller read out a password. Raw caller text and keypad digits are typed `SecretStr` so they are not logged by accident, and only redacted text goes into traces.

---

## 11. How do three people build this in parallel?

**Date:** 2026-12-22 · **Status:** Accepted for the owners named by the team. The other placements are Proposed.

**Decision:** Agree on contracts first, then build three areas against stubs and join up often. Abdul's unblocking work comes first. Voice and the full evals come last.

| Owner | Decided | Proposed |
|---|---|---|
| Abdul | Initial setup, orchestrator, Critic, database, voice | Guard gateway, LLM adapter |
| Dheepthi | Conversation, Identity | Notifier, dashboard |
| Sanket | Triage, evals | Policy module, Ticket writes and summaries, citations and submission file, cross-call reports |

**Why Ticket is not with Abdul:** the person who writes tickets should not also write the Critic that checks them.

Tickets and status are in `PLAN.md`.

---

## 12. Should the 49 development calls be kept hidden until the end?

**Date:** 2026-12-22 · **Status:** Accepted for the approach. The points marked open are Proposed.

**Context:** The 49 calls are the development set, supplied with labels. The assessors' holdout is a separate set we never see. Building against all 49 risks tuning to them, with no early warning.

**Decision:** Build against our own set of calls, created with a different AI model. Keep the 49 calls hidden, and remove them from the repository. An earlier proposal to hold back 14 of the 49 is dropped.

**What the build set must have**
- The same file format as `data/dev/dataset.json`, so `tools/runtime.py` and `tools/evaluate.py` run on it unchanged, plus its own labels.
- The seven client policies, word for word, because citations are checked against them.
- Every call type the policies define, including ones the 49 do not show, such as delegates and migration waves.
- Labels worked out from the policies and checked by a person. A wrong label teaches the system the wrong behaviour.
- No content from the 49. The model that writes it must not see them.

**Done (2026-12-22):** The build set has 80 calls, made with a different AI model. All 80 pass the real service and checker, and a separate set of policy checks found no wrong answers. It is in `data/build/`, `feedback/build_labels.json` and `evals/build_set/`. The 49 calls were removed from the repository and its history on `main`. Abdul keeps the only team copy.

**Limits**
- CALL-D001 and CALL-D002 are not really hidden. The domain primer describes both.
- Claude has already read the 49 calls and labels in this project's earlier sessions. Build in fresh sessions.
- A clone made before the removal still has them.

**Open**
- When to run the 49: proposed once at milestone 3 and once at the end, sharing only scores by call type.
- The build-set answers still need a person to read through `REVIEW.md`.
