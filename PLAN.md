# Team plan

This file holds who owns what, the order of work, status and open questions. The design detail is in the build plan (`PLAN/`), the rules are in `CLAUDE.md`, and how we work together is in `AI_Coding_Team_Guide.md`.

The IDs below are placeholders until the Linear tickets exist. Each owner updates the status of their own tickets.

**Status values:** To do, In progress, In review, Done, Blocked.

## Owners

| Owner | Areas |
|---|---|
| **Abdul** | Initial setup, shared contracts and stubs, guard gateway, LLM adapter, orchestrator, database, Critic, live voice |
| **Dheepthi** | Conversation, Identity, notifier, dashboard |
| **Sanket** | Triage, policy module, Ticket writes and summaries, citations and submission file, evals |

The person who writes tickets (Sanket) does not write the Critic that checks them (Abdul).

## Order of work

Abdul's tickets are in the order that unblocks the others. Voice and the full evals come last. Unit tests, and the checker once calls run end to end, are part of every ticket and do not wait for the evals.

### Abdul

| ID | Ticket | Blocked by | Done when | Status |
|---|---|---|---|---|
| A1 | Repo, CI and typed config | – | CI runs lint, types and tests. The app refuses to start on bad config. A planted test secret never appears in logs or errors | To do |
| A2 | Shared contracts, with CALL-B011 as the worked example | A1 | Pydantic contracts are merged with an example for each, reviewed by all three | To do |
| A3 | Stubs for every port | A2 | Each stub passes its port's contract tests, including the scripted LLM and in-memory stores | To do |
| A4 | Guard gateway: allowed calls, authority check, confirmation ledger, secret filter | A2, A3 | Every blocked case in the guardrail tests is blocked before a request leaves | To do |
| A5 | Timeouts, retries with jitter, circuit breakers | A1 | Tests show retries never stack and scripted 403, 429, 503 and 504 responses never trip a breaker | To do |
| A6 | LLM adapter with fallback models, and the prompt loader | A3, A5 | Every role has at least one fallback. Killing the first model moves to the next, and the trace shows which one answered | To do |
| A7 | Orchestrator, running on stubs, plus the queue runner | A3, A4 | The 13 steps and both loops run on stubs. The checker runs from one command | To do |
| A8 | Database: graph, call records, traces | A3 | PostgreSQL passes the same contract tests as the in-memory stores | To do |
| A9 | Critic, replacing the always-yes stub | A6, A7 | A bad write is refused. A second no hands the call off. No model available means no write | To do |
| A10 | Fallback behaviour when a dependency is down | A5, A7 | Every row of the degradation table has a passing fault test | To do |
| A11 | Live voice | A7, D4 | A build-set call, read aloud by a person, changes the outcome after an interruption or correction | To do |

### Dheepthi

| ID | Ticket | Blocked by | Done when | Status |
|---|---|---|---|---|
| D1 | Turn caller speech into facts | A3 to start, A6 to finish | Extracted facts match the accepted answers in the build-set call scripts | To do |
| D2 | Read-backs, corrections and keypad entry | D1 | A corrected detail replaces the old one and is confirmed | To do |
| D3 | Identity: verification and authority checks | A4 | Two attempts at most. The third is never sent. A denial is final | To do |
| D4 | Silence, interruptions and injection screening | D2 | The silence and interruption calls in the build set behave as the voice policy says | To do |
| D5 | Notifier | A8, S3 | One email per new incident, tested against a stub that fails in different ways | To do |
| D6 | Dashboard | A8 | Shows outcomes, handoffs, violations, latency, cost and which model answered | To do |

### Sanket

| ID | Ticket | Blocked by | Done when | Status |
|---|---|---|---|---|
| S1 | Policy module | A3 | The version is chosen by the call's start date. A changed section makes its rules hand off | To do |
| S2 | Triage: status and access requests | A3 | Decisions match the build-set labels for these call types | To do |
| S3 | Ticket writes, with lookup before retry | A4 | A lost acknowledgment never creates a second record | To do |
| S4 | Triage: incident matching | S2 | All incident calls in the build set match or open the right incident | To do |
| S5 | Triage: lost access, self-help and security | S1, S4 | Decisions match the build-set labels for the remaining call types | To do |
| S6 | Summaries, citations and submission file | A6, S1, S3 | Every citation is found word for word in its source. Summaries mention only steps in the log | To do |
| S7 | Reports compared across calls (advisory) | A8, S4 | Turning it on or off changes no build-set outcome | To do |
| S8 | Full evals: changed wording, names, faults, injection, red team | Milestone 3 | The checker's gates hold on the changed calls | To do |

## Milestones

1. **CALL-B001 and CALL-B011 end to end:** A7, D2, S2, S3. B001 adds a note to a ticket. B011 is a new request with a misheard workspace name
2. **CALL-B033 end to end:** adds D3, D4, S4. A phone call where the caller interrupts to say others are affected too
3. **All 80 build-set calls pass every gate in the checker:** adds A9, S5, S6. The always-yes Critic stub must be gone by now. Then run the hidden 49 calls once
4. **Finished:** A10, A11, D5, D6, S7, S8, then an unattended rehearsal on a clean machine by all three, ending with the hidden 49 calls

## While A1 to A3 are in progress

None of this needs Abdul's code:
- Review the contracts.
- Run `/grill-with-docs` on your own section.
- Draft test cases from the caller scripts in `data/build/dataset.json` and the answers in `feedback/build_labels.json`.

## Test calls

- **Build set (80 calls):** what we build and test against. `data/build/dataset.json` and `feedback/build_labels.json`. `evals/build_set/REVIEW.md` explains each expected answer.
- **Hidden 49 calls:** the client's development calls. They are not in this repository. Abdul keeps them, runs them at milestone 3 and at the final rehearsal, and shares only the scores by call type. The live demo's caller cards are part of this set.
- **Holdout:** the assessors' own calls. Nobody on the team sees them.

## Open questions

| Question | Who decides | Affects | What can go ahead |
|---|---|---|---|
| Bedrock, Vertex or both? A fallback on the same cloud does not help if that cloud is down | Team | A6 | Everything. The scripted LLM needs no cloud |
| Load services and workspaces as calls name them, or all at startup? (`decision.md` entry 8) | Team | A8, D1 | A8's tables and D1 on stubs |
| Are `decision.md` entries 1 and 3 to 7 accepted? They are still marked Proposed | Team | S1, A8, D3, S8 | Work that does not depend on them |
| Are Deepgram and ElevenLabs approved? | Team | A11 | Everything except A11 |
| ClickSend sender, keys, test recipients, and when a broadcast is allowed | Team | D5 | D5 against the stub |
| Is Docker allowed on the holdout machine? | Team | A8, rehearsal | Everything, on our own machines |
| Who prepares the deck and value case? | Team | Final presentation | Everything |
