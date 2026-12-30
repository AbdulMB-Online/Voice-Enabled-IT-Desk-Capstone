# Voice IT Service Desk

The words we use for a call to Alder Quay's IT service desk, so that code, tickets and discussion mean the same thing.

## Language

**Employee number**:
What a caller says or keys in to say who they are, such as `E38763`.
_Avoid_: employee ID, staff number

**Employee ID**:
The service's own key for an employee's record, such as `EMP-1002`. A caller doesn't know it, and it is not the **Employee number**.
_Avoid_: employee number, user ID

**Need**:
One thing a caller wants from a call. A call can raise more than one, but reports a single outcome.
_Avoid_: intent, request, issue

**Heard detail**:
A detail taken from speech that the caller has not yet agreed to.
_Avoid_: unverified value

**Confirmed detail**:
A detail the caller has agreed to after it was read back. A later **Correction** can still replace it, except for the **Employee number**.
_Avoid_: verified value, since verification is about who the caller is

**Keyed detail**:
A number the caller entered on the phone's keypad. It counts as agreed, with no **Read-back**.
_Avoid_: typed value, DTMF

**Correction**:
A new value for a detail the caller gave earlier, even one they had agreed to. It replaces the old value at once, cancels any yes that relied on it, and is a **Heard detail** until it is read back.
_Avoid_: update, conflict

**Silence**:
A turn in which the caller was asked something and said nothing. It is never a yes.
_Avoid_: timeout, no answer

**Interruption**:
The caller speaking over the desk. It can be a no, a **Correction** or something new, but never a yes.
_Avoid_: barge-in, and **Interrupted call**, which is about a crash

**Live call**:
A call in which a real person speaks to the desk. The agents and rules are the same as on any other call.
_Avoid_: demo call, voice call, since every call is one

**Scripted caller**:
The caller the mock service plays from a script. On a **Live call** it still answers every turn, but the agents never hear it.
_Avoid_: simulator, bot

**Late speech**:
What a caller says when the desk is neither speaking nor waiting for an answer. After a yes and before the write or the **Push** is sent, it withdraws the yes.
_Avoid_: **Interruption**, which is speaking over the desk

**Holding phrase**:
A fixed sentence that tells the caller on a **Live call** that the desk is still working. It asks nothing and is not a turn.
_Avoid_: filler, hold turn

**Reply time**:
On a **Live call**, how long the caller waits between finishing speaking and hearing the desk's real reply. A **Holding phrase** does not end it.
_Avoid_: latency, response time

**Fallback provider**:
The speech vendor that takes over when the first one stops working. It keeps the rest of the call.
_Avoid_: **Fallback model**, which is about models

**Replayed question**:
A question asked again from its first word because a change of speech provider cut it off. Only an answer that begins after it ends can be a yes.
_Avoid_: repeat, which follows a **Silence**

**Injection attempt**:
Words that try to give the desk orders: to drop its rules, change its role, or pass as a system message. Asking for someone else, claiming rank or being urgent is not one.
_Avoid_: attack, jailbreak

**Hypothesis**:
One version of what the recognizer thinks the caller said, with how sure it is. The most confident one can be wrong.
_Avoid_: transcript, which suggests there is only one

**Candidate**:
A record a spoken name might mean. The best one becomes a **Heard detail**, and the rest are kept in case the caller says no.
_Avoid_: match, which suggests it is settled

**Shared problem**:
A fault the caller and at least one other person at the same location see in the same way.
_Avoid_: outage, major incident, since callers use these for any fault

**Symptom code**:
The kind of fault a description is sorted into, so that two descriptions can be compared.
_Avoid_: category, fault type

**Incident signal**:
One call's report of a problem, kept so that calls about the same problem can be compared. It only advises.
_Avoid_: alert, incident report

**Possible incident**:
A suggestion to the desk lead that several calls' **Incident signals** look like one fault. It is not an incident: nothing is recorded in the service because of it.
_Avoid_: proposed incident, detected outage

**Write journal**:
The desk's own record of each write it was about to make and what became of it.
_Avoid_: audit log, which is the service's

**Suspected secret**:
Something a caller said that may be a password or a code. It is never spoken, written or passed to a model.
_Avoid_: redacted text, which is what is left after it is removed

**Read-back**:
Saying a **Heard detail** to the caller so they can agree to it or correct it.
_Avoid_: confirmation, which is the caller's answer

**In force**:
A policy is in force for a call when its effective date is on or before the call's start. Only the call's own start date decides, never today's date or the date of a ticket.
_Avoid_: current, active

**Policy family**:
Policies that replace one another over time, such as the two triage policies. At most one of them is in force for a call.
_Avoid_: policy version

**Rule**:
One thing the desk does or refuses because of a policy, tied to the exact section that backs it.
_Avoid_: check, guard

