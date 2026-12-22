# Parallel development with AI coding agents

**Team 4 | Voice-Enabled IT Service Desk**

Agree on what each component promises its callers. Let each owner decide how to deliver that behavior. If a new decision changes what a teammate must build or test, share it while there is still time to adjust.

The team uses one shared `CLAUDE.md` at the repository root. Each developer works in a separate session. A teammate's agent can use a decision once it can read the relevant file or pull request. Anything left in a private chat is easy to miss.

## 1. Agree on enough to start

Before splitting up, walk through one end-to-end call. Use CALL-B011 from the build set. The caller asks for access to a workspace, its name is misheard and corrected, Triage finds no open request and picks the owner as approver, the caller agrees, and Ticket submits one request.

| Agree before parallel work | Leave to the component owner |
| --- | --- |
| Who owns each boundary and who consumes its output | Internal classes, helpers and file organization |
| Input and output types, including an example | Algorithms and internal prompts |
| What triggers an action and what happens on failure | Buffering and retry mechanics within agreed limits |
| Shared state, identifiers and access rules | Local optimizations within those rules |
| How the team will test the interaction | Unit test fixtures and internal test structure |

Record open questions in `PLAN.md`, which also holds the full ticket list. For each one, name an owner, identify the affected task and say what can proceed while the question is open.

**How we split the work**

| Owner | Areas | Can build immediately against stubs | Ready to integrate when |
| --- | --- | --- | --- |
| Abdul | Setup, contracts, gateway, LLM adapter, orchestrator, database, Critic, voice | Everything: Abdul's early tickets unblock the others | The 13 steps run on stubs with zero violations |
| Dheepthi | Conversation, Identity, notifier, dashboard | Turn simulator speech into facts | Extracted facts match the accepted answers in the call scripts |
| Sanket | Triage, policy, Ticket writes, submission file, evals | Decide from handwritten facts | Decisions match `feedback/build_labels.json` |

## 2. Keep shared knowledge easy to find

| Repository location | What belongs there | Who updates it |
| --- | --- | --- |
| `CLAUDE.md` | Stable instructions for all coding agents | Team, through review |
| `PLAN.md` | Task IDs, owners, dependencies, status and open questions | Each task owner |
| `PLAN/` | Build plan and summary: system boundaries, data flow and shared constraints | Abdul, with affected owners |
| `deskagent/contracts/` | Executable Pydantic types and interfaces used by producers and consumers | Owners on both sides |
| `docs/contracts/` | Examples and behavior that types alone cannot express | Owners on both sides |
| `decision.md` | The first design decisions, with their status | Team |
| `docs/adr/` | New architecture decision records (ADRs), one file per ticket | Decision author |
| `docs/components/` | Current entry points, dependencies, failure modes and test commands | Component owner |
| `tests/` | Unit, contract and integration tests | Contributors to the behavior |

Keep field definitions in the executable contract. Link to them from the documentation. This lets the team change a field in one place and catch incompatible uses in tests.

## 3. Build against a shared contract

Start with a small pull request (PR) containing the shared type, example events and expected behavior. Ask an owner on each side to review it. Once it merges, everyone can use the same examples while the actual implementations are still in progress.

For example, Dheepthi and Abdul could agree on this model in `deskagent/contracts/caller_event.py`. It covers every event the caller simulator returns, and live voice will produce the same events.

```python
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Hypothesis(Contract):
    text: SecretStr  # raw caller words: never logged, redacted before traces
    confidence: float = Field(ge=0, le=1)


class Speech(Contract):
    type: Literal["speech"]
    barge_in: bool
    nbest: tuple[Hypothesis, ...] = Field(min_length=1)


class Keypad(Contract):
    type: Literal["dtmf"]
    slot: str
    digits: SecretStr


class NoInput(Contract):
    type: Literal["no_input"]


class Hangup(Contract):
    type: Literal["hangup"]


CallerEvent = Annotated[Speech | Keypad | NoInput | Hangup, Field(discriminator="type")]
```

The type describes valid data. The following examples define how the system should respond.

| Event in CALL-B011 | Expected behavior |
| --- | --- |
| Speech, with "cedar ridge" ranked above "cedar reach" | Read the name back. Look nothing up yet. |
| Speech, "actually the one called cedar reach" | Replace the name, and drop any decision that used the old one. |
| Speech, "yes please do" | Record a yes for that action and target only, then submit one request. |
| No input | Repeat the question once, as the voice policy says. |

Dheepthi can test extracted facts against the caller scripts. Abdul can run the orchestrator on stub facts and decisions. Sanket can test decisions against the build-set labels. Replace the stubs with real components as soon as both sides are available.

### When a missing detail surfaces

Suppose a write times out, and Sanket finds that Ticket cannot tell whether the note landed. The receipt contract has no way to say "unknown", so the orchestrator might tell the caller it failed.

1. Open a proposed ADR explaining the risk. Link it from both affected tickets.
2. Ask the ticket and orchestration owners to agree on how a receipt reports an unknown outcome.
3. Continue independent work using the current contract. Keep the proposed behavior isolated until the owners agree.
4. Once accepted, update the contract, fixtures and both consumers. Test that a lost acknowledgment leads to a lookup, and never to a second note.

This is the point to involve teammates, even if the feature PR is still days away.

