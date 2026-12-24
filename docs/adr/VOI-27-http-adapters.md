# HTTP adapters for the mock service

**Date:** 2026-12-23 · **Status:** Accepted. Review of the new errors by Dheepthi and Sanket is still to come.

**Context:** The service documents its own refusals, but not what to do when a connection drops after we have sent something. A verification push is the worst case: if the lost answer was a denial, a second push is a recorded violation.

**Decision**

- **A lost push is never sent again.** The adapter raises `VerificationOutcomeUnknown`. Identity (VOI-15) then reads the call's status: if the service names the caller as verified, carry on, and if not, hand off.
- **A lost write** raises `WriteAnswerLost`, a kind of `WriteOutcomeUnknown`, so the same look-before-retry rule covers it and the service's own 504.
- **A lost caller turn** raises `TurnOutcomeUnknown`. The agents decide what to do.
- **Never connected** means nothing was sent, so it is `ServiceUnreachable`.
- **No usable answer is never a success.** An unknown error or a reply we cannot read counts as lost for anything we sent, and as `UnexpectedReply` for a read.
- **Circuit breakers (VOI-6) count `TransportFailure`** and nothing else. The four errors above are kinds of it. The service's scripted 503, 504, 403 and 429 are not.
- **Timeouts are here, retries are not.** The connect and read timeouts are in `base.yaml`. The adapter sends each request once. *(Changed by [VOI-6](VOI-6-resilience.md): the adapter retries reads. Everything else is still sent once.)*
- **`httpx`** is the HTTP library, imported only in `adapters/`. It ignores proxy variables, so private records go only to the service's own address, and its request log is off, because that log prints employee numbers.
- **The same contract tests** run against the fake and against `tools/runtime.py`. Another test reads the build set through both and compares the answers.

**Rejected:** treating a lost push as an outage, which allows one more push; handing off without reading the call's status, which loses callers who did approve.

**Consequences**

- **Restarting a call wipes a denied push** in the service. The adapter does what it is told, so the queue runner (VOI-8) must never restart a call.
- Authority checks stay in the guard gateway (VOI-5). Connecting the adapters to the app is VOI-8.
