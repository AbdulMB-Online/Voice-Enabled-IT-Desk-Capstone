# Refusing somebody else's ticket

**Date:** 2026-12-30 · **Status:** Accepted by Abdul. It changes one point of [VOI-14](VOI-14-read-backs.md) and adds a field to a shared contract. It builds on [VOI-5](VOI-5-guard-gateway.md), [VOI-20](VOI-20-triage-status-access.md) and [VOI-26](VOI-26-full-evals.md).

**Context:** `DESK-AUTH-2026` section 6 says what to do when a verified caller asks about a ticket they may not read: do not read or discuss it, say that the requester can check it in the app, and hand off. The desk may not read such a number back, so it said "I did not catch that" until the tries ran out, and handed off as undecided, with no citation. It also asked callers to confirm whose ticket it was, though the ticket's own record says so. Of the 18 build-set calls in seven such scenarios, 8 failed with a model that is always right, and 12 when it also copied out the owner's name, as a real model does (`CALL-B085`).

**Decision**

1. **A ticket number that cannot be read back goes to Triage once a verified caller has given it in two replies.** The opening counts as one. A number said twice in one reply counts once, and two different numbers do not add up. Before anyone is verified, nothing changes.
2. **The number stays only heard, and Triage may only refuse it.** Conversation ends the goal as `UNRESOLVED`, which already means "for an agent that may look it up". If the number turns out to be the caller's own, Triage does not read it: the desk could have read it back, so something is wrong, and a person takes over.
3. **A ticket number settles whose ticket it is.** A person the caller also named is neither confirmed nor looked up. Authority is checked against the requester on the ticket's routing record, as before. With no number, the person is still confirmed. A workspace is still confirmed either way.
4. **The caller hears why.** "I can only discuss a ticket with the person who raised it or their delegate. They can check it in the employee support app." The words are the same for a ticket that does not exist. `NeedEnding.ticket_refused` carries this, and is false unless set.

**Rejected:** marking the number as keyed in (it was not, and Triage could then read the ticket); refusing the first time (one misheard digit would refuse callers their own ticket); telling the caller sooner that the number is not theirs (it says that the ticket exists).

**Consequences**

- A caller whose own ticket is misheard the same way twice is refused, where they had three tries before. Both end with the same queue.
- The build set's callers accept only a name or an employee ID for the owner of somebody else's ticket (26 calls), though `docs/API.md` allows the employee number that the desk sends. The desk no longer asks on these calls. `evals/policy_set/make_policy_set.py` is still to be corrected.