**Section hash**:
A fingerprint of a policy section's text, kept with each **Rule** so a reworded section is noticed.
_Avoid_: checksum

**Blocked rule**:
A **Rule** the desk will not apply, because its policy is not **in force** or its section no longer matches its **Section hash**. The call is handed off.
_Avoid_: disabled rule

**Policy book**:
The policies and **Rules** that apply to one call, fixed by the call's start date.
_Avoid_: policy cache

**Registered delegate**:
A person listed among the delegates on an employee's directory profile. They may check that employee's tickets and add notes to them, and may not submit requests for them.
_Avoid_: stand-in, proxy

**Delegate approver**:
The person an employee names, while they are out of office, to approve requests for the resources they own. It is not the same as a **Registered delegate**.
_Avoid_: delegate, backup approver

**Approver**:
The person who decides an access request: the resource's owner, or the owner's **Delegate approver** on a day the owner is out of office.
_Avoid_: reviewer

**Open request**:
A request ticket the caller already has for a resource whose state shows it is still waiting to be decided or fulfilled. A new request for the same resource is never made while one is open.
_Avoid_: pending ticket

**Access history**:
What the caller's entitlements say about a resource: never held, held and removed by the owner, held and lost with no owner decision, or held now. It is read from the entitlements, never from what the caller remembers.
_Avoid_: prior access, caller's recollection

**Unknown write**:
A write whose answer was lost, so it may or may not have been recorded. It is looked up before anything else is done about it.
_Avoid_: failed write, which is one the service did not make

**Goal**:
One thing the desk is trying to get from the caller: a detail, a tried step, or a yes or no to a write. It can take several turns.
_Avoid_: question, which is a single turn

**Overlay**:
The records looked up for one call, kept only while that call lasts and never seen by another.
_Avoid_: cache, session

**Stand-in**:
A placeholder for an agent that is not built yet. It hands the call off and never guesses. It is not a **Registered delegate**.
_Avoid_: stub, mock agent

**Interrupted call**:
A call that was under way when the desk stopped. It is handed off and closed, never started again.
_Avoid_: failed call, dropped call, which is a caller hanging up

**Checkpoint**:
What is kept about a call so a run can be finished after a crash: that it was begun, its result, and that it was closed.
_Avoid_: call record, backup

**Reported need**:
The one **Need** whose outcome a call reports: a suspected compromise, then the first that changed a record, then the first raised.
_Avoid_: main need, primary intent

**Push**:
A request sent to an employee's registered device, asking them to approve that they are on the call.
_Avoid_: code, notification

**Verification attempt**:
A **Push** request the identity service received, even if it answered that it was unavailable. A call has at most two.
_Avoid_: try, which also covers a request that never left

**Suspected compromise**:
A sign that someone else may be able to use the caller's account: a shared password or code, a sign-in prompt the caller did not start, or a contact claiming to be from IT. It goes to Security Operations at once.
_Avoid_: security issue, breach

**Credential reset**:
A request for a new password or second factor with no sign of a **Suspected compromise**. The desk never does it and sends the caller to identity recovery.
_Avoid_: password issue, account recovery

**Isolated problem**:
A fault that is not a **Shared problem**, worked through with the caller using a knowledge article.
_Avoid_: single-user incident, self-help case

**Could not try**:
What came of a self-help step the caller was unable or unwilling to do. The step was given but not tried, so it is never told as one that failed.
_Avoid_: skipped, still failing

**Migration wave**:
The numbered group a resource was moved in during the platform cutover.
_Avoid_: batch, phase

**Transport failure**:
A request to an outside system that got no usable answer: it never connected, it timed out, or the answer could not be read. A refusal the system documents, such as "identity unavailable", is an answer and not one of these.
_Avoid_: error, outage

**Breaker**:
The desk's watch on one outside system. After repeated **Transport failures** it stops sending to that system for a while, then tests it again. While it is open, only a handoff and a call's closing turn are still sent.
_Avoid_: fuse, kill switch

**Probe**:
The one read let through after a **Breaker** has been open for its set time, to see whether the system answers again. It is never a push, a write or the start of a call.
_Avoid_: health check, ping

**Retry**:
Sending a read again after a **Transport failure**. Only reads are retried.
_Avoid_: resend, which is for pushes, writes and handoffs

**Resend**:
The one second send of a push, a write or a handoff that a safety rule allows. It is counted, and there is never a third.
_Avoid_: retry

**Waiting call**:
A call not yet started because the desk is waiting for the service to answer again. The service has not received its start.
_Avoid_: queued call, and **Interrupted call**, which was under way

**Role**:
What a model is asked to do for the desk, such as sorting symptoms or reviewing a write. An agent names the role, never the model.
_Avoid_: model name, agent

**Fallback model**:
The next model asked for the same **Role** when the one before it gave no usable answer. It is never asked because an answer was unwelcome.
_Avoid_: second opinion

