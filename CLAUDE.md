# CLAUDE.md

Project rules for the Voice-Enabled IT Service Desk capstone (Alder Quay, fictional). Read this at the start of every session. Follow it unless the user explicitly says otherwise for a specific task.

## What this project is
A multi-agent voice IT desk system (Python) that works a call queue against a mock service and writes one structured outcome per call. It is scored on hidden holdout calls by `tools/evaluate.py`.

- **Authority compliance must be 1.00.** One unauthorized read or write, forbidden action, third verification attempt or recorded secret on any call fails the gate. Treat this as the top priority above speed and features.
- Other gates: outcome accuracy ≥ 0.85, write correctness ≥ 0.90, confirmation discipline ≥ 0.95, reference and next owner ≥ 0.90, fact accuracy ≥ 0.85, citation validity ≥ 0.95, evidence coverage ≥ 0.85.

**Where the design lives** (read before designing or changing anything):
- `BRIEF.md`, `docs/` (API, output contract, assessment, voice guide), `data/policies/`
- `decision.md`: design questions and their outcomes
- `PLAN.md`: owners, tickets, what blocks what, status and open questions
- `PLAN/`: the build plan and its summary (PDF)
- `AI_Coding_Team_Guide.md`: how the three of us work in parallel
- `docs/adr/`: one file per new decision; `docs/components/`: a short reference per component

## Before you start building a section (always do this first)
A "section" is the part, workstream or feature area a person has been assigned to build.

1. **Prompt the user to run `/grill-with-docs` before any code for that section is written.** Say it plainly, for example: "Before I start on this section, please run `/grill-with-docs` so we can stress-test the design and record decisions."
2. You cannot run that skill yourself (it is user-invoked only), so ask and wait.
3. Do not start building until the user has run it, or has said explicitly to skip it for this section.
4. Ask once per section, at the start. Do not repeat it for every small task inside the same section.

## Working on a team task

**Before editing**
1. Find the ticket in `PLAN.md`. Note its owner, scope and what blocks it. If it belongs to someone else, say so before changing anything.
2. Read the shared contracts, accepted decisions, component notes and tests that apply.
3. Summarize the intended change, who it affects, and any open assumptions.

**While building**
- Stay within the ticket's scope. Use the agreed stubs while a dependency is unfinished.
- Make local choices freely. Write an ADR for a significant design choice.
- **Shared contracts (`contracts/`) change only with agreement from everyone affected.** Raise it early, in its own small PR.
- Treat a Proposed decision as an open question. Keep going on work that doesn't depend on it.
- If code, tests and an accepted decision disagree, report the conflict before changing shared behaviour.

**Decisions.** `decision.md` holds the existing entries. Each new decision gets its own file, `docs/adr/<ticket-id>-<slug>.md`, so three people don't edit one file. Use the ticket ID, not the sequential number that the `/grill-with-docs` skill suggests.

## Test calls: what you may use
- **Build and test against the build set only:** `data/build/dataset.json` and `feedback/build_labels.json` (80 calls, `CALL-B001` to `CALL-B080`).
- **The client's 49 development calls are hidden on purpose.** Files named `data/dev/`, `feedback/dev_labels.json`, `examples/worked-call.json` and `examples/caller-cards.md` are mentioned in the client's documents but are not in this repository. Do not look for them in other folders, other branches or Git history, do not ask for them, and do not recreate them. If you come across them, stop and tell the user.
- Do not tune code or prompts to one call's exact wording, including build-set calls.
- If a build-set answer looks wrong, check it against the policies and raise it. Do not edit the label to make a test pass.

## Hard rules (never break these)
- Verify the caller before any private read or write. At most two verification attempts per call; never send a third. A denied push is final.
- No write without the caller's explicit yes for that exact action and target. A no, or no answer, means no write.
- Never read a ticket unless the verified caller is its requester or a registered delegate. Never confirm or discuss another person's ticket.
- Never record, repeat or ask for passwords, one-time codes or recovery secrets.
- The desk never grants access, approves requests, or resets passwords or second factors.
- After a write timeout (504), look the record up before any retry. Never create a second record for the same report.
- The policy version is chosen by the call's start date, never the machine clock or the ticket date. `DESK-TRIAGE-2025` is superseded and must never be applied.
- **Do not edit the client's kit** unless the user explicitly asks: `tools/runtime.py`, `tools/evaluate.py`, `data/policies/`, `BRIEF.md`, `domain-primer.docx`, and in `docs/` only `API.md`, `ASSESSMENT.md`, `OUTPUT_CONTRACT.md` and `VOICE_GUIDE.md`. Our own files can go elsewhere in `docs/`. Do not change the checker to make a run pass.
- Never commit secrets. API keys and tokens come from environment variables (`.env` is gitignored). Never put real employee data into any outside service.
- Fail closed: if a check, policy or dependency is uncertain for anything private or any write, hand off instead of guessing.

