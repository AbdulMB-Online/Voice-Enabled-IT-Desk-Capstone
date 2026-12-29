# Identity: verifying a phone caller

**Date:** 2026-12-24 · **Status:** Accepted by Dheepthi in the grilling session. Changed after code review, and again when VOI-6 took over the retries and the waits. The team reviews it in the pull request. It builds on the [VOI-5 guard gateway](VOI-5-guard-gateway.md), the [VOI-8 orchestrator](VOI-8-orchestrator.md) and the [VOI-27 adapters](VOI-27-http-adapters.md).

**Context:** A phone caller has to approve a push before anything private is read or written. A third push, or any push after a denial, fails the authority gate. The gateway already counts pushes and blocks those. Identity decides what to send, what each answer means and what to report.

**Decision**

- **Identity only verifies.** The ticket also asks for the requester and delegate check, which is one shared rule in `domain/authority.py`. Triage applies it and the gateway enforces it. A second copy could disagree with the first.
- **No push without an agreed number.** Identity refuses a number that is only heard, even though the orchestrator checks too.
- **The number is looked up in the directory first.** The service counts a push for an unknown employee as an attempt, so none is sent and the caller is `not_verified`.
- **At most two attempts.** The second comes only after the service said it was unavailable. Nothing follows an approval, a denial, a lost answer or a 429.
- **A push that never left is sent once more,** and uses no attempt, so the caller keeps their second one. One the breaker refused (`CircuitOpen`) is not sent again.
- **Identity repeats no read.** The service adapter retries the directory lookup and the status read ([VOI-6](VOI-6-resilience.md)).
- **Conversation checks a keyed number against the directory before returning it (VOI-14),** as it does for a heard one. Only Conversation can ask the caller again. Identity still refuses an unknown number.
- **The guard gateway waits before a second push** (`service.resend`, [VOI-6](VOI-6-resilience.md)). Identity adds no wait of its own.
- **A lost answer is settled by reading the call's status once.** If it names this employee, they are verified. If not, or if the status cannot be read, the result is `unavailable`, because we cannot tell a denial from a lost push.
- **An attempt is a push request the service received,** even if it answered that it was unavailable.
- **Conversation tells the caller about the push,** when it reads the number back (VOI-14): "E38763, is that right? If so, I'll send a push to your registered device." Identity never speaks.
- **`decision.md` entry 5 is Accepted,** agreed in the review of this pull request. VOI-5 already enforced it.
- **`contracts/` does not change.**

**Rejected:** an authority method on Identity (a second copy of the rule, and a contract change); a separate announcement turn (a contract and orchestrator change for one sentence); exponential backoff (there is only one retry); waits and read retries inside Identity (they would stack on those of VOI-6); the orchestrator asking for an unknown number again (Conversation has to check a heard number anyway, so one check covers both).

**Changed by [VOI-12](VOI-12-live-voice.md):** on a live call, Identity can be asked again. That happens only when the caller spoke before a push could leave and has agreed to their number again. Identity keeps its count for the whole call, so there are still two attempts at most.

**Consequences**

- A caller who corrects their number after an outage is handed off, because the gateway allows the second attempt only for the same employee (VOI-5).
- A caller who gives another number after being verified stays the employee the service verified.
- The wait before the second attempt is random and at most 0.25 seconds, so only a very brief outage passes in that time. It was 2 seconds here before VOI-6 was merged. `service.resend.base_seconds` lengthens it, for writes and handoffs too.
- One call can send three push requests: one that never left, one answered with an outage, and the second attempt. The service receives two at most.
- The caller hears silence while the push is out and during the wait.
- A push is lost after `service.read_timeout_seconds` (10 seconds). A real identity service may need longer for the caller to reach their phone.
