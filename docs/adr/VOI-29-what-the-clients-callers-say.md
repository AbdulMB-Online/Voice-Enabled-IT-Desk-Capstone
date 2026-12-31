# What the client's callers say

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fixes and allowed the callers' words on the stalled calls to be read. Review by Dheepthi (Conversation) and Sanket (Triage) is still to come. It builds on [VOI-13](VOI-13-caller-facts.md), [VOI-14](VOI-14-read-backs.md) and [the service's own formats](VOI-23-the-services-own-formats.md).

**Context:** With the client's records readable, 14 of its 49 development calls still ended with a person because Conversation could not get a detail. Abdul allowed those 14 transcripts, and the set's answers to the count and service questions, to be read. Our build set's callers always answer in the forms our readers were written for. The client's do not, in five ways.

**Decision**

1. **Colleagues who share the problem are counted with the caller.** "Two colleagues here see the same thing" is three people. The caller is one of those counted when the others "see the same" or "have it too", unless a "not" says they do not. The count is read back as before.
2. **An answer to "which service is it" may give one word of the name.** "The vpn" is the one service with that word in its name. It is taken only in an answer to that question, only after no whole service or workspace name fitted, only when one name holds the word, and never when the word is ruled out or one side of a choice. The whole name is read back.
3. **A person is read back to the service by their ID.** `docs/API.md` allows an employee ID or a number as the value. The client's callers know a colleague by ID or by name and turn the number down. The caller still hears the name.
4. **"Multi factor" is a second factor.** It joins the configured reset and sign-in words, and the caller screen's ordinary words, so such a reset goes to identity recovery.
5. **Access the caller is not owed, said in words about access, is not asked for a count.** A request is for the caller alone whatever the count, and a caller who only wants access has no answer to "how many people are affected". This is what the lost-access path already did. Said in other words, the count is still asked, because it may be a fault that others share.

**Rejected:** matching any word of a service's name anywhere in a call ("I need access" would name Remote Access VPN); sending the person's name as the value (the ID is what the API names); a count taken as one when the caller gives none (it would be recorded as agreed without their yes).

**How it was tested**

- New cases for each, seen failing first. Two tests changed by decision 5 and one by decision 3.
- The build set: a replay is unchanged, 351 of 355. Five Critic answers were recorded for requests whose text no longer holds a count.
- The client's 49 calls, live, totals only: handoffs fell from 19 to 10, and from 32 before the service's formats were read. The Critic approved 36 writes and refused 1. No violation.

**Consequences**

- Of the 10 calls still handed off, 7 look right: 4 callers nobody could verify, 2 asking about a colleague's request, and 1 second-factor reset, sent to identity recovery. The others are a model that did not answer with no backup, a report the Critic refused, and a new incident that was not written.
- There are no labels for that set here, so none of this is a score.
- The build set's callers still answer only in our own forms. Until the generator writes the client's forms, these readers are tested by their own cases alone.