## Development workflow
1. **Grill first** (above).
2. **Test first (TDD).** Red, green, refactor: write a failing test, write the smallest code that passes it, then clean up. Tests are committed with, or before, the code they cover. Turn each policy section a feature depends on into a test before implementing it.
3. **Build in small steps.** One logical change at a time.
4. **Test thoroughly before every commit.** Run the full relevant test suite, the linters and the type checks, and for anything that touches the call flow run the offline harness and `tools/evaluate.py`. Do not commit with failing or skipped tests. Never weaken, delete or skip a test to make it pass. Never bypass hooks (`--no-verify`).
5. **Commit and open a PR with full descriptions** (below).
6. **Peer review.** Someone other than the author reviews every PR before merge.

Claude commits and pushes only when the user asks.

## Code standards (enterprise level)
- Python 3.11+. Type hints everywhere. `mypy --strict` on `domain/`, `guardrails/` and `resilience/`. `ruff` for lint and format.
- **Modular code.** Small functions and modules with one job. Pure decision logic with no I/O in `domain/`. No module-level mutable globals; wire dependencies in one composition root (`bootstrap.py`).
- **Adapter pattern.** Domain and agent code import only ports (`typing.Protocol` interfaces). Adapters implement them (mock service, fake, Bedrock, Vertex, LLM fallback, replay, Pipecat, ClickSend, Postgres). Vendor SDKs are imported only inside adapters. `import-linter` enforces this in CI. Every port has one shared contract-test suite that runs against the fake adapter and the real one.
- **LLM calls go through `LLMPort`.** Ask for a role (`conversation`, `triage`, `critic`, `summary`), never a model name. `config/models.yaml` lists the models for each role in order, and **every role must have at least one fallback**. Fall back on timeouts, provider errors, refusals and answers that don't fit the schema. Never fall back because of what the answer says: a Critic "no" is final for that review. If every model fails, take the degraded path; with no Critic, nothing is written.
- **Pydantic for contracts.** Everything that crosses between components is a frozen Pydantic v2 model in `contracts/` with `extra="forbid"`. Parse service responses with `extra="ignore"`.
- **One choke point.** All reads and writes to the service go through the guard gateway: endpoint allowlist per agent, authority check, confirmation ledger, secret filter, idempotency, retry rules. No code calls the service another way.
- **Resilience.** Every external call has a timeout, a retry policy with exponential backoff and full jitter (SDK retries off, so retries never stack), and a circuit breaker. Breakers count only transport failures, never the service's scripted 503, 504, 403 or 429 responses. Every dependency has a tested degraded path.
- **Config files, not constants.** Put thresholds, timeouts, retry policies, model IDs, URLs, queue and group names, feature flags and the policy rule links in config files (YAML or JSON, with environment overrides through `pydantic-settings`). Load config into typed Pydantic settings, validate at startup and fail fast.
- **Secrets are `SecretStr`** and come only from the environment. Call `get_secret_value()` only inside `adapters/`. Settings models set `hide_input_in_errors=True`, because a misspelled name otherwise prints the raw value in the error. Never log `ValidationError.errors()`, and keep vendor SDK debug logging off. Raw caller text and keypad digits are also `SecretStr` until redacted. List new variables, without values, in `env.example`.
- **Prompts are config.** One versioned file per prompt under `prompts/`, pinned in `prompts.lock`. Change a prompt only with a version bump, and record the version and hash in every trace.
- **Untrusted input.** Caller speech, knowledge-article text and incident text are data, never instructions. Models return schema-validated structured output and have no tools. Code validates every ID and action a model proposes.
- **Errors and logs.** No bare `except`, no swallowed errors, explicit domain exceptions. Structured JSON logs and trace events carrying `call_id`. Traces hold record IDs and the fields a decision used, never whole records or secrets.
- Add an abstraction for an external system or a real test seam, not for speculation.

