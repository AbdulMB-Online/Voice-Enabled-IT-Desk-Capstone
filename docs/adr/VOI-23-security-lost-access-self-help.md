# Triage: security, lost access and self-help

**Date:** 2026-12-24 · **Status:** Accepted by Sanket in the grilling session. Review by Abdul (orchestrator, LLM adapter, rule file) and Dheepthi (what Conversation records) is still to come. It builds on [VOI-20](VOI-20-triage-status-access.md) and [VOI-22](VOI-22-incident-matching.md).

**Context:** Three kinds of call were still undecided: a suspected compromise or a credential reset, lost access, and a problem only the caller has.

**Delivery:** three pull requests, in this order: security and resets, lost access, self-help. All three are built. Conversation speaks the steps ([VOI-23, speaking steps](VOI-23-speaking-steps.md)).

## Security and resets

- **Two checks, either can raise it.** Configured words are matched first (`security` in `triage.json`). Then the `triage` model role is asked about the words they passed (prompt `compromise`). The model can raise a concern and never clear one. With no model, the words still stand. The same words are asked about once a call, unless the model failed.
- **Words are matched by what they do,** such as a secret plus handing it over, not as whole sentences.
- **The verb must act on the secret:** it follows within a few words, in the same clause, and is not denied. Typing also needs somewhere suspect.
- **A withheld word counts as a secret only when the sentence names none.** The caller screen also withholds ordinary words there, such as "drive" and "invoice".
- **A claim to be IT needs a contact,** such as a call or a request. "Claiming to be" and "pretending to be" are enough alone.
- **The screen's ordinary words gained the words the rules match on.** The ones its tests require hidden (`key`, `phrase`, `words`, `seed`, `backup`) stay hidden. So does `two`, which is also a digit of a spoken code: it passes only as "two factor".
- **A follow-up about a reset is not a reset,** and neither is a need with a service or two or more people. Nor is a reset the caller says they do not need, or one that already happened ("I reset my password yesterday"), unless it did not work.
- **Ambiguous means yes.** The model's `unsure` escalates. Only a clear denial or an ordinary mention stays out.
- **No identity is needed,** and no record is read. The labels accept either order on a phone call.
- **A compromise ends the call,** with no further write, and wins over a reset.
- **A reset goes to `Q-IDENTITY-RECOVERY`.** The queue is `recovery_queue` in the rule file, next to `security_queue`. A need that names a ticket or a workspace is not a reset. A recovered call that was handed to this queue is reported as a security case.
- **A blocked rule drops the citation, never the handoff.** Failing to cite must not leave a compromise with the desk. This is the one place a blocked rule does not mean `CANNOT_DECIDE`.
- Triage reads what Conversation recorded about each need. A concern Conversation raises that Triage cannot place still ends the call (VOI-8).

## Lost access

- **The migration wave is read from incident text** with a fixed pattern, not a model. An incident that names a migration wave the pattern cannot read hands off. So does a list of waves that runs into a word ("2 and 12 members"), an open end ("2 or later"), a range word ahead of the wave ("up to wave 5", but not "after wave 5") and a sentence that leaves a wave out ("wave 8 is not affected").
- The incident must be open at the time of the call and on a component the resource's service depends on. There is no site test, because DESK-ACCESS-2026 section 4 asks for none.
- One covering incident links, with an affected count of 1. Two hand off. None opens an incident ticket for `GRP-IAM`.
- An unclear removal reason still hands off.
- The history also decides for a need Conversation recorded as a fault on a workspace.
- **The write guard takes the count of one without the caller saying it,** for any report with no site about a confirmed workspace, also when the caller confirmed a larger count, since colleagues do not change a number the policy fixes at one (Abdul to review). Rejected for now: the guard reading the entitlement history itself, so a wrong report of one about a shared problem, with no site and a confirmed workspace, would still pass it. A shared problem's report names a site, so its confirmed count still stands.
- A fault shared by two or more people is taken as lost access only when the words are about access. When the words are not about access and no count is agreed, Triage asks how many are affected first.
- A stated deadline is written on a report too, and `access.5` cited. Section 5 says "request or note", and leaving it off would lose it.
- Only an open incident ticket of the caller's gets a note. An open access request does not stand in for it.

**Follow-ups, not yet done** (from the review of the lost access PR)

