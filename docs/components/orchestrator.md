# Orchestrator, queue runner and harness

Works each call from the first word to the goodbye, and the whole queue. Why it works this way: [VOI-8](../adr/VOI-8-orchestrator.md).

## Run it

```sh
make harness-run        # fresh service, whole build set, then the checker
uv run python -m harness run --mode offline [--data DIR --labels FILE --out NEW_DIR --require-gates]
uv run python -m harness run --mode live [--record DIR]      # asks real models, which are paid for
uv run python -m deskagent.cli run --mode offline --service-url URL --run-dir NEW_DIR [--out FILE]
uv run python -m deskagent.cli run ... --run-dir SAME_DIR --recover     # after a crash or Ctrl-C
```

| Exit code | `deskagent.cli run` | `harness run` |
|---|---|---|
| 0 | Every call has a result and is closed | The run was completed, whatever it scored |
| 1 | A call is unfinished, or `--out` could not be written | The run failed, or a gate did with `--require-gates` |
| 2 | Nothing was worked | It could not start |
| 130 | Ctrl-C | |

If the service stops answering, calls not yet started wait for it, for up to 5 minutes in all ([resilience](resilience.md)). After that they are left unfinished and the run exits 1: run again with `--recover` once the service is back.

The harness writes to `.state/harness/<time>/`. Read `summary.json` first: it keeps `run_completed` apart from `gates_passed`, names any stand-ins, and says whether the history is complete. Recovery needs the run folder and the service state of the run it finishes, and refuses a folder that knows nothing of the calls already started. A run folder that another run is using is refused too.

## Plugging in your agent

The interfaces are in `deskagent/ports/agents.py`. Your agent is made once for each call from a `CallSetup`, and holds only its own guarded ports. `DeskTeam` in `bootstrap.py` makes them all, and none is standing in any more.

| Agent | Methods | Ticket |
|---|---|---|
| Conversation | `open`, `pursue`, `finish` | VOI-13, VOI-14, VOI-16 |
| Identity | `identify` | VOI-15 |
| Triage | `urgent`, `decide` | plugged in |
| Ticket | `propose`, `send`, `hand_off` | plugged in |
| Critic | `review` | plugged in |

Raise a `PortError` when you cannot go on. That need is handed off, and the next one is still worked. After a security concern, the call goes to `Q-SECOPS` instead.

### Conversation

`pursue(goal, facts)` returns a `GoalResult`, always with the latest facts and a higher revision if anything changed. The orchestrator records the facts and the caller's answer. You don't.

**Check an employee number with `may_read_back` before you return it as confirmed or keyed.** This includes one keyed in, because Identity is asked only once: a mistyped number that nobody has would leave the caller unverified for the whole call. If the answer is no, ask again within `goal.tries`.

| `end` | When | What follows |
|---|---|---|
| `REACHED` | The goal was met. `confirmation` for a write, `attempt` for a step | Carry on |
| `DECLINED` | The caller said no to the write. Give the `confirmation`, and the attempt `STILL_FAILING` if they said that a fix did not last | Triage is told once. With an attempt, the step is logged again as failed, and the write may be offered again later |
| `CHANGED` | The caller changed or added something, to any need | Triage is asked again. A settled need is reopened, or passed to a person if its record is written |
| `UNRESOLVED` | The caller named something you can't place. Give their words | Triage may look it up |
| `GAVE_UP` | `goal.tries` were used | The need is handed off, unless Triage asked again for a symptom it already held |
| `SECURITY_CONCERN` | It may be a compromised account | The call ends in a handoff to `Q-SECOPS` |
| `SILENT`, `HUNG_UP` | The caller is gone | The call ends |

**A deadline is offered once.** Before you are asked to get the caller's yes to a request, a note or a lost-access ticket, you are asked for a deadline with one try, unless the caller gave one. `GAVE_UP` then hands nothing off: the caller has none, and a time that was heard and never agreed is dropped. `calls.offer_deadline` switches this ([VOI-8](../adr/VOI-8-offering-a-deadline.md)).

**A symptom Triage asks for again.** When Triage holds a symptom and asks for one, what was said tells it too little. The orchestrator clears the symptom, asks you for it with one try, and puts the first one back if you return none. So you are asked for a symptom only when the facts hold none ([VOI-23](../adr/VOI-23-asking-what-goes-wrong.md)).

`AgreeToWrite.ticket_status` is what to tell the caller about their ticket before asking about the write.

`finish(ending, facts)` tells the caller how each need in `ending.needs` ended and says goodbye. Give the `ticket_status` when there is one, in plain words. Promise a follow-up on a need only when its `handed_off` is true. One turn is kept back to close the call, so a long goodbye is cut short.

### Identity

`identify(facts)` is called once, with a confirmed or keyed employee number, and again only if the caller spoke before a push could leave ([VOI-12](../adr/VOI-12-live-voice.md)). Make the second attempt yourself, when the policy allows one. App callers who are signed in never reach you. Built in VOI-15: [Identity](identity.md).

### Critic

Records its verdict with `approvals.critic_answered`, then returns it. The proposal's fingerprint must match. `request.steps` is the call's log, without the instructions tried for other needs. Built in VOI-10: [Critic](critic.md).

| Refused for | What follows |
|---|---|
| `summary_overclaims`, `secret_in_summary` | Ticket proposes plain words, which are reviewed again |
| Any other code but the next one | The overlay forgets every record, and Triage decides again from fresh reads |
| `suspected_compromise` | The call goes to `Q-SECOPS` at once. There is no second round |

The second refusal on a call hands the need off, and so does a proposal that comes back unchanged.

## Handoffs to check

`unconfirmed_handoffs.json` in the run folder lists each handoff that no queue is known to have received. The run prints how many there are. They do not change the exit code, and nobody promised those callers that a person would call back.

| Field | What it says |
|---|---|
| `call_id`, `queue`, `case_type` | Which call, who should have received it, and what it was about |
| `reason` | Why the caller needed a person, not why the handoff failed. After a crash it can be recovery's own reason |
| `delivery` | `not_received`: it never left, or the service refused it. `may_have_arrived`: look in the queue first |

A later confirmed handoff for the same call and queue removes the entry. The code is `orchestration/handoff_review.py`.

## Trying it in a test

`CallTest` in `tests/support/calls.py` works one call through the real orchestrator, gateway and Ticket. List the decisions, goal results and refusals you want:

```python
test = CallTest(decisions=[wants(Slot.RESOURCE), proceed()], refusals=[(CriticCode.WRONG_FIELDS,)])
entry = await test.work()
assert test.writes == [("handoff", "Q-APP-FOLLOWUP")]
```

## Where things are

| What | Where |
|---|---|
| Start, finish and close one call | `orchestration/orchestrator.py` |
| The order of steps and both loops | `orchestration/call_work.py` |
| Turn, step and no-progress limits | `orchestration/limits.py`, settings under `calls` |
| One handoff for each queue | `orchestration/handoffs.py` |
| Records of one call | `graph/overlay.py` |
| The queue, and crash recovery | `orchestration/queue_runner.py`, `recovery.py` |
| What a call reports | `domain/call/report.py` |
| Which needs a correction reopens | `domain/call/changes.py` |
| The run folder | `adapters/files/`. What is in it: [database](database.md#the-run-folder) |

## Limits

- The harness has no `deployed` mode yet. Offline, a request with no [recorded answer](llm.md) goes on as if no model answered.
- What an entry says and quotes: [summaries and citations](summaries.md). Offline, evidence coverage still fails, because calls that need a model are handed off.
- Without a database, steps and call records are in memory. Traces are in the run folder either way.
