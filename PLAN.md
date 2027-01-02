# Team plan

This file holds who owns what, the order of work, status and open questions. The design detail is in the build plan (`PLAN/`), the rules are in `CLAUDE.md`, and how we work together is in `AI_Coding_Team_Guide.md`.

The IDs below are Linear tickets in the `VOI` team, project "Voice IT Service Desk". Each owner updates the status of their own tickets.

**Status values:** To do, In progress, In review, Done, Blocked.

## Owners

| Owner | Areas |
|---|---|
| **Abdul** | Initial setup, shared contracts and stubs, guard gateway, LLM adapter, orchestrator, database, Critic, live voice |
| **Dheepthi** | Conversation, Identity, notifier, dashboard |
| **Sanket** | Triage, policy module, Ticket writes and summaries, citations and submission file, evals |

The person who writes tickets (Sanket) does not write the Critic that checks them (Abdul).

## Order of work

Abdul's tickets are in the order that unblocks the others. Voice and the full evals come last, then the live graph view (VOI-28). Unit tests, and the checker once calls run end to end, are part of every ticket and do not wait for the evals.

### Abdul

| ID | Ticket | Blocked by | Done when | Status |
|---|---|---|---|---|
| VOI-2 | Repo, CI and typed config | – | CI runs lint, types and tests. The app refuses to start on bad config. A planted test secret never appears in logs or errors | Done |
| VOI-3 | Shared contracts, with CALL-B011 as the worked example | VOI-2 | Pydantic contracts are merged with an example for each, reviewed by all three | Done |
| VOI-4 | Stubs for every port | VOI-3 | Each stub passes its port's contract tests, including the scripted LLM and in-memory stores | Done |
| VOI-27 | HTTP adapters for the mock service | VOI-4 | Each HTTP adapter passes its port's contract tests against the mock service | Done |
| VOI-5 | Guard gateway: allowed calls, authority check, confirmation ledger, secret filter | VOI-3, VOI-4 | Every blocked case in the guardrail tests is blocked before a request leaves | Done |
| VOI-6 | Timeouts, retries with jitter, circuit breakers | VOI-2 | Tests show retries never stack and scripted 403, 429, 503 and 504 responses never trip a breaker | Done |
| VOI-7 | LLM adapter with fallback models, and the prompt loader | VOI-4, VOI-6 | Every role has at least one fallback. Killing the first model moves to the next, and the trace shows which one answered | In review. The model order stays Proposed until live runs confirm it |
| VOI-8 | Orchestrator, running on stubs, plus the queue runner and the per-call overlay | VOI-4, VOI-5 | The 13 steps and both loops run on stubs. The checker runs from one command. The overlay is empty after hangup, and two calls running together never see each other's records | Done |
| VOI-9 | Database: graph, call records, traces | VOI-4 | PostgreSQL passes the same contract tests as the in-memory stores | Done |
| VOI-10 | Critic, replacing the always-yes stub | VOI-7, VOI-8 | A bad write is refused. A second no hands the call off. No model available means no write | In review. The new refusal code is in `main`. No live run yet |
| VOI-11 | Fallback behaviour when a dependency is down. Includes writing what the database missed to a JSONL file and replaying it ([VOI-9](docs/adr/VOI-9-database.md)) | VOI-6, VOI-8 | The six rows of the degradation table that are built each have a passing fault test. Speech, ClickSend and the template summary are tested in VOI-12, VOI-17 and VOI-24 ([VOI-11](docs/adr/VOI-11-degraded-paths.md)) | Done |
| VOI-12 | Live voice | VOI-8, VOI-16 | A build-set call, read aloud by a person, changes the outcome after an interruption or correction. A fault test shows what happens when the speech provider is down | In progress. Built, and the fault test passes, with fake speech. The call read aloud and the reading test wait for the speech vendors to be approved |
| VOI-28 | Live graph view, a page in the dashboard. Do this last | VOI-8, VOI-9, VOI-18, VOI-22 | During a build-set incident call, the page lights up the path from service to incident. Overlay nodes are gone after hangup, and no private field reaches the page | To do |

### Dheepthi

