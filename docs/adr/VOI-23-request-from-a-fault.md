# A request for access that was told as a fault

**Date:** 2026-12-30 · **Status:** Accepted by Abdul, who asked for the fix. Review by Sanket (Triage) is still to come. It changes one point of [VOI-23](VOI-23-security-lost-access-self-help.md) and builds on [VOI-20](VOI-20-triage-status-access.md).

**Context:** A real model reads "I am locked out of it" or "it has gone" as a symptom, and `classify_need` takes any symptom as an incident. VOI-23 handed such a need off when the caller's history showed access they were not owed, and only when their words held one of `access_words`. With other words the desk went on as a fault and offered a ticket about the workspace service. In the live run of 2026-12-30 this cost 9 of the 30 missed calls, each labelled `new_request`: 8 single-need calls (A08, A14, A20, A25, A26, C09) and the second need of one M13 call.

**Decision**

1. **Triage builds the request.** A need recorded as a fault on a named workspace goes down the access path when the caller is the only one affected and their entitlement history shows one of:
   - they never held it (`DESK-ACCESS-2026` section 3);
   - its owner removed it (section 4);
   - they hold it today, nothing of theirs on it was ever removed, and they name a level they do not hold.
2. **The history decides, not the wording.** `access_words` is no longer asked for here. Section 1 of `DESK-TRIAGE-2026` calls an incident an interruption of something that worked before, and the history says this did not.
3. **The access path's own rules apply from there.** The level is asked for when none was given, a level only heard is read back, an open request for the workspace gets a note instead of a second request, and a need for someone else is refused.
4. **The count is still asked first.** A fault that two or more people share stays a shared problem, whatever access the caller has.

**Rejected:** more words in `access_words` (each new wording would need another); changing `classify_need` so a workspace outranks a symptom (it would move every lost-access call and the case type reported before the caller is verified); a request whenever a level is named, without the history (a caller who lost a level would be given a request, not an incident).

**Consequences**

- A caller who holds one level and lost another keeps the path they had: any removal on the workspace leaves the decision to the history's own rules.
- A need whose workspace record cannot be read after this point hands off as an incident, not a service request. The case type of a handoff has no gate.
- The Critic reviews a request whose `need` holds a symptom. Its prompt already says that the history decides whether access was held or lost. No recorded answer covers these reviews, so an offline replay hands these calls off until a live run records them.
- **The Critic model still stops some of these requests.** In the live run of the whole build set with this change, Triage proposed the request on all 9 calls and the caller agreed. The Critic approved 4 and answered `unsure` with `policy_mismatch` on 5. It is told that the history decides, but not what the history says, so "my access has gone" beside a new request reads as a possible loss. Two reviews that differ only in the workspace and the level got different answers. Telling it what the history showed is a change to the `review` prompt, made in [VOI-10, access history](VOI-10-access-history-for-the-critic.md).
- Not covered: a call with a password reset and an access need (M19) still ends at the reset.
