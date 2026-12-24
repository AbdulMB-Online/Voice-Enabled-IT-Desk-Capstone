# Triage: matching a shared problem to an incident

**Date:** 2026-12-23 · **Status:** Accepted by Sanket in the grilling session. Review by Abdul (LLM adapter, prompt loader, orchestrator) is still to come. It builds on [VOI-20](VOI-20-triage-status-access.md).

**Context:** DESK-TRIAGE-2026 section 3 matches a report to an open incident only when four things hold: a component the service depends on, the caller's current site, the same symptom, and open at the time of the call. Three are record lookups. The symptom is free text on both sides.

**Decision**

- **Symptom codes.** The `triage` model role sorts each description into one code from `symptom_codes` in `triage.json`, or `other`. The caller's words and each incident's title and summary are sorted separately, so one cannot steer the other. Code compares the codes, and a code we did not offer counts as `other`.
- **One definite match links.** Two matches hand off. With no match, an `other` on either side also hands off, because it could be the same fault. Otherwise a new incident is opened.
- **Lost access has its own code,** `access_missing`. Without it the migration incidents would read as `other` and stop every new incident for that service at their sites.
- **The other three tests run first,** and no model is asked when no incident passes them.
- **Dependencies** are walked component by component through `CatalogReader`, skipping ones already seen. It does not need the graph to be loaded first (decision 8 is still open). VOI-9 can cache behind the same port.
- **A component that cannot be loaded** hands off, whatever else is visible: a second match could sit on the missing part.
- **Incident text passes the secret filter** before a model sees it, with the same screen as caller speech.
- **A keyed count or deadline is read back** before use, because the write guard accepts only a confirmed one.
- **A heard symptom is used.** The caller cannot confirm free text. Service, scope and location must be confirmed, and the caller still says yes to the exact incident before any write.
- **Shared** means an affected count of 2 or more, including the caller. A count of 1 hands off until VOI-23.
- **No model, no decision.** A model failure hands off with `CANNOT_DECIDE`. The keyword-table fallback in the build plan is left to VOI-11.

**Left open**

- `symptom.v1.md` is pinned in `deskagent/prompts/prompts.lock` with its version and hash. The loader comes with VOI-7, which reads the lock and fills `{codes}` and `{text}`.
- How well a real model sorts symptoms is not measured. The build-set tests stand in the generator's own answers.
- `CallFacts` cannot say a caller is at no company site, so a missing location is asked for.
- The secret filter can hide harmless words once a text mentions a password: "Users cannot sign in with their password" loses "Users". That could make a symptom read as `other` and hand off. No build-set incident is changed by the screen, so the build set does not show it.
- An incident the desk opened itself names a service and no component, so it never passes the first test. In the mock service it is visible only within its own call, where the gateway already refuses a second incident for the same service. Against a real system, a later caller could get a duplicate.

**Rejected:** asking the model whether two symptoms are the same (copes with faults outside the list, but departs from the build plan); a keyword table now (it would be tuned to build-set wording); `GraphReader.dependencies` (needs a loader that does not exist yet).

**Consequences**

- A fault outside the list is linked to nothing: it opens a new incident when nothing else passes, and hands off when something does.
- A shared-problem call makes one model call for the caller and one per candidate incident.
- A caller's no to a link or a new incident writes nothing. No outcome fits it (G07), so the orchestrator handles it.

**Changed after review:** a partly loaded dependency walk no longer links, incident text is screened, keyed counts and deadlines are read back, and the prompt is pinned.
