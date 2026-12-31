# Conversation: read-backs, corrections and the keypad

**Date:** 2026-12-24 · **Status:** Accepted by Dheepthi in the grilling session. The team reviews it in the pull request. It builds on [VOI-13](VOI-13-caller-facts.md), the [VOI-5 guard gateway](VOI-5-guard-gateway.md) and the [VOI-8 orchestrator](VOI-8-orchestrator.md). [VOI-34](VOI-34-model-reads-unclear-replies.md) amends how unclear replies are read.

**Context:** VOI-13 turns speech into facts that are only heard. Nothing may use them until the caller agrees, and nothing may be written without a clear yes to that action and target. `DESK-VOICE-2026` asks for one question at a time, under 40 words, a read-back of names and numbers, the keypad when a number is not recognized, and that a corrected detail is used from then on.

**Decision**

- **Rules decide what is a yes, never a model.** The build plan had the model read it first. A model that hears a yes in "yes, but contributor" would cause an unconfirmed write, so it may only pick out what the caller changed. A mixed answer, "okay" alone, or guesses that disagree are not a yes.
- **A yes to a read-back may be in words that no rule knows; a yes to a write may not.** People agree in endless ways, so a list always misses some. A reply that no rule can read counts as a yes to a read-back if it is short, was not said over the question, and holds nothing that denies, doubts, asks, sets a condition, corrects, brings news or asks us to wait or speak differently, no number, and no word that is in, or close to one in, the name of a workspace, service, place, person or access level. This is freer because nothing is written, and the write question names the action and target again and still needs a listed yes. Added after review: in a world with unseen wording, every call was handed off.
- **Such a yes counts only at the second read-back, for every detail.** One remark that no rule can read may be anything: "one moment" and "slow down" confirmed a detail when once was enough, and a push cannot be taken back. The second read-back says "Please say yes or no", so a caller who then says nothing against the value has been asked plainly. At first this held only for the employee number; it was widened in review (Abdul), together with the close words, the people and the levels above. It costs under one turn a call in unseen wording, and no outcome.
- **An interruption is never a yes, but can be a no or a correction.** The question was not heard to its end.
- **A correction drops the old value at once.** The new one is only heard, so it is read back before use, and the higher revision cancels any earlier yes. This replaces VOI-13's rule that an agreed detail is kept. The agreed employee number is the exception: a push was sent for it, and `DESK-AUTH-2026` allows no other number after a denial.
- **The keypad comes after the first failure,** not up front and not after two. A caller who cannot use it goes back to voice without losing a try. A keyed employee number has to exist in the directory.
- **A plain no to a name offers the closest other match once.** A misheard name is often another real one, and the second guess is often right. For a number it is the keypad instead.
- **Each value turned down and each unusable answer costs one try.** The goal carries the number of tries, so the separate count in the reader (`reask_limit`) is gone.
- **"Not the right one" is not a plain no.** Nothing is written, and the caller is asked once which one they mean. If they name no other, it counts as a no.
- **An unclear answer to a write is asked once more, then a person takes over.** A second unclear answer is not recorded as a no, because the caller did not say one.
- **The write question holds the action, the target and what the caller gave that goes in the record:** level, deadline and count. The approver is left out: the caller did not choose them. So is a deadline that was only heard.
- **A caller without the ticket number goes to a person.** Asking again would not find it, and the ticket cannot be guessed.
- **A number that cannot be read back gets the same words whatever the reason,** so nothing is given away about somebody else's ticket. Once keyed in, a ticket number goes to Triage unread, so it is refused for the proper reason. **Changed on 2026-12-30:** so does one that a verified caller gives in two replies ([VOI-23](VOI-23-anothers-ticket.md)).
- **What is said is in a config file,** checked at startup to stay under 40 words with the longest names filled in.
- **The guard accepts a confirmed time the way it is said.** Facts hold 16:30 and the desk says "4:30 pm". The minutes are always said, so a bare "4" never becomes a known number.
- **`contracts/` does not change.**

**Rejected:** the model and the rules both having to agree on a yes (the rules alone are stricter and need no model); asking which value is right after a correction (the caller just said); replacing the old value only after the new one is agreed (the old one is known to be wrong); offering every close match (too much to hear at once); naming the approver in the question; taking an unlisted yes the first time it is given (a request to wait would confirm the detail); adding each missed phrase to the list (it hides the problem and spends the held-back wording); letting a model read the yes (none is connected before VOI-7, and the desk has to work when every model is down).

**Consequences**

- A short remark that neither agrees nor objects, such as "the big one", can confirm a detail that was read back, when it is given twice. So can a value in words the desk has no name for: "write" for an access level, "tomorrow" for a time, or a building that is not in the catalog. The write question is then the check. A call that only reads something has no such second question.
- A write still needs a listed yes, so an unlisted one is asked again and then goes to a person. Some refusals ("please refrain") are also only unclear, which writes nothing.
- `tests/component/test_fresh_world.py` runs a world of held-back wording. Its phrases must never be copied into the code, the config or a test.
- A real yes with other words in it is asked again, which costs a turn.
- A caller who corrects a detail to a wrong value has to correct it again.
- Until VOI-16, one silent turn hands the call off, and words that nothing could read are not kept, also when they hint at a compromise.
- Until VOI-7 no model reads the opening, so details are asked for one at a time and one said only in the opening can be missed.
- Until VOI-10 the stand-in Critic refuses every write, so whole calls that write are proven only in tests.