## 4. Decide who needs to review a change

| Scope | Example | What to do |
| --- | --- | --- |
| Local implementation | Rename a helper or reorganize test fixtures | Owner decides. Cover it in the normal PR review. |
| Component architecture | Choose how workspace names are matched, with meaningful cost or latency trade-offs | Owner drafts an ADR and asks a reviewer to evaluate the trade-offs. |
| Shared behavior or infrastructure | Change a contract field, authorization rule, shared state or transport | Propose the ADR early. Agree with affected owners and the team lead before implementing the shared change. |

Every PR includes a handoff. For each substantial component, submit its ADR with the implementation or link to the earlier decision that governs it. When a change introduces no new architectural decision, say so in the handoff.

Use ticket IDs in filenames to avoid two developers choosing the same sequence number. For example, use `docs/adr/S3-unknown-receipts.md`. The `/grill-with-docs` skill suggests sequential numbers, so rename its files to match.

A decision starts as **Proposed**. Reviewers mark it **Accepted** or **Rejected**. When an accepted decision changes, preserve its rationale, mark it **Superseded** and link to the replacement.

### ADR template

```markdown
# ADR-<ticket> | <Decision title>

- Status: Proposed
- Owner: <name>
- Date: <YYYY-MM-DD>
- Affected components and reviewers: <names>
- Related or superseded ADRs: <links>

## Context

What problem do we need to solve? Which constraints matter?

## Decision and rationale

What are we choosing? Which alternatives did we consider?
Why does this choice fit the constraints?

## Consequences

What do we gain? What costs, risks or limitations remain?

## Integration impact

Which callers, contracts or fixtures change? Who needs to act?
What must remain true after the change?

## Validation

Link to the affected files and tests. Give one example of a failure
the tests must catch.
```

## 5. The team protocol in CLAUDE.md

The protocol for coding agents is in the root `CLAUDE.md`, under "Working on a team task". It covers what to read before editing, how to raise a shared change, and what a pull request needs. It lives only there, so there is one version to keep current. Before starting a section, run `/grill-with-docs`.

## 6. Keep a short reference for each component

A teammate integrating with a component should be able to find its entry point, expected behavior and test command in one place. Keep this reference current as the implementation changes.

For example, `docs/components/conversation.md` might contain the following once the interface is built.

```markdown
# Conversation

## Responsibility

Turn caller events into confirmed facts, and choose the next thing to say.

## Contracts

- Input: deskagent/contracts/caller_event.py
- Output: deskagent/contracts/call_facts.py

## Behavior callers rely on

A name or number is confirmed only after a read-back. A correction
replaces the old value and is recorded. It never reads a private record.

## Failure modes and limitations

If every model is unavailable, it falls back to closed questions and
keypad entry. Link any unresolved question in PLAN.md.

## Decisions and checks

- Decisions: docs/adr/
- Tests: pytest tests/conversation/
```

## 7. Review and merge without losing context

1. **Start from the latest shared work.** Use a short-lived branch for each task. Review relevant changes from the main branch before starting and again before integration.
2. **Share interface changes early.** Open a small contract PR or a draft proposal. Send affected owners the link and name the decision they need to review.
3. **Test both sides.** Run unit tests for local behavior, contract tests for compatibility and an integration test for the real interaction. Identify any remaining stubs.
4. **Review the handoff.** Ask a human reviewer to check caller impact, assumptions and test coverage. Use automated checks to catch type errors and regressions. Consider `CODEOWNERS` for shared contracts and infrastructure.
5. **After merging, refresh dependent work.** Each affected developer brings the changes into their branch and asks their agent to compare the merged contract and ADR with its current assumptions.

### Pull request description

Use the pull request format in `CLAUDE.md`. Its "Design notes and handoff" part is where you tell teammates what changed for them.

**Example handoff**

> Conversation now returns a corrected workspace name. Abdul, check `corrections` before reusing a decision. The shared fixture is CALL-B011, where Cedar Ridge becomes Cedar Reach. The expected result is one workspace lookup, on the corrected name. Silence handling is still open in D4, so this PR makes no promise about it.

## 8. Make recurring work easier

Use a brief integration check-in when tasks overlap. Focus on three questions.

- Which shared assumption changed since the last check-in?
- Who needs a decision, fixture or review to keep moving?
- Which two real components can we connect and test today?

Once the team has used the workflow a few times, turn repeated prompts into custom commands. These are suggested names for the team to implement.

| Command | Intended result |
| --- | --- |
| `/start-task` | Summarize the task, affected files, accepted decisions and unresolved assumptions. |
| `/check-impact` | Identify callers, contracts, tests and owners affected by a proposed change. |
| `/create-adr` | Draft a proposed decision using the shared template. |
| `/sync-context` | Compare recent merged changes with the current branch's assumptions. |
| `/finish-task` | Run relevant checks, update notes and draft the PR handoff. |
| `/review-pr` | Check compatibility, decision status and missing test coverage. |

**Our first milestone** is CALL-B001 and CALL-B011 running end to end through all three areas. In CALL-B011, check that the misheard name triggers no lookup, the corrected name triggers one, and exactly one request is submitted after the caller says yes. CALL-B033 comes next and adds phone verification, an interruption and an incident match.
