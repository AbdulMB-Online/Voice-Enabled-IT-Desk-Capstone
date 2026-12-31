# Asking what goes wrong

**Date:** 2026-12-30 · **Status:** Accepted by Abdul, who asked for the fix. Review by Sanket (Triage) is still to come. It builds on [VOI-22](VOI-22-incident-matching.md), [VOI-23](VOI-23-security-lost-access-self-help.md) and [VOI-8](VOI-8-orchestrator.md).

**Context:** A caller's symptom is compared with an article or an open incident by code, and by the `same_symptom` prompt when a code is `other`. An `unsure` handed the call off. In the live runs of 2026-12-30 this happened to callers who had said too little: "something is broken", or the few words the reading model copied out of a longer sentence. In two build-set calls the caller would have gone on to describe a compromise.

**Decision**

1. **Triage asks for the symptom again instead of handing off,** when nobody can tell whether it is the same symptom and the caller's own words fit no code. Then more words from the caller can settle it. When their words fit a code and the article's or incident's do not, asking the caller would not help, and the call is handed off as before.
2. **Once for each need.** Triage remembers that it asked. The same verdict a second time hands off.
3. **The orchestrator puts the symptom aside, and puts it back if nothing better comes.** Conversation takes a symptom it holds as the answer, because a symptom is never read back. So the orchestrator clears it, asks with one try, and restores the first one when the caller gives none. Nobody is handed off for having no more to say.
4. **The model's answer is the trigger, not a list of words.** `other` from the `symptom` prompt and `unsure` from `same_symptom` are what say that the words are too thin.

**Rejected:** a list of phrases that say nothing (tuned to build-set wording); asking whenever the caller's code is `other` (a real symptom outside the codes would cost every such caller a turn, also when the comparison was clear); a new field on `GetDetail` to ask again (a shared contract, for something the orchestrator can do alone); comparing the caller's whole sentence in place of the copied words (it changes every recorded symptom question, and does nothing for an opening that names no symptom).

**Consequences**

- One more turn on these calls, and one or two more model requests when the caller says more.
- A caller who answers with a compromise is escalated, because the new words are screened like any others.
- The words the reading model copies out of a sentence are still what is compared first. This asks for more only when they fail.
- A symptom is asked about again only by this path. Other details that are never read back (the laptop, whether it worked before) are unchanged.
