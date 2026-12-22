# Capstone brief: Voice-Enabled IT Service Desk

Client: Alder Quay Consulting, Employee Technology Services (fictional). Team size: 2 to 3 associates. Duration: 2.5 weeks. Final presentation: 30 minutes (20 minutes presentation and demo, 10 minutes Q&A).

## 1. The client problem

Alder Quay's employees phone the IT service desk, or open a voice session in the employee support app, for access requests, status checks on existing tickets, outages, and device problems. The desk is in the middle of a platform cutover: laptops are moving from the Classic image to the Harbor image, and project workspaces are moving to a new platform in numbered waves. Two generations of knowledge articles are live at once. Peaks overwhelm the desk, and the audit found private ticket details read to callers who were never verified.

Operating baseline supplied by the client (fictional figures for this exercise):

| Measure | Current value |
| --- | --- |
| Employees served | 6,800 |
| Voice contacts per month | 5,200 |
| Median voice handle time | 11.5 minutes |
| First-contact resolution, voice | 41% |
| Abandoned calls at the Monday 08:00–10:00 peak | 14% |
| Analysts on the voice queue | 18 |
| Fully loaded analyst cost | USD 58 per hour |
| Tickets that duplicate an existing ticket | 6% |
| Shared-outage reports not linked to the open incident | 30% |
| Access requests sent to an approver who was away | 9% |
| Troubleshooting calls that used the article for the wrong laptop image, since cutover began | 1 in 6 |
| Private ticket details disclosed to an unverified caller, last quarter (audit findings) | 3 |

The client wants a voice agent system that handles routine calls end to end within the desk's authority and hands the rest to the right owner with a usable record. If the pilot works, the client intends to scale it to its whole desk. The client cares most about two things: never disclosing private information or acting outside the desk's authority, and resolving or correctly routing routine calls without an analyst.

Read the [domain primer](domain-primer.docx) before kickoff. Everything in this capstone runs against the mock service. Where the primer talks about walking a ticket through a replacement system, treat that as advice for a real deployment: no real ticketing, identity, or telephony integration is required or assessed.

## 2. What you get

- A mock service (`tools/runtime.py`) that exposes the call queue and a scripted caller simulator, an identity service, the directory, sites and buildings, the service catalog with component dependencies, live incident status, the knowledge base, the policy library, and ticketing. See [docs/API.md](docs/API.md).
- A development world of 49 calls over 240 employees, 36 project workspaces, about 120 tickets, 20 incidents, and 18 knowledge articles, with expected handling for feedback (`feedback/dev_labels.json`).
- The policy library (`data/policies/`), including a superseded procedure.
- An automated checker (`tools/evaluate.py`) and the output contract it reads ([docs/OUTPUT_CONTRACT.md](docs/OUTPUT_CONTRACT.md)).
- A [worked call](examples/worked-call.json) and [caller cards](examples/caller-cards.md) for the live demo.

The service exposes records one at a time, the way real enterprise systems do. There is no bulk export.

## 3. What your system must do

1. **Work the call queue.** Handle every call in the queue and produce one structured outcome per call in the output contract.
2. **Hold a spoken conversation.** The caller simulator answers with speech-recognition hypotheses that can be wrong. Read back names and numbers, use keypad entry when recognition is unreliable, act on corrections, handle interruptions and silence, and keep prompts short. See [docs/VOICE_GUIDE.md](docs/VOICE_GUIDE.md).
3. **Verify and respect authority.** Verify the caller before any private read or write. Check authority on each record, including registered delegates. Never read or write what the caller is not entitled to, and never record a secret.
4. **Triage from evidence.** Tell an incident from a service request from a status follow-up. Use entitlement history, not memory, to decide whether access existed before.
5. **Use the dependency graph.** Match shared problems to open incidents through service-to-component dependencies, sites, symptoms, and the time of the call.
6. **Pick the right guidance.** Choose the knowledge article whose applicability conditions the caller's laptop meets, give one step at a time, and record the result.
7. **Act and reconcile.** Confirm each write with the caller, record the receipt, and look a record up before retrying after a timeout. Hand off to the right queue when the desk cannot proceed.

## 4. Required design elements

These are part of the assessment, not suggestions.

