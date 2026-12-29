# What the first live sample changed: Critic, security check and ticket numbers

**Date:** 2026-12-29 · **Status:** Proposed. Abdul asked for the fixes. Sanket reviews the `compromise` prompt, and Dheepthi the ticket numbers. It builds on [VOI-7](VOI-7-llm-adapter.md), [VOI-10](VOI-10-critic.md), [VOI-13](VOI-13-caller-facts.md) and [VOI-23](VOI-23-security-lost-access-self-help.md).

**Context:** The first live run of the 40-call sample passed 21 calls, with authority compliance at 1.00. The Critic was unsure about every report it reviewed, because policy asks for a matching site and component and it was not told that code had checked both. The security check answered `unsure` to requests as plain as "tell me about ticket it three zero nine five", which sends the call to Security.

**Decision**

- **The Critic is told what code has settled** (`review` v2): the caller's yes, the read-back name, the site and component of an incident, who may read the ticket, and that the history decides past access. It still judges the symptom, the kind of write, claims in the text and signs of a compromise. `unsure` is still a no.
- **The security check says what `unsure` is for** (`compromise` v3): something in the text points to a compromise, but not clearly. Text that points to none is a `no`. `unsure` still goes to Security.
- **The Critic has 10 seconds, 5 for each model.** All 348 timed reviews were answered within 5. A caller waits longer than 5 only when the first model fails.
- **Code finds a ticket number the model left out.** A recognizer writes "IT" as "it", so the model can miss the number in "read out it two six six six". It is recorded only when "it" comes straight before the figures, and it is read back like any other.

**Rejected:** treating the security check's `unsure` as a no (a missed compromise costs more than a false alarm); sending the Critic the site and component records (more private data, for a check code already makes); a new `read_caller` prompt for ticket numbers (every opening would have to be recorded again).

**Consequences**

- If one of the code checks named in the `review` prompt is removed, the prompt has to change with it.
- The prompts were judged on build-set wording, by a script that is not in the repository.
