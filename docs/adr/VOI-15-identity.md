# Identity: verifying a phone caller

**Date:** 2026-12-24 · **Status:** Accepted by Dheepthi in the grilling session. Changed after code review. The team reviews it in the pull request. It builds on the [VOI-5 guard gateway](VOI-5-guard-gateway.md), the [VOI-8 orchestrator](VOI-8-orchestrator.md) and the [VOI-27 adapters](VOI-27-http-adapters.md).

**Context:** A phone caller has to approve a push before anything private is read or written. A third push, or any push after a denial, fails the authority gate. The gateway already counts pushes and blocks those. Identity decides what to send, what each answer means and what to report.

**Decision**

- **Identity only verifies.** The ticket also asks for the requester and delegate check, which is one shared rule in `domain/authority.py`. Triage applies it and the gateway enforces it. A second copy could disagree with the first.
- **No push without an agreed number.** Identity refuses a number that is only heard, even though the orchestrator checks too.
- **The number is looked up in the directory first.** The service counts a push for an unknown employee as an attempt, so none is sent and the caller is `not_verified`.
- **At most two attempts.** The second comes only after the service said it was unavailable. Nothing follows an approval, a denial, a lost answer or a 429.
- **A request that did not reach the service is repeated, up to three times,** with a short random wait that doubles. This covers a push that never left, the directory lookup and the status read. None of them uses an attempt, so an outage always leaves the caller their second one.
- **Conversation checks a keyed number against the directory before returning it (VOI-14),** with `may_read_back`, as it does for a heard one. Only Conversation can ask the caller again. Identity still refuses an unknown number.
- **One short wait before the second attempt,** set in `identity.retry_wait_seconds`. It is the last chance on the call, so a brief outage gets time to pass. Offline runs do not wait.
- **A lost answer is settled by reading the call's status once.** If it names this employee, they are verified. If not, or if the status still cannot be read, the result is `unavailable`, because we cannot tell a denial from a lost push.
- **An attempt is a push request the service received,** even if it answered that it was unavailable.
- **Conversation tells the caller about the push,** when it reads the number back (VOI-14): "E38763, is that right? If so, I'll send a push to your registered device." Identity never speaks.
- **`decision.md` entry 5 is treated as settled,** because VOI-5 enforces it. It is still marked Proposed, and the team is asked to accept it with this pull request.
- **`contracts/` does not change.**

**Rejected:** an authority method on Identity (a second copy of the rule, and a contract change); a separate announcement turn (a contract and orchestrator change for one sentence); exponential backoff (there is only one retry); an immediate retry (a brief outage would use up both attempts); the orchestrator asking for an unknown number again (Conversation has to check a heard number anyway, so one check covers both).

**Consequences**

- A caller who corrects their number after an outage is handed off, because the gateway allows the second attempt only for the same employee (VOI-5).
- A caller who gives another number after being verified stays the employee the service verified.
- Until VOI-14 checks keyed numbers, a mistyped one leaves the caller unverified for the call. No conversation with a keypad exists before then.
- VOI-6 brings retries for every external call. It should take over these, so that they do not stack.
- The caller hears silence while the push is out and during the wait.
- A push is lost after `service.read_timeout_seconds` (10 seconds). A real identity service may need longer for the caller to reach their phone.