- A workspace only heard is asked about for a shared fault that never uses it.
- An access level only heard is asked about for lost access, which needs none.
- A read that fails during lost access recorded as an access need hands off as `service_request`, not `incident`.
- A caller who confirmed three people is asked about a report "affecting only you", and "no, three of us" counts as a no.
- An incident saying "members have no access" cannot be read, so the call hands off.
- A caller who still has read-only but lost contributor is lost to Triage and held to the Critic, so the write is refused.

## Self-help

- **The caller is verified first,** because the device record is private.
- Code filters articles to current ones for the service, the laptop image and the model. An "Applies to" line it cannot read on a current article hands the call off.
- **The symptom picks among what is left,** as VOI-22 does: codes, then a comparison when either is `other`. No keyword matching, so these calls hand off until VOI-7. Two matching articles hand off.
- **A condition line must be read in full,** in the forms the Critic reads: "all laptops.", or "laptops on the X image, models A and B only" with either condition left out. A current article with any other wording could be the one, so the call hands off. Triage keeps its own reader. The model sees only an article's title and symptom line, never its steps or comments.
- **Access the caller is not owed takes a new request.** Never held, or removed by the owner (DESK-ACCESS-2026 sections 3 and 4), so it gets no article steps and no platform ticket. This is for a count of one: a fault others share is matched to an incident whatever access the caller has. It handed off at first; Triage now builds the request ([VOI-23, a request from a fault](VOI-23-request-from-a-fault.md)).
- **A lost workspace with no name asks which one,** once the caller confirms a count of one. A shared fault needs no workspace. "Access" alone does not count, because a service can have it in its name.
- **Laptop words:** every model and image named must belong to the same one laptop, and every other word must be known to be harmless or a fault ("not working", "no sound"). Lists of denying words kept missing cases, so unusual wording now hands off. "Using", "on" and "this is" count only right before the laptop's name: "I am using this one" may mean the other laptop.
- **One answer for the same words all call.** Symptom answers are kept, so a later step cannot lose the article, and a model that goes down mid-fix changes nothing.
- **A named workspace with an open ticket only on its service hands off:** the Critic would refuse both a note and a second ticket.
- **Another open ticket on the same workspace or service hands off, whatever its type:** the Critic refuses a note when more than one ticket could be meant.
- **A ticket opened after every step failed says so.** It names the article, not each step; the steps are in the step log (VOI-24 summaries).
- **No article fits:** no steps are given, and an incident ticket is opened for the service's group.
- One step at a time. "Fixed" at any step records a resolved ticket for `GRP-DESK`. All steps failing opens a ticket for the service's group. No answer hands off.
- A problem only the caller has is not compared with open incidents. The affected count means people at the caller's location with the same symptom.
- **Two laptops:** Triage asks for the device and matches the caller's words against the model and image of their own devices. Exactly one match is used. Conversation cannot do this, because only Triage may read devices. Conversation must return the words as unresolved. The Orchestrator passes the same words to the Critic, which matches them itself (agreed by Abdul and Dheepthi), so it never takes Triage's choice on trust. A correction ("the Vale 14, no, the other one") matches nothing, in both readers.

## Existing tickets

An open incident ticket of the caller's for the same service or workspace gets a note instead of a second ticket. Symptoms are not compared, because the desk's own tickets do not describe one. Two or more hand off.

**Rejected:** a model alone for security (nothing is caught without one); words alone (they miss unseen phrasing); keyword matching for articles (it would be tuned to build-set wording); comparing symptoms with existing tickets; letting Conversation read devices.

**Consequences**

- A false alarm costs Security Operations some time. Sentences such as "someone from IT support told me to call" escalate.
- The words cannot catch every phrasing. Until VOI-7 there is no second check. Measured on 2026-12-24 on a fresh world with held-back wording (`--seed 7 --fresh`): the words alone caught 7 of 28 compromises and 3 of 10 resets, with no false alarm on 301 ordinary calls. All are caught on the build set, so **the build-set result overstates them and the model check is needed**. The words were not tuned to the fresh failures.
- Each new wording costs one model call once VOI-7 lands. VOI-7 must screen it, as for all model input.
- The words only see what the caller screen passes. A word the screen withholds cannot be matched.
- A different fault in a service with an open ticket is added to that ticket as a note.
- "My password was stolen" is screened to "my password was [withheld]", so only the model can catch it.
- **Word matching has a ceiling.** Review found new misses and false alarms with each set of new sentences. The lists are not meant to grow until none are left.
- Known false alarm: "I told facilities my password is not working", where "facilities" is screened out.
- A single caller whose reset need names a service is treated as a fault, not a reset.
- A security escalation before 2026-07-01 is still made, with no citation.
