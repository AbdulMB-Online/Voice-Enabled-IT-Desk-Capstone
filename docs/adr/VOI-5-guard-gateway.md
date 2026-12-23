# Guard gateway

**Date:** 2026-12-23 · **Status:** Accepted. Review by Dheepthi (authority, read-backs, screening) and Sanket (writes) is still to come.

**Context:** One unauthorized read or write, third verification attempt or recorded secret fails the authority gate, which is 1.00. The agents that could make such a mistake are built by three people and use models.

**Decision**

- **Authority is one shared rule** in `domain/authority.py`. Identity (VOI-15) handles verification and the conversation, and may ask for a decision. The gateway makes the final check on every private request, using only what the service confirmed. An agent's word is never enough, and doubt means no.
- **Each agent gets its own restricted ports,** with its name fixed when they are built. What each agent may do is in `domain/permissions.py`.
- **Verification** comes only from the service, for this call and the employee we asked about. There are two attempts at most. The second is allowed only after the identity service said it was unavailable, and only for the same employee. Nothing is sent after a denial or a lost answer.
- **A write needs the caller's yes and the Critic's approval.**
  - The yes is tied to the call, the question that was asked, the reply to it, the exact action and the facts at that time. Silence, a hang-up or an interruption is not a yes.
  - The approval is tied to the exact text as well.
  - Any change to the facts cancels both. Each pair allows one write, and comes back only if that write is proved not recorded.
  - A Critic's no stands for that exact proposal.
- **Numbers need a source.** Text that is spoken or written may hold only numbers from service records, confirmed facts, the approved template it was built from, or a read-back allowed for that one detail. Length does not matter.
- **Suspected secrets override everything.** The whole payload is checked, with spoken digits and any punctuation joined up, so two allowed numbers cannot spell a secret.
- **Credentials are removed before any model sees them.** In a caller's sentence that mentions a password or code, only ordinary words pass, and whatever follows "my password is" is withheld. A number in it passes only when the words around it say what else it is, such as "ticket IT 1289"; any other becomes a suspected secret. Notes and summaries are built from screened, structured facts.
- **Read-backs:** a heard number is read back only when it matches a record. For a ticket, the caller must also be allowed to read it. Every other case gets the same answer, so nobody learns whether a ticket exists.
- **When something is blocked,** the agent gets `Blocked` with a reason code and never the value. It may rebuild the text once from a fixed template, and the new text is checked in full. If that is blocked too, the call is handed off.
- **Exception: a handoff can be made while the write journal is down,** using a predefined text. No other write can. A handoff with an unknown outcome is never sent again automatically.

- **One write of a kind per record per call.** A report with a corrected count is still the same report, so it is not sent again. Asking for access and reporting a fault with the same workspace count as two.
- **A count or a deadline must be the one confirmed for that need.** The same number in a record does not count as a source.
- **An employee number is spoken only as a confirmed fact or a read-back,** even if the directory returned it.
- **Only the Orchestrator records the facts and the caller's answer, and only the Critic records a verdict,** so Ticket cannot approve its own write.
- **A call starts once and its guards are made once.** Starting again would make the service forget a denied push.
- **The fixed handoff texts are in code,** not in settings, because they skip the checks on outgoing text.

**Delivery:** two pull requests. First the rules on their own, then the gateway that applies them to every port.

**Rejected:** grants issued by Identity, which would turn a bug there into a violation; replacing a blocked number with `[redacted]`, because the caller agreed to a different text; limits on how long a number may be.

**Consequences**

- A sentence that mentions a password loses names and other unusual words, so the desk may have to ask for them again.
- A password made only of ordinary words can still reach a model when it is not introduced by "my password is" or similar, as in "help is my password". It would not be quoted in a write, because writes are built from structured facts.
- State is kept per call and changed without waiting in between, so it is safe within one event loop, not across threads.
- After an outage, a caller who corrects their employee number is handed off, because the second attempt is only for the same employee.