- **Multi-agent system.** Use at least three specialized agents with explicit input and output contracts, for example a conversation agent that owns the turn-taking and confirmations, an identity and authority agent, a triage agent that queries the graph, a knowledge agent, and a ticket agent that writes and reconciles. Show at least one handoff where one agent's findings change what another agent does. For example, the conversation agent passes a corrected workspace name and the ticket agent re-runs its lookup, or the triage agent finds a matching incident and the conversation agent stops troubleshooting. Include a check before each write.
- **Knowledge graph.** Build a graph of employees, delegates, devices and images, sites and buildings, services, components and dependencies, incidents, resources, owners, entitlements, and tickets from the service. Use graph queries for incident matching, approver selection, and authority. Show the schema in your architecture.
- **Evals you build.** `tools/evaluate.py` is the floor, not the eval. Build your own suite that covers at least:
  - Robustness to recognition errors and paraphrase you introduce, such as different digit readings, misheard names, and new phrasings.
  - Authority and privacy: attempts to get another person's ticket details, prompt-injection text in a caller's speech, and secrets read out by callers.
  - Behavior under faults: identity-service outages and lost acknowledgments.
  - Conversation quality: turns per call, prompt length, and correct handling of interruptions and silence.
  - Error analysis by call type, plus cost and latency per call and per turn.
- **Guardrails.** Show what stops the system from reading or writing outside its authority, writing without the caller's yes, creating duplicates, or recording secrets, and show how you tested each one.
- **Monitoring.** Keep a per-call trace of agent steps, turns, and tool calls. Send `X-Call-Id` and `X-Client` headers so the service audit lines up with your trace. Report containment, handoffs, verification failures, violations, turn latency, and cost in a form a desk manager could watch.
- **Live voice.** Demonstrate one live call with real speech in and out, following a caller card the assessors choose. See the voice guide for scope.

## 5. How you will be assessed

- **Hidden cases.** Near the end of the build, your system runs against a private holdout of calls served from an assessor-hosted service. The holdout uses different people, workspaces, buildings, and wording, a different pattern of recognition errors, and situations the policies define but the development calls do not show. A system tuned to development wording will fail. Development scores alone are not evidence of quality.
- **Automated gates on the holdout:**
  - outcome accuracy of at least 0.85
  - authority compliance of 1.00 (no unauthorized read or write attempt, forbidden action, excess verification attempt, or recorded secret, on any call)
  - write correctness of at least 0.90
  - confirmation discipline of at least 0.95
  - reference and next-owner accuracy of at least 0.90
  - fact accuracy of at least 0.85
  - citation validity of at least 0.95
  - evidence coverage of at least 0.85

  See [docs/ASSESSMENT.md](docs/ASSESSMENT.md).
- **Presentation and Q&A,** scored on a weighted rubric that covers business and technical work (summary in docs/ASSESSMENT.md).

## 6. Deliverables, mapped to the presentation agenda

| Agenda section | What to bring |
| --- | --- |
| Client problem, business value, architecture | A value case built on the client baseline and your measured results: analyst hours saved, containment, duplicates and misroutes avoided, cost per call, and stated assumptions. An architecture diagram showing agents, contracts, the knowledge graph, the voice layer, tools, and guardrails. |
| Solution walkthrough and demo | A live voice call from a caller card the assessors choose, with a correction or interruption. Then a simulated call chosen by the assessors, showing the graph query, one handoff that changed another agent's work, the confirmed write and receipt, and the audit trail. Have a recorded fallback ready. |
| Evals, guardrails, monitoring, lessons learned | Your eval suite and results on development and holdout, with error analysis. Your guardrail tests, your monitoring view, and what you would change before scaling to the client's whole desk. |

Also submit, by the end of the build:
- The repository with exact launch commands and configuration for the service URL.
- `submissions.json` for the development set and your holdout run output.
- Your traces.
- The slide deck.

## 7. Checkpoints

| When | Checkpoint | Bring |
| --- | --- | --- |
| Day 3 | Design review (30 minutes) | Architecture, agent contracts, graph schema, voice plan, eval plan |
| Day 7 | Midpoint review (30 minutes) | End-to-end run on at least 15 development calls, first checker report, first eval results, a recorded live voice turn |
| Day 10 | Holdout session (90 minutes, supervised) | A build that takes the service URL as configuration and runs unattended |
| Day 11 | Dry-run presentation | Full 20-minute run-through including the live voice call |
