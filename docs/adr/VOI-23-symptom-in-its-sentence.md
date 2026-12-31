# The symptom is sorted in the sentence it was said in

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fixes. Review by Sanket (Triage) is still to come. It builds on [VOI-22](VOI-22-incident-matching.md) and [asking what goes wrong](VOI-23-asking-what-goes-wrong.md).

**Context:** Triage sorted and compared the words the reading model copied out as the symptom. Cut out of their sentence they can lose what they are about: "just stays waiting" was sorted as slow, not as a job that is never processed, so no article fitted and a ticket was proposed with no steps tried. And the `symptom` model was swayed by a product's name: "I cannot get Badge Print to start, it errors straight away" was sorted as a print job not processed, five times in five.

**Decision**

1. **The caller's whole sentence is sorted and compared when the copied words are part of it.** An answer to "what goes wrong" is not part of the first sentence, and stands alone.
2. **`symptom` v3 adds one sentence:** a name can hold a word such as print, mail or meeting, which says what the product is for and not what goes wrong with it.

**How it was judged** (2026-12-31, on the Azure model, about USD 0.30)

- Of 105 build-set callers whose symptom is part of a longer sentence, sorting the sentence changed the result for four: the call above, and three that otherwise need the extra question. None got worse.
- v3 and v2 were both asked afresh about all 224 symptom texts. v3 differed on 10: eight from `other` or a wrong code to the right one, one the other way. v2 differed from its own recorded answers on 6, so that is the noise.

**Rejected:** asking the comparison model whenever two listed codes differ ([the measurement](VOI-10-failed-steps-and-the-critic.md)); a gloss for each code in the prompt (the codes are config, and the prompt would have to follow them).

**Consequences**

- Every recorded answer to `symptom` v2 is out of date. Each symptom question the build set leads to was asked again.
- A need that was kept as the caller's whole opening, with two problems in it, is sorted as that whole opening.
- The model's answer still varies. Live, the call with the product's name passed in three runs of four.