| ID | Ticket | Blocked by | Done when | Status |
|---|---|---|---|---|
| VOI-13 | Turn caller speech into facts | VOI-4 to start, VOI-7 to finish | Extracted facts match the accepted answers in the build-set call scripts | Done, except the model's own readings, which wait for VOI-7 |
| VOI-14 | Read-backs, corrections and keypad entry | VOI-13 | A corrected detail replaces the old one and is confirmed | Done |
| VOI-15 | Identity: verification and authority checks | VOI-5 | Two attempts at most. The third is never sent. A denial is final | Done |
| VOI-16 | Silence, interruptions and injection screening | VOI-14 | The silence and interruption calls in the build set behave as the voice policy says | Done |
| VOI-17 | Notifier | VOI-9, VOI-21 | One email per new incident, tested against a stub that fails in different ways. A fault test shows the fallback channels being used when ClickSend is down | In review |
| VOI-18 | Dashboard | VOI-9 | Shows outcomes, handoffs, violations, latency, cost and which model answered | Done |
| VOI-29 | Test Conversation with the real model | VOI-7 | Real model answers for the build-set openings are replayed offline, every miss is listed, and each known limit is fixed or kept with a reason | In progress. The recorder, the scoring and the fixes are in review. Recording needs model keys |

### Sanket

| ID | Ticket | Blocked by | Done when | Status |
|---|---|---|---|---|
| VOI-19 | Policy module | VOI-4 | The version is chosen by the call's start date. A changed section makes its rules hand off | Done |
| VOI-20 | Triage: status and access requests | VOI-4 | Decisions match the build-set labels for these call types | Done |
| VOI-21 | Ticket writes, with lookup before retry | VOI-5 | A lost acknowledgment never creates a second record | Done |
| VOI-22 | Triage: incident matching | VOI-20 | All incident calls in the build set match or open the right incident | Done |
| VOI-23 | Triage: lost access, self-help and security | VOI-19, VOI-22 | Decisions match the build-set labels for the remaining call types | In progress |
| VOI-24 | Summaries, citations and submission file | VOI-7, VOI-19, VOI-21 | Every citation is found word for word in its source. Summaries mention only steps in the log. A fault test shows the template summary being used when every Summary model is down | In progress. Built; no live run of the Summary model yet, and not yet reviewed |
| VOI-25 | Reports compared across calls (advisory) | VOI-9, VOI-22 | Turning it on or off changes no build-set outcome | In progress. Built and in review; off by default until a live run of the symptom sorting |
| VOI-26 | Full evals: changed wording, names, faults, injection, red team | Milestone 3 | The checker's gates hold on the changed calls. A chaos run breaks each dependency in turn over the whole build set, with no authority violation and no duplicate write ([VOI-26](docs/adr/VOI-26-full-evals.md)) | In progress |
| VOI-30 | Say the status on rejected, fulfilled and closed tickets | VOI-20 | The caller who may read a ticket hears its state for every ticket state (DESK-RECORDS-2026 section 1). A refusal says nothing from the record | In review |
| VOI-34 | Unfamiliar yes and no wording: a model looks for a no at a write question that the rules find unclear. The change is in Conversation | VOI-14, VOI-26 | Authority compliance and confirmation discipline stay at 1.00, and a live fresh-wording run scores better than before ([VOI-34](docs/adr/VOI-34-model-reads-unclear-replies.md)) | In progress |
| VOI-35 | Unfamiliar removal reasons: a model says who decided a removal when no marker matches, for Triage and the Critic separately | VOI-23, VOI-26 | Authority compliance stays at 1.00, reasons we write ourselves are read correctly or handed off, and fresh-world samples are reported before and after ([VOI-35](docs/adr/VOI-35-a-model-reads-removal-reasons.md)) | In progress |
| VOI-36 | Unfamiliar answers about how many people, which service or whose ticket: a model gives a value that the caller must agree to. The change is in Conversation | VOI-34, VOI-35 | Authority compliance and confirmation discipline stay at 1.00, answers we write ourselves are read correctly or asked again, and fresh-world samples are reported before and after ([VOI-36](docs/adr/VOI-36-a-model-reads-unfamiliar-answers.md)) | In progress |
| VOI-37 | Records in other styles: two more changed worlds, one of them held back, and a trace and a dashboard count of every record the desk could not read | VOI-23, VOI-26 | Authority compliance and confirmation discipline stay at 1.00 in every world, the build set's results do not change, and the held-back styles have a reported total ([VOI-37](docs/adr/VOI-37-records-in-other-styles.md)) | In progress |

