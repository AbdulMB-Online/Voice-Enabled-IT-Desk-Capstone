# Triage: matching a shared problem to an incident

**Date:** 2026-12-23 · **Status:** Accepted by Sanket in the grilling session. Review by Abdul (LLM adapter, prompt loader, orchestrator) is still to come. It builds on [VOI-20](VOI-20-triage-status-access.md).

**Context:** DESK-TRIAGE-2026 section 3 matches a report to an open incident only when four things hold: a component the service depends on, the caller's current site, the same symptom, and open at the time of the call. Three are record lookups. The symptom is free text on both sides.

**Decision**

- **Symptom codes.** The `triage` model role sorts each description into one code from `symptom_codes` in `triage.json`, or `other`. The caller's words and each incident's title and summary are sorted separately, so one cannot steer the other. Code compares the codes, and a code we did not offer counts as `other`.
- **A fallback for faults outside the list.** When either side is `other`, the model is asked about the two descriptions themselves: `yes`, `no` or `unsure` (prompt `same_symptom`). This departs from the build plan, which compares codes only. Sanket agreed it; **Abdul and Dheepthi still need to**.
- **One match links.** Two matches hand off. With no match, an `unsure` also hands off, because it could be the same fault. Otherwise a new incident is opened.
- **Lost access has its own code,** `access_missing`. Without it the migration incidents would read as `other` and stop every new incident for that service at their sites.
- **The other three tests run first,** and no model is asked when no incident passes them.
- **Dependencies** are walked component by component through `CatalogReader`, skipping ones already seen. It does not need the graph to be loaded first (decision 8 is still open). VOI-9 can cache behind the same port.
- **A component that cannot be loaded** hands off, whatever else is visible: a second match could sit on the missing part.
- **Triage does not screen incident text.** The caller screen is built for speech and removed the symptom from service text ("VPN: connection drops after the token prompt"). **VOI-7 must screen all model input on the LLM path,** with a test that a password in incident text never reaches a model. Until then the only model is the scripted one, so nothing leaves.
- **A keyed count or deadline is read back** before use, because the write guard accepts only a confirmed one.
- **A heard symptom is used.** The caller cannot confirm free text. Service, scope and location must be confirmed, and the caller still says yes to the exact incident before any write.
- **Shared** means an affected count of 2 or more, including the caller. A count of 1 hands off until VOI-23.
- **No model, no decision.** A model failure hands off with `CANNOT_DECIDE`. The keyword-table fallback in the build plan is left to VOI-11. (VOI-11 dropped the table, and the reason is now `DEPENDENCY_DOWN`.)

**Left open**

- `symptom.v1.md` is pinned in `deskagent/prompts/prompts.lock` with its version and hash. The loader comes with VOI-7, which reads the lock and fills `{codes}` and `{text}`.
- How well a real model sorts symptoms is not measured. The build-set tests stand in the generator's own answers.
- `CallFacts` cannot say a caller is at no company site, so a missing location is asked for.
- The code list was taken from the kinds of fault the build set was generated with, so the build set cannot show how often a real fault falls outside it.
- An incident the desk opened itself names a service and no component, so it never passes the first test. In the mock service it is visible only within its own call, where the gateway already refuses a second incident for the same service. Against a real system, a later caller could get a duplicate.

**Rejected:** comparing descriptions only, with no codes (the codes feed the incident signals and the keyword fallback); a keyword table now (it would be tuned to build-set wording); `GraphReader.dependencies` (needs a loader that does not exist yet).

**Consequences**

- A fault outside the list is still matched, through one more model call per candidate. With no candidate it opens a new incident without one.
- A shared-problem call makes one model call for the caller and one per candidate incident.
- A caller's no to a link or a new incident writes nothing. No outcome fits it (G07), so the orchestrator handles it.

**Changed after review:** a partly loaded dependency walk no longer links, incident text is screened, keyed counts and deadlines are read back, and the prompt is pinned. After the PR review: the comparison fallback was added, and the screen moved from Triage to VOI-7.
