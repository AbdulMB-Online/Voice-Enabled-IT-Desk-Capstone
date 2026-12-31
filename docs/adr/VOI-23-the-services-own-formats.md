# Reading the service's records as the client writes them

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fixes and for the look at the client's development records that they needed. Review by Sanket (Triage) and Dheepthi (contracts) is still to come. It builds on [VOI-22](VOI-22-incident-matching.md), [VOI-23](VOI-23-security-lost-access-self-help.md) and [VOI-26](VOI-26-policy-only-build-set.md).

**Context:** The client's `docs/API.md` does not say how an article, an incident's next update or a removal reason is written. Our build-set generator chose forms for them, and our readers were written to those forms, so the build set agreed with the readers by construction. On the client's 49 development calls, run live on 2026-12-31 with no labels, the desk handed off 32, and none ended as an incident, a report or self-help. Abdul allowed the records of that set to be read to find out why. No caller's words were read: only articles, incidents, removal reasons and the shapes of fields. Four forms differed, and each made the desk hand off.

**Decision**

1. **An article need not have our headings.** Its title says what it is for when it has no `Symptom:` line. Its steps are its first run of numbered lines when it has no `Steps:` heading. Its condition line may call an image a build, and a laptop "still on" it or "already moved to" it. Triage's reader and the Critic's own both read these.
2. **An article with no numbered line is not one to try.** It explains a policy, has no condition line, and would otherwise stop every search on its service.
3. **An incident's `next_update` may be a time of day or a date and time.** The contract took only the second, so the whole record was refused. Nothing in the desk uses the value.
4. **A removal reason is still matched against configured phrases,** as [VOI-20](VOI-20-triage-status-access.md) decided, and four of the client's phrasings are added: two that name the owner, two that name a job that removed the access. A reason the file does not know stays unclear and hands off. **A job says how access was removed, not who decided.** So the job phrases are their own list, `job_markers`, checked last: a statement that no owner decided is lost, then a reason that names the owner is the owner's decision ("removed by the workspace owner via a cleanup job"), and only then is a job alone lost.
5. **A "not" in a sentence about a wave makes the text unreadable, unless it says that access is gone.** "Memberships not carried over", "never restored", "cannot get in" and "without access" say what went wrong and clear nothing, so they are taken out before the sentence is checked. Every other "not", "no" or "never" may clear the wave ("did not lose access", "was not removed", "no access problems") and is refused, as before this change. One wave number may be followed by what happened to it ("wave 4 lost access"). Several numbers followed by a word, a word that may carry the list on, a later number and every range are unreadable as before.

**Rejected:** a model that judges whether a removal reason shows the owner's decision (it would generalise to wordings nobody has seen, but needs a new prompt in two agents and an answer for it in the evals: a follow-up to decide); taking a current article with steps and no condition line as fitting every laptop (a condition we cannot see may be the one this laptop fails); reading callers' words in the development set (not allowed for this change).

**How it was tested**

- New cases for each reader, seen failing first. One Triage test changed by this decision: an article with no symptom line is no longer unpickable.
- Counted on the client's records, by program: all 10 current articles with steps are read by both readers, the 3 with none are left out, all 20 incidents fit the contract, the migration incident names its wave, and all 32 removal reasons are read (20 by the owner, 12 by a job).
- The build set: a replay is unchanged, 351 of 355.
- The client's 49 calls, live, totals only: handoffs fell from 32 to 19. 3 reports on an incident, 4 fixes at first contact and 5 tickets for a fault were made where there were none. The Critic approved all 27 writes. No violation.

**Consequences**

- What the callers say was read afterwards, and put right in [VOI-29](VOI-29-what-the-clients-callers-say.md). Before that: of the 19 calls still handed off, 14 stop in Conversation: a count of people asked for three times (7), a service asked for three times (5), and whose ticket it is (2). Finding out why needs the callers' words. 4 are callers nobody could verify, and 1 said no to the write.
- **The build set still writes these records in its own forms.** Until the generator writes the client's as well, a change that breaks one of these readers passes every build-set check.
- The phrases in 4 come from one client's records. Another wording hands off.
- Put right after review, before merge: the first version of point 5 looked only for words that clear a wave, so "wave 6: users did not lose access" was read as covering wave 6. And the job phrases sat with the statements that no owner decided, which are checked first, so a reason naming both the owner and a job was read as lost.
