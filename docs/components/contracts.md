# Contracts

`deskagent/contracts/` holds everything that passes between owners. Import from `deskagent.contracts`. The package imports nothing else from `deskagent`. Why they look like this: [VOI-3](../adr/VOI-3-shared-contracts.md).

| Passes | Contract | Read it from data with |
|---|---|---|
| What the caller did | `SpeechEvent`, `NoInputEvent`, `KeypadEvent`, `HangupEvent` | `CALLER_EVENT` |
| What agents see of it, credentials removed | `HeardSpeech`, `HeardKeypad`, inside `HeardReply` or `CallOpening` | the class |
| What is known about the call | `CallFacts`, `Need`, `Detail` | `CallFacts` |
| What Conversation is asked for, and what came of it | `GetDetail`, `TryStep`, `AgreeToWrite`, `GoalResult` | `GOAL` for the goals |
| How the call ended, for the goodbye | `CallEnding`, with one `NeedEnding` for each need | the class |
| What Triage and the Critic are asked | `TriageRequest`, `ReviewRequest` | the class |
| What Ticket answers | `Written`, `Rebuild`, `HandedOff` | the class |
| Who the caller is | `IdentityResult` | `IdentityResult` |
| Triage's answer | `NeedMore`, `Proceed` (with a `TicketStatus` when the need was about one), `HandOff` | `DECISION` |
| A write | `NoteAction`, `TicketAction`, `IncidentAction`, `ReportAction`, `HandoffAction`, inside `WriteProposal` | `WRITE_ACTION` |
| Approvals and proof | `Confirmation`, `CriticVerdict`, `Receipt` | the class |
| The step log | `ResolutionStep` | the class |
| What the agent says | one class per act | `AGENT_TURN` |
| What the stores hold | `Dependencies`, `CallRecord`, `CallSteps`, `IncidentSignal`, `JournalEntry` | the class |
| What a run keeps on disk | `RunInfo`, `CallCheckpoint` | the class |
| A trace | `TraceEvent` | `TraceEvent` |
| One submission entry | `SubmissionEntry`, `Citation` | the class |

One example of each, apart from the stores, traces, agent requests and run files, is in `deskagent/contracts/examples/`, telling `CALL-B011`. The `section_hash` there is a placeholder. The real one is defined in [policy](policy.md).

## Things to know when using them

- **`ReviewRequest.unresolved`** holds the caller's own words for a laptop, so the Critic can match them itself and need not trust Triage's choice. It is None until the Orchestrator passes them.
- **`AttemptResult.COULD_NOT_TRY`** means the caller was unable or unwilling to do the step. Never tell it as a step that failed.
- **A `GoalResult` with `DECLINED`** may carry the attempt `STILL_FAILING`, and no other: the caller was asked to record a fix and said that it did not last. The step log then holds two results for the step, and the last one counts (`domain/call/tried.py`).
- **Stale approvals.** Compare `action.fingerprint` with `Confirmation.action_fingerprint`, `proposal.fingerprint` with `CriticVerdict.proposal_fingerprint`, and both `facts_revision` values with `CallFacts.revision`. The contracts carry these; the guard gateway has to check them.
- **Caller text and digits are `SecretStr`.** Dumping a contract writes `**********` in their place, so a dump cannot be replayed.
- **Service responses** need `model_validate(..., extra="ignore")` in the adapter.
- **A `ResilienceTrace`** names the outside system by a short name such as `service`, never by its address. Only a retry has an `attempt`, and it starts at 2, because the first send is not a retry. Why: [VOI-6](../adr/VOI-6-resilience.md).
- **A `ReplyTimeTrace`** is for live calls only. `reply_ms` runs from the end of the caller's speech to the first sound of the real reply. `holding_ms` is the time to the first holding phrase, kept apart so it cannot flatter the figure. Nothing records one until the live channel is built. Why: [VOI-12](../adr/VOI-12-live-voice.md).
- **`caller_spoke`** means the caller said something after their yes, so the write or the push was stopped before it left. Nothing was sent. Ask again.
- **A trace never holds spoken words.** A `TurnTrace` says what kind of turn it was, not what was said. A `GraphTrace` is a read that sent nothing to the service, so it never counts as a `RequestTrace`.
- **`cannot_keep_records`** means the desk's own [database](database.md) stopped answering during the call. Treat it like any other: hand off.
- **An `UnreadTrace`** is a record that arrived and could not be read: its kind, the part and its ID, never its words. `{"kind": "unread", "record": "kb", "part": "steps", "record_id": "KB-101"}`. `no_steps_found` is an article passed over because it seems to explain a policy. Why: [VOI-37](../adr/VOI-37-records-in-other-styles.md).
- **A new member of a union** needs a `Tag`, and the union uses `discriminate(...)`. Pydantic's own discriminator repeats an unknown value in the error message.

## Changing a contract

Agree it with everyone affected, change the model, its example and its tests in a small pull request of its own.

**Service records.** `Incident.next_update` is a date and time or a time of day: the service's documents do not say which, and both are seen ([VOI-23](../adr/VOI-23-the-services-own-formats.md)).
