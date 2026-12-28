# Orchestrator, queue runner and offline harness

**Date:** 2026-12-23 · **Status:** Accepted by Abdul. Reviewed by Sanket, and changed after that review (below). Review by Dheepthi (Conversation and Identity interfaces) is still to come. It builds on the [VOI-5 guard gateway](VOI-5-guard-gateway.md) and [VOI-21 ticket writes](VOI-21-ticket-writes.md).

**Context:** Five agents built by three people have to work one call together, for a whole queue, before most of them exist. A wrong order of steps, a lost approval or a crash must never cause a write nobody agreed to.

**Decision**

- **One goal at a time.** The orchestrator gives Conversation a goal: get a detail, try a step, or agree to a write. Conversation takes as many turns as it needs and returns the latest facts. It comes back early on an interruption, a change or a security concern. Agents never call each other.
- **Any change to the facts cancels the decision and both approvals,** and Triage is asked again with the new facts.
- **The Critic can refuse once on a call.** The refusal codes go back to Triage. The same proposal is never reviewed again, and new wording needs a new approval. A new action or changed facts also need a new yes from the caller. A second refusal hands off.
- **Triage looks for a suspected compromise first,** on every new set of facts, and one ends the call. Triage also asks for the employee number when it needs to know who is calling.
- **Several needs are worked in the order raised.** One that fails does not stop the next.
- **The overlay fills as Triage reads,** through the gateway. Ticket always reads fresh. The overlay is dropped on every way a call can end.
- **Limits are settings:** 3 tries for a detail, 30 turns, 60 steps, and 3 rounds that learn nothing. Reaching one hands the call off, and 3 turns are kept for the goodbye.
- **Agents not built yet are stand-ins** that hand off every call. Scripted agents that go further exist only in tests. The app never reads labels.
- **Four calls run at once** by default. An unexpected failure stays inside its call: handed off if possible, closed, and the queue goes on.
- **Handoffs are made before the call is closed,** at most one for each queue. One that could not be confirmed is never sent again.
- **A crash is recovered, not rerun.** Finished results are kept. An interrupted call is handed to `Q-APP-FOLLOWUP` and closed, with no push, no other write and no restart. A fresh run needs a new run folder and fresh service state.
- **One run at a time in a run folder.** The folder is locked until the submission is written, and a crash frees it.
- **On disk there is only** the finished entry of each call, whether it was begun and closed, and the write journal. No overlay records and nothing the caller said.
- **The harness reports two things separately:** whether the run was completed, and whether the gates passed. It also names the stand-ins.

**Assumption: which need a call reports.** A submission has one outcome, but a call can have several needs. We report a suspected compromise first, then the first need that changed a record, then the first need raised. This is the order proposed in [VOI-26](VOI-26-policy-only-build-set.md). The client's documents don't say, so the holdout may expect something else.

**Settled while building**

- **A security concern that Triage cannot place still ends the call,** as a security escalation, and it is what the call reports. Until VOI-23, Triage recognises none.
- **A no is remembered for the whole call.** The same write is not offered again, even if the facts change later.
- **Two needs that lead to the same write** ask and write once.
- **Identity is asked once.** If it fails halfway, the caller counts as unverified, because a push may have gone out.
- **When the answer to a start is lost,** the service is asked whether the call started. If it did, the call is handed off. If it did not, or nobody can say, the call stays unfinished for recovery.
- **Citations stay empty until VOI-24.** The note is a fixed text with no numbers in it.
- **The gateway now learns who the caller is as soon as they are verified.** Before, a verified caller with no tickets or entitlements had their own number treated as unknown, which blocked every first access request.
- **A confirmed handoff is not undone** when a later one to the same queue cannot be confirmed.
- **Ticket's result types moved to `contracts/`,** as VOI-21 planned.

**Changed after Sanket's review**

- **A security concern goes to `Q-SECOPS`,** as `security_escalation`. DESK-SECURITY-2026 section 1 names that queue, and our first choice of `Q-APP-FOLLOWUP` was wrong. The queue name is in the policy rule file. The concern is noted before anything else, so no later error or limit can turn it into an ordinary handoff.
- **A correction reopens a need** that is settled but wrote nothing, and Triage decides it again. The old answer is forgotten, so a call that ends first hands the need off. If the record is already written, one call may not write it twice, so the change is handed to a person, and the call reports the deadline as last confirmed. A need already handed off stays with the person who has it.
- **A handoff that never left may be tried again** when a later need asks for the same queue. One that may have arrived is still never sent twice.
- **The caller hears how every need ended,** and the status of a ticket they may hear about. The submission still reports one need.
- **One turn is always kept for closing the call,** however long the goodbye is.
- **Who the caller is comes from the service** when the answer to a start was lost.
- **A call that ends early keeps the case type** Triage last saw for that need.
- **Recovery refuses a run folder that knows nothing of the calls already started,** and a refused fresh run makes no folder. Before, the wrong folder could replace good results.
- **There is no model until VOI-7.** A need that has to ask one is handed off.

**Rejected:** Conversation running the whole call (no single place to check the order of steps); restarting an interrupted call (the service would forget a denied push); stand-ins that guess an outcome (a made-up score); reading everything about the caller at the start (more private data than the call needs).

**Consequences**

- With today's stand-ins every build-set call is handed off, so most gates fail. That is expected.
- Ticket cannot reword a note until VOI-24, so a refusal usually ends in a handoff.
- Once the caller hangs up the service takes no handoff, so that call has no next owner.
- The folder lock holds on one machine and one folder. Two runs with different folders against one service are not stopped if they start together.
- A security concern that had not been handed off when the program crashed is recovered as an ordinary handoff, because nothing the caller said is on disk.
- Published incident status for a caller nobody could verify needs another contract.
- Steps and traces were in memory, so a crash lost them. [VOI-9](VOI-9-database.md) keeps them.