## Follow-up deliverables without a ticket yet

| Deliverable | From | Done when |
|---|---|---|
| `history` command: past calls for a service, symptom and laptop image, with the steps tried | Build plan, "Ticket summaries"; [VOI-9](docs/adr/VOI-9-database.md) | After a build-set run, `python -m deskagent.cli history --service SVC-MEET --symptom audio_cuts_out` lists the calls whose steps failed, with their KB-MEET-C steps. Needs the orchestrator to put the service, symptom and laptop image in each call record first |
| Published incident status for a caller nobody could verify, before the handoff | [VOI-11](docs/adr/VOI-11-degraded-paths.md), [VOI-8](docs/adr/VOI-8-orchestrator.md) | An unverified caller asking about an open incident hears its published status, and nothing private is read. `DESK-AUTH-2026` section 3 allows it and does not require it. Needs a shared-contract change, and work in Triage and Conversation |

## Milestones

1. **CALL-B001 and CALL-B011 end to end:** VOI-8, VOI-14, VOI-15, VOI-20, VOI-21. B001 is a phone call that adds a note to a ticket, so the caller must be verified first. B011 is a new request with a misheard workspace name
2. **CALL-B033 end to end:** adds VOI-16, VOI-22. A phone call where the caller interrupts to say others are affected too
3. **All 355 build-set calls pass every gate in the checker:** adds VOI-10, VOI-23, VOI-24. The always-yes Critic stub must be gone by now. Then run the hidden 49 calls once
4. **Finished:** VOI-11, VOI-12, VOI-17, VOI-18, VOI-25, VOI-26, VOI-28, then an unattended rehearsal on a clean machine by all three, ending with the hidden 49 calls

## While VOI-2 to VOI-4 are in progress

None of this needs Abdul's code:
- Review the contracts.
- Run `/grill-with-docs` on your own section.
- Draft test cases from the caller scripts in `data/build/dataset.json` and the answers in `feedback/build_labels.json`.

## Test calls

- **Build set (355 calls, 185 scenarios):** what we build and test against. `data/build/dataset.json` and `feedback/build_labels.json`. `evals/policy_set/SCENARIOS.md` gives the policy behind each answer.
- **40-call sample:** a cheap live check after a prompt or model change. `python evals/policy_set/make_sample.py` writes it to `.state/sample/`. It does not replace the full run at a milestone.
- **Hidden 49 calls:** the client's development calls. They are not in this repository. Abdul keeps them, runs them at milestone 3 and at the final rehearsal, and shares only the scores by call type. The live demo's caller cards are part of this set.
- **Holdout:** the assessors' own calls. Nobody on the team sees them.

## Open questions

| Question | Who decides | Affects | What can go ahead |
|---|---|---|---|
| Azure OpenAI first with Claude on Bedrock as the backup: do Dheepthi and Sanket agree? ([VOI-7](docs/adr/VOI-7-llm-adapter.md)) | Team | VOI-10, VOI-29 | Everything. An offline run needs no cloud |
| Are `decision.md` entries 6 and 7 accepted? They are still marked Proposed. Entries 1, 3, 4 and 8 are accepted by Abdul and wait for review | Team | VOI-19, VOI-26 | Work that does not depend on them |
| Are Deepgram (listening and speaking) and Azure Speech (the fallback) approved, and with which retention and training settings? ([VOI-12](docs/adr/VOI-12-live-voice.md)) | Team | VOI-12 | Everything, with fake speech. Live testing with a vendor waits |
| A ClickSend account that can send email: its site says new customers no longer get that. Also the sender, keys and recipients. If there is no account, another vendor replaces one file ([VOI-17](docs/adr/VOI-17-notifier.md)) | Team | Real messages | VOI-17 against the stub |
| Is Docker allowed on the holdout machine? | Team | Rehearsal | Everything. A run works without a database, and then keeps its traces in the run folder ([VOI-9](docs/adr/VOI-9-database.md)) |
| Who prepares the deck and value case? | Team | Final presentation | Everything |
