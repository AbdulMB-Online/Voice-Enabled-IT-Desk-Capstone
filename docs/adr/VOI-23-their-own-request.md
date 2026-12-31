# Finding the caller's own request, and its deadline

**Date:** 2026-12-30 · **Status:** Proposed. It builds on [VOI-14](VOI-14-read-backs.md), [VOI-20](VOI-20-triage-status-access.md) and [VOI-26](VOI-26-full-evals.md).

**Context:** With a model that is always right, three build-set calls about the caller's own request still ended with a person. In two (S03, S19) the caller gave a deadline in the opening. It goes into the note, but the status path never read it back, so the Critic's code check refused the note. In one (S06) the caller had put in a request and lost its number. No status word was said, so the desk took it as new access and asked for a level until the tries ran out.

**Decision**

1. **A deadline is read back before a note on a ticket is proposed,** as it already is before a report. It is not asked about when no note will be proposed: a finished ticket, or a caller who said no to the note.
2. **A workspace named with no access level is a status follow-up when the caller has an open request for it.** `DESK-TRIAGE-2026` section 1 says that a status follow-up concerns an existing ticket. The caller's own tickets decide it, so no new wording is needed.
3. **Not when they asked for access, or when part of what they said was withheld.** Then the level is asked for as before. An opening that held a code is withheld, so nothing in it shows that the caller did not ask for access. Without this rule, seven calls in the `secrets` world that ask for access again were reported as status follow-ups.

**Rejected:** adding "request", "lost" and "number" to `status_words` (it fits one call's wording, and "put in a request for" also asks for something new).

**Consequences:** a caller who wants a second level on a workspace, names no level and uses none of the `access_words` is given the status of their open request. A second request for that workspace would not be submitted anyway (`DESK-ACCESS-2026` section 2).
