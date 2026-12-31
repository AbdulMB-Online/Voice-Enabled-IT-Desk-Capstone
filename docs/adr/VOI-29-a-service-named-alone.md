# An opening that names only a service

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fix. It builds on [what the client's callers say](VOI-29-what-the-clients-callers-say.md), which takes one word of a service's name only in an answer to "which service is it".

**Context:** On one of the client's development calls the caller said "uh hi" and one word of a service's name, then nothing more. The label files the handoff as an incident. We filed it as a service request: the need had no service, so nothing said what the call was about. The model picked the word out as the service in three of five tries and found no need in the other two. Either way code dropped it, because in an opening it accepts only a whole name.

**Decision:** When an opening is the only need, holds no other detail, and says a word of one service's name and nothing else, that service is recorded as heard.

- "Nothing else" means the configured ordinary reply words (greetings, hesitations, "I", "my") and "the", "our", "its" and "about". The name search's filler words are left out of that, because "need", "access" and "withheld" are among them.
- Every guess of the recognizer has to say nothing else.
- A workspace that fits wins, as in an answer: its name can hold a word of a service.
- It does not matter whether the model read the opening, read no need in it, or gave no answer.

**What does not change:** an opening that says more, such as "the mail will not open" or "I need the mail", is read as before, and the caller is asked which service it is. A service that is only heard is read back by its whole name before anything uses it.

**Rejected:** taking one word of a name from any words the model picks out as the service. It would change what is asked on every call whose opening names a service loosely, and the build set cannot show what that does.

**Consequences**

- Such a need is an incident for Triage, so a handoff before the caller is verified has that case type. No gate measures the case type.
- A verified caller who says only "the vpn" now hears the service read back and is asked what goes wrong. Before, they were asked for a workspace.
- The build set replays as before, 351 of 355, with the same turns per call: none of its openings is only a word of a service.