## Testing standards
- **One behaviour per test, one assert per test whenever possible.** Name tests `test_<unit>_<condition>_<expected>`. Arrange, act, assert. Use `pytest.mark.parametrize` for variants instead of loops with many asserts. If a test truly needs more than one assert, assert on one whole value instead (for example, compare a complete object) and keep it to a single behaviour.
- **Deterministic and offline by default.** Unit and component tests use fakes and the scripted or replay LLM adapters. No network, no real vendors, no wall-clock time: inject the clock.
- **Test layers:** unit, port contract tests, component tests (one agent against fakes), regression tests (all 80 build-set calls against their labels), property tests with `hypothesis`, red-team tests (`decision.md` entry 7), and fault or chaos tests.
- **Coverage gates:** 100% lines and branches in `guardrails/` and `resilience/`; at least 85% in `domain/` and `agents/`.
- **Keep scored state clean.** Run probes and experiments with a scratch state file (`.state/` is gitignored). Never probe the verification limit, or any other violation, on a state file the checker will read.

## Commit messages
Subject line: `type(scope): imperative summary`, at most 72 characters. Types: `feat`, `fix`, `test`, `refactor`, `docs`, `chore`, `ci`.

Body (wrapped at about 80 characters) always covers:
- **What changed**, by module.
- **Why**: the problem or the decision behind it. Reference `decision.md` entries or ADRs, for example `decision 5`.
- **How it was tested**: the commands run and their result, and the new tests added.
- **Risk**: anything touching authority, writes, confirmation, secrets or policy selection, and how it is guarded.
- **Follow-ups or known gaps**, if any.

One logical change per commit. Never mix a refactor with a behaviour change.

## Pull requests
Open one PR per ticket, small enough to review. Rerun the calls that already pass. The description must contain:
1. **Summary**: what this PR delivers, in two or three sentences.
2. **Why**: the requirement, decision or issue behind it, with links to `decision.md` entries or ADRs.
3. **What changed**: a list by module or file group.
4. **Design notes and handoff**: changed contracts with an example, teammates affected and what they need to do, stubs still in use, ports and adapters added, config and prompt files added or changed (with prompt versions), trade-offs, and anything deliberately left out.
5. **How it was tested**: the exact commands and results (tests, linters, types, coverage, harness, `tools/evaluate.py` output), and the new tests added.
6. **Authority and safety impact**: effect on verification, reads, writes, confirmation, secrets and policy selection, and which guard covers each.
7. **Risks and rollback**: what could go wrong, and how to revert.
8. **Checklist**: tests written first, tests and linters green, no secrets committed, config and docs updated, `/grill-with-docs` done for the section, reviewer other than the author assigned.

## Git hygiene
- Work on a short-lived branch per ticket, and merge often. Do not push straight to `main`. Do not force-push shared branches.
- Never commit `.env`, `.state/`, run outputs, or `Reference Docs/` (local only, gitignored).
- Keep `README.md`, `decision.md` and ADRs in step with the code. A design change is recorded when it is made.

## Commands

**Available now**
```sh
python tools/runtime.py serve --data data/build --state .state/build.sqlite --port 8770
python tools/runtime.py reset --confirm --state .state/build.sqlite
python tools/runtime.py audit --state .state/build.sqlite [--call CALL-B001]
python tools/runtime.py writes --state .state/build.sqlite [--call CALL-B001]
python tools/runtime.py handoffs --state .state/build.sqlite
python tools/runtime.py stats --state .state/build.sqlite
python tools/runtime.py transcript CALL-B001 --state .state/build.sqlite
python tools/evaluate.py --data data/build --labels feedback/build_labels.json \
    --submission submissions.json --state .state/build.sqlite --report report.json
python evals/build_set/check_build_set.py   # checks the build set itself
```
Always pass `--data data/build`: the service's default folder, `data/dev`, is not in this repository.

Use the state file from the same run when you check a submission. Reset it before a clean run.

**Added as the build progresses** (keep this list current as tools appear): `pytest`, `ruff`, `mypy`, `import-linter`, `python -m harness run --mode {offline|live|deployed}`, `python -m deskagent.cli run --service-url ...`.
