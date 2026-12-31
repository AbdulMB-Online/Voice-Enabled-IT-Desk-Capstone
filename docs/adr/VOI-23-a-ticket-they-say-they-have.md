# A ticket the caller says they already have

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fix. It builds on [their own request](VOI-23-their-own-request.md).

**Context:** Two of the client's development calls are status follow-ups that we filed as service requests.

- A verified caller was "calling about the access ticket I opened" for a workspace. Their open request already makes that a follow-up, unless they asked for access. "Access" is one of the `access_words`, so the desk asked for a level and a deadline before it gave the status.
- A caller asked where their request for a workspace was, and verification was unavailable. No record can be read then, so only the words can say what the call was about, and none of the `status_words` was said.

**Decision:** `triage.json` gains `own_ticket_phrases`, such as "my request" and "ticket I opened".

1. **For a verified caller the records still decide.** A phrase only stops an access word from counting as asking for access. With an open request for the workspace it is a follow-up on that request. With none, the level is asked for as before.
2. **For a caller whose records cannot be read, a phrase sets the case type** of the handoff to `status_followup`.
3. **Not with an access level, for someone else, or when part of what they said was withheld.** Those ask for something new, or may have.

**Rejected:** making the phrases a status need in `classify_need`. A verified caller who says "my request" about something new would then be handed off for a ticket that does not exist. The earlier record turned down status wording for the same reason.

**Consequences**

- An unverified caller who says "my request" about a new request is handed off as a status follow-up. The outcome and the queue are the same either way.
- The phrases are whole words in order, so "the ticket that I opened" is not one of them. More can be added to the file.
- The build set replays as before, 351 of 355, with the same turns per call: its callers ask for status with a status word or a ticket number.
- Run live with the labels, both calls now have the right case type, and the verified caller is given the status three turns sooner.