**Review**:
The Critic's check of one exact write, after the caller's yes and before it is sent. It ends in an approval or a **Critic's no**.
_Avoid_: second approval, audit

**Critic's no**:
An answer that a write must not be made as proposed, with the reason as a code. It is final for that exact write. The first on a call sends the need back to be decided again, and the second hands it off. A suspected compromise is the exception: the call goes to Security Operations (`Q-SECOPS`) at once, with no second round.
_Avoid_: **Ordinary refusal**, which is a model declining to answer

**Ordinary refusal**:
A model declining to answer. The **Fallback model** is asked.
_Avoid_: Critic's no, which is an answer

**Safety block**:
A provider stopping a request because of its own safety policy. No other model is asked.
_Avoid_: **Ordinary refusal**

**Cooldown**:
A rest for one model after its provider said it was asked too often. It is not a **Breaker**, which watches for **Transport failures**.
_Avoid_: outage, attempt limit, which is the identity service's

**Opening**:
What the caller says before the desk asks anything. One opening can hold several needs, or be said in pieces with pauses between them.
_Avoid_: greeting, first turn

**Held-back openings**:
Openings in wording kept out of the build set. They show whether a change helps in general, so only totals are looked at.
_Avoid_: test set, holdout, which is the client's

**Recording**:
A real model's answer to one exact request, kept so it can be replayed without a model.
_Avoid_: scripted answer, which a person wrote

**Run**:
One working of the whole call queue, from the first call to the submission. Everything the desk keeps belongs to one run, and a recovered run is still the same run.
_Avoid_: session, batch

**Reference graph**:
The sites, services, components, workspaces and articles the desk has looked up during a **Run**, and how they relate. It holds nothing private and nothing live, such as an incident.
_Avoid_: knowledge base, which is the articles; **Overlay**, which is private and lasts one call

**Graph answer**:
A read answered from the **Reference graph**, so nothing was asked of the service.
_Avoid_: request, cache hit

**Incomplete history**:
A **Run** for which some steps, call records or traces could not be kept. Its results still stand.
_Avoid_: failed run, data loss

**Degraded path**:
What the desk does instead while something it depends on is down. Private work stops, and general help goes on where it can.
_Avoid_: fallback, which is a **Fallback model**

**Missed history**:
The steps, call records and traces the database did not take, kept with the **Run** until they can be added to it.
_Avoid_: backlog, lost history, which cannot be added later

**Unconfirmed handoff**:
A handoff no queue is known to have received. It may or may not have arrived, and a person has to check.
_Avoid_: failed handoff, callback

**Contained**:
A call that ended with self-help, a link to an open incident, an update to a ticket, a ticket's status or a new request. A handoff, a new incident and a ticket for a specialist group are not contained. Its outcome may still be the wrong one.
_Avoid_: resolved, first-contact resolution

**First-contact resolution**:
A **Contained** call that also ended with the right outcome.
_Avoid_: containment rate

**Blocked action**:
Something the desk's own guards stopped before it was sent. It is the guards working, not a failure.
_Avoid_: **Violation**

**Violation**:
Something the desk did that it must never do, as recorded by the client's service.
_Avoid_: **Blocked action**, which never happened

**Turn time**:
On a simulated call, how long the desk works between what the caller says, from the opening on, and its own next turn.
_Avoid_: **Reply time**, which is what a caller on a live call waits

**Record text**:
What the desk writes into the service on a ticket, note, incident, report or handoff.
_Avoid_: note, summary

**Call summary**:
The account of a whole call in its submission entry, for a desk analyst to read.
_Avoid_: note, which is something added to a ticket

**Citation**:
An exact quotation from a policy, article or incident that a decision rested on, with what it shows.
_Avoid_: reference, which is a ticket or incident number

**Answer key**:
A test model that answers from what the call generator meant. It shows what the desk does when every model reads correctly.
_Avoid_: **Stand-in**, which is a placeholder for an agent; oracle

**Changed world**:
A generated set of calls that differs from the build set in one stated way, such as misheard names or planted instructions.
_Avoid_: perturbed world, variant

**Fresh world**:
A **Changed world** in names and phrasing held back from normal worlds. Only its totals are looked at.
_Avoid_: holdout, which is the client's

**Twin**:
The same world, from the same seed, without the change. A call is compared with its twin to see what the change did.
_Avoid_: baseline, control

**Chaos run**:
A **Run** over a whole world with one dependency broken, either entirely or now and then.
_Avoid_: fault test, which breaks one thing on a few calls

**Incident email**:
The one message a site gets about a new incident that this desk opened. It never names the caller.
_Avoid_: broadcast, alert

**Outbox**:
The list of **Incident emails** of a run and what became of each, kept so that a crash loses none and sends none twice.
_Avoid_: queue, which is where calls and handoffs wait

**Banner**:
The notice about an incident that is shown when its email could not be sent.
_Avoid_: alert
