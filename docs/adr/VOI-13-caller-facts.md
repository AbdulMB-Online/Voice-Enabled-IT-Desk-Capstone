# Conversation: turning caller speech into facts

**Date:** 2026-12-24 · **Status:** Accepted for VOI-13. The team reviews it in the pull request.

**Context:** Conversation turns what the recognizer heard, often several guesses, into `CallFacts`. The catalog can only be searched by an exact piece of a name, needs three letters and returns ten results at most. A misheard name is often another real name: in CALL-B043 the first guess is "juniper plane", a real workspace, and the caller means Juniper Lane.

**Decision**

- **Names are looked up during the call.** Each word that could be part of a name is searched, in every guess. A word that finds nothing is shortened, down to three letters. A search that was cut off at ten is asked again with letters from the words that follow. Results are kept for the rest of the call, not for later calls: the guarded ports belong to one call, and an answer kept from another call would skip the check on which records this call has looked up. This follows `decision.md` entry 8 (load as needed), but narrows the search, because first letters alone miss names past the tenth result.
- **The model extracts, code decides.** The model returns the words said for each detail, never an ID. Code searches, scores and picks the record. [VOI-36](VOI-36-a-model-reads-unfamiliar-answers.md) amends this for an answer about how many people, which service or whose ticket that no rule can read: a model may then give a value, never an ID, for the caller to agree to.
- **The best match over all guesses is recorded as heard, never confirmed.** The score is the likeness of the names, ignoring spaces, times the recognizer's confidence. A minimum likeness applies before confidence. Runners-up stay inside Conversation, for when the caller says no.
- **Code answers first when we asked for one detail.** The model reads the opening, and any reply with meaningful words left over after the match. If no model answers, Conversation asks for one detail at a time.
- **All 12 slots are in VOI-13.** Keypad entry, corrections and read-backs are VOI-14.
- **A name that matches nothing is asked for twice more, then the call is handed off.** No policy sets a limit, so this is our choice. Since [VOI-14](VOI-14-read-backs.md) the goal counts the tries, not the reader.
- **`Need.statement` holds the caller's exact words.** Triage looks for words in it to tell a status check from a request, so a paraphrase could change the decision. Code rejects any extracted text that is not in one of the guesses.
- **The statement comes only from the likeliest guess**, or guesses if equally likely. An unlikely "status update" must not turn a request into a status check.
- **A building the caller puts in another site is unclear**, and so is a time on another day. The site decides incident matching, and the facts hold no day. Both also apply when the model copies out only half of it. A site named for another reason does not block the building, and "Friday" is today on a call that starts on a Friday.
- **A problem mentioned again is matched to the need we have**, by workspace or service, so one report is not worked twice.
- **A long phrase is found by its whole words, in one pass.** Comparing it with every run of words, as for names, took 45 seconds for 140 words and blocked every other call.
- **`Understood.degraded` tells the orchestrator that no model answered.** The trace alone is not enough, because an agent cannot read it.
- **A workspace given as the service records both.** The service comes from the workspace's own record.
- **An unclear number is left empty and asked for again.** This entry also said that new speech never overwrites an agreed detail. [VOI-14](VOI-14-read-backs.md) replaced that: a correction drops the old value at once, and is read back before use.
- **The model cannot settle what the caller ruled out or left open.** Its words are checked against the words around them, so a dropped "not", "or" or "after" is caught. It never changes what code read for the asked detail, and cannot use a less likely guess against a likelier one.
- **A likelier guess that is unclear stops the reading.** A less likely guess is not used to settle it.
- **`contracts/` does not change.** Conversation takes the current facts, the slot it asked about and the reply, and returns new facts with a higher revision. Only the orchestrator records them.
- **Conversation does not resolve a device.** Devices are private records it may not read, and the facts hold a device only by its ID. It passes on the caller's words, for an agent that may.
- **Two records with the same name are unclear**, so the caller is asked again rather than one being picked.
- **Tested in two layers.** The code path runs now on every spoken answer in the build set. The model's answers for the openings are recorded and replayed once VOI-7 exists, because a scripted answer for each call would only test itself.

**Rejected:** loading every name at startup (slow, and close to the bulk export the brief rules out); the model choosing or proposing IDs (names in the catalog could carry instructions); handing off whenever two names are close (the read-back settles it); `rapidfuzz` for now, because the standard library's `difflib` does the job on candidate lists this short.

**Consequences**

- A name misheard in its first three letters is found only through another of its words or another guess.
- A crowded first word with the next word misheard from its first letter ("Indigo Zone" heard as "Indigo Stone", with 28 Indigo workspaces) does not offer the right name. On two generated sets of unseen names this was 4 of about 830 spoken answers. The read-back gets a no, and asking again finds it.
- Sound-alike names can still rank first, so nothing may use a heard name before the read-back.
