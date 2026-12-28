# Critic: the review before every write

**Date:** 2026-12-26 · **Status:** Accepted by Abdul, the assumptions included. The new refusal code was merged first, in its own pull request. It builds on the [VOI-5 guard gateway](VOI-5-guard-gateway.md), the [VOI-7 model adapter](VOI-7-llm-adapter.md) and the [VOI-8 orchestrator](VOI-8-orchestrator.md).

**Context:** Every write needs the Critic's approval. The order of steps, the one refusal allowed on a call, and "no model, no write" were settled in VOI-7 and VOI-8. Still open: what the Critic looks at, who judges what, and what a refusal leads to. Until now it was given a decision and a log of record IDs, with none of the records behind them, so it could not tell a correct "never held access" from a wrong one. 243 of the 355 build-set calls end in a write, so a wrong refusal costs score and a wrong approval costs the caller.

**Decision**

- **The Critic reads the records itself,** through its own guarded, read-only ports: incidents, tickets, and the caller's entitlements and devices. The gateway applies the same authority checks as for Triage. It shares the call's overlay, so a record already read costs no request.
- **Code checks first, then the model.** Code checks everything that can be computed, and a failure refuses at once with no model asked. The model is asked only what needs judgement: does the write fit what the caller asked, is it the same symptom, does the text claim too much, is there a clear sign of a compromise. Both must pass, and a no from either is final.
- **The checks are the Critic's own,** in `domain/critic/`, written from the policy text. They do not call Triage's functions, so a bug there does not pass its own review. They share the word lists in `triage.json`, so both read the service's words alike.
- **The model sees only what it judges:** this need's statement and symptom, its confirmed details, the action, the record text, the policy sections, the steps tried and the article they come from, and the title and summary of an incident being compared. It never sees employee numbers or IDs, entitlements, devices, tickets, or the caller's other needs.
- **Policy sections are fixed for each kind of write,** in config. The model therefore sees the rule that was not chosen as well as the one that was. Code checks that every rule Triage cited is in force and belongs to that set.
- **A refusal leads to a different second round.** One about the records drops what the overlay holds, so Triage decides from fresh reads. One about the text makes Ticket use its plain wording, which is reviewed again. If nothing changes, or the plain wording would lose something the policy requires, such as a deadline on a note, the need is handed off.
- **A suspected compromise is the exception to that loop.** It has a new refusal code, `suspected_compromise`. Nothing is written, there is no second round, and the call goes to `Q-SECOPS` at once, whether it is the first refusal or the second. The other codes keep their meaning.
- **Every kind of write is covered now,** including the lost access and self-help tickets VOI-23 has still to propose. A report to a migration incident (a count of one about a workspace) is accepted only when the Critic's own reads show that the caller's access was lost with no decision by the owner, and that exactly one open incident on a part the workspace's service depends on names its migration wave. It reads the wave with the same pattern as Triage (`domain/waves.py`), and an incident the pattern cannot read refuses the write (added in VOI-23). The caller is whoever the service's call status names as verified, so app callers, who give no number, are covered. For this the Critic may read the call status.
- **Offline runs use recordings only.** The app has no way round the model. A component test runs the build-set writes with a scripted yes, so the code checks are tested on all of them.

**Confirmed after the session**

1. The model answers `approve`, `refuse` or `unsure`, with codes. `unsure` counts as a no. So does an answer that contradicts itself, such as an approval with codes.
2. **The fields a write must have are enforced now,** a note's deadline included. Whether the text tells the whole story waits for VOI-24, because the fixed text is thin until then and `DESK-RECORDS-2026` section 2 would fail most writes. Until then the model judges only whether the text is true and supported.
3. **Of other incidents, the model sees only those that qualify,** meaning they pass every check code can make. It gets their title and summary, screened, and nothing else. For a new incident this confirms that the symptoms differ.
4. A record the Critic cannot read means no write, and the need is handed off, as for a model that is down.
5. The model writes no free text. `CriticVerdict.note` stays empty, because a note could repeat the caller's words.
6. **The time a step was tried is left out** of what the model is sent, or no recording would ever match. Times that matter to the caller, such as a deadline, are kept.
7. The time limit stays at 6 seconds, 3 of them for the backup, until live runs are measured. Telling the caller to wait is left to VOI-12.
8. **The new refusal code is its own small pull request,** agreed by Dheepthi and Sanket before the rest, because it changes a shared contract.

**Settled while building**

- **Two laptops.** The article must fit the laptop the caller named. When none is named it must fit all of theirs, or the write is refused for missing evidence. A first version accepted an article that fitted either one, and the build set caught it (typology K08). Triage will pick the laptop in VOI-23, but the Critic is not told which, so **VOI-23 has to agree how that choice is passed on.** Three build-set calls depend on it.
- **The model is shown the article a ticket names,** its title and text. Code can check that it is current, for the service and for the laptop, but only its words say which symptom it is for. An article is reference data, so nothing private leaves.
- **An article's conditions are read whole or not at all.** The "Applies to" line must match a known form from end to end. Looking for known words in it let an unknown condition pass, such as "Vale 15 laptops only".
- **A workspace that was only heard is not the same as none given.** The note is refused, even when the caller has one open ticket.
- **The orchestrator gives the Critic only the steps tried for the need under review.** Two needs can use the same article, and a fix for one says nothing of the other. The log itself does not say which need a step was for, and no contract changed.
- **When the caller names a workspace and a service, the workspace says which ticket is meant,** as it does for Triage. A ticket for the service is then another ticket.
- **A note needs a ticket number when two open tickets fit.** Naming the workspace is not enough, on a status call or an access one. VOI-20 already asks for the number on a status call. On an access call Triage takes the oldest open request, so that note is refused and the need handed off.
- **An unreadable policy section refuses the write even when Triage did not cite it.** A changed section might be the one that now decides the case.
- **A lost access ticket is compared with open incidents at any site,** as `DESK-ACCESS-2026` section 4 names none.
- **The overlay's log names the agent that read,** so a lookup by the Critic is not put down to Triage.

**Rejected:** Triage attaching its evidence to the decision (the Critic would see only what Triage chose to show, and a contract would change); a model reviewing everything (dates and times would rest on a model); reusing Triage's functions (a bug would pass its own review); sending the whole fact record or the records to the model (private data would leave for no gain); sending only the rules Triage cited (a wrong choice of rule would be hidden); an offline setting that skips the model (the app would hold a path that writes without a review).

**Consequences**

- Offline harness runs hand off every write that reaches the model until the Critic's answers are recorded. The 40-call sample comes first, and the full set after VOI-24 settles the text.
- **How well a real model reviews is not known yet.** The tests cover the code checks and the wiring.
- A policy change has to be made in Triage and in the Critic. If only one is changed, writes are refused, not wrongly made.
- A false alarm about a compromise ends the call as a security escalation.
- Triage and the Critic share the overlay, so both can be wrong about a record that changed during the call, until a refusal drops it.
