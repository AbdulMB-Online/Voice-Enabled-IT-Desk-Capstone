# Timeouts, retries and circuit breakers

**Date:** 2026-12-24 · **Status:** Accepted by Abdul in the grilling session. Review by Dheepthi and Sanket is still to come: the new trace event changes a shared contract, the gateway's wait comes before a second push (Identity) and a second write (Ticket), and Ticket needs one small change.

**Context:** Decision 5, [VOI-27](VOI-27-http-adapters.md) and the build plan (Engineering standards 3 and 12) already fix three things: only reads are retried, a library's own retries are off, and a breaker counts transport failures and never the service's scripted 503, 504, 403 or 429. They do not say where the code sits, what an open breaker does to a call that still has to be handed off, or how a queue of calls survives a short outage.

**Decision**

- **Where it sits.** `resilience/` holds the backoff, the retry, the deadline and the breaker, with no vendor code. The service adapter applies them at the one place it sends: `ServiceClient.get` retries reads, and `ServiceClient.post` is never retried and only reports its result to the breaker. Nothing above the adapter retries a read, so retries cannot stack. This replaces VOI-27's "the adapter sends each request once".
- **What the breaker counts.** Each request counts once, classified as in VOI-27. A read counts once however many attempts it took, by how it ended after its retries.
  - A `TransportFailure` is a failure.
  - A record or a documented refusal is an answer, and shows the service can be reached.
  - A reply to a read that we cannot understand (`UnexpectedReply`) is neither. It is not a failure, and it is never a sign of recovery: it does not clear the failures counted so far, and it does not close an open breaker.
- **When it opens.** After 5 failures in a row, at once. Or when at least half of the last 20 counted requests failed, and only once 20 have been counted. It stays open for 30 seconds. All three numbers are settings (build plan, standard 12).
- **An open breaker refuses** reads, pushes, record writes, call starts and ordinary turns without sending them.
- **A refused request raises `CircuitOpen`.** It is a local refusal: nothing was sent. It is never counted as a failure, and no retry or backoff follows it. Ticket and the orchestrator hand off after it without sending again. Only the start of a call is sent later, once the service has answered a probe. It is a kind of `ServiceUnreachable`, so the clean-up for a request that never left still applies: the approvals are given back and the call is not marked as started.
- **A handoff and a call's closing turn are always sent,** because they are the fallback and go to the same service. They keep their timeouts and send limits, and they still pass through the guard gateway: only the breaker's refusal is skipped. The breaker still sees their results, but while it is open they neither close it nor make the open period longer. A handoff that could not be confirmed is never reported as made.
- **Only a read can be the probe, and only a probe closes the breaker.** After the open period one read is let through. If it gets an answer, the breaker closes. If it fails, or its reply cannot be understood, the breaker stays open for another full period. Pushes, writes, call starts and ordinary turns stay refused until then, because a lost push is final for its call and a lost write is unknown.
- **Calls not yet started wait** for the service to answer again. The queue runner sends the probe itself: a status read for the next waiting call. No call is started to see whether the service is back.
- **A call whose start never left waits too,** and is then started, within the same budget. This covers the calls that run into an outage first. While the breaker is still closed they pause between tries with the resend backoff. A start whose answer was lost may have arrived, so it goes to recovery and is never sent again.
- **One waiting budget for one outage,** 5 minutes by default, shared by every worker. It starts when the breaker opens. When it ends, every call not yet started is left unfinished for `--recover`, and the run is reported as not completed. A later outage gets a new budget.
- **Reads get 3 attempts** with full jitter, base 100 ms and cap 1 s (build plan, standard 3), and only after a `ServiceUnreachable` that is not `CircuitOpen`.
- **A read has a deadline,** 12 seconds by default, across all its attempts and waits. No attempt starts after it, and the last attempt's timeout is cut to the time left. A budget for the whole turn can replace it when live voice (VOI-12) defines one.
- **The counted second sends wait in the guard gateway.** Before a second push, a second send of a write and a second send of a handoff, the gateway waits with full jitter, base 250 ms and cap 2 s, using the backoff from `resilience/`. It adds no retry loop. Who may resend, when, and the limit of two stay where they are, in code. After the wait every check the gateway makes runs again before anything leaves: authority, both approvals and a no from the caller. A first send, and a send after a local refusal, get no wait.
- **Retries and breaker changes are logged and traced.** `resilience/` reports each one to a listener, which writes a structured log line and a `ResilienceTrace`. The trace names the outside system by a short name such as `service`, what happened (retry, opened, probing, closed, refused) and, for a retry, the attempt. It carries the agent and the call whose request caused it, and no address or record ID. This changes a shared contract, so it waits on Dheepthi's and Sanket's agreement.
- **Time and randomness are injected,** so tests never sleep and never depend on chance. The wall clock port is not used for this.
- **Our own code, no new library,** because time and randomness must be injected and only our own error types may count.

**Settled while building**

- **An answer never opens the breaker.** The failure rate is judged when a failure arrives, so a request that was answered cannot be the one that stops the rest.
- **A request counts only in the cycle it was sent in.** One sent before the breaker opened, or while it was open, changes nothing when it ends later, even if the breaker has closed again by then.
- **A probe that is cancelled** leaves the breaker open for another period, also when it is stopped while it is still being recorded and has not left.
- **The resends the gateway waits before:** a push after the identity service was unavailable or after one that never left; a write that never left, or that a lookup proved was not recorded; a handoff that never left. Nothing else waits, and a send that would be refused anyway is refused without a wait.
- **A push the breaker refused** is its own outcome for the verification guard. It uses no attempt, like one that never left, and no wait follows it.
- **With a single resend the wait is at most the base.** The cap is kept so the setting has the same shape as the read retry's.
- **The waiting budget is `service.breaker.wait_for_recovery_seconds`.** A wait can run over it by one probe, at most the read deadline.
- **`Timer` and `Chance` are new ports,** for time that only moves forward, waiting and randomness, each with a version for the machine and one for tests.
- **`bootstrap.open_backing`** builds the breaker, the retries and the stores once and connects the service. `make_runner` takes what it returns.
- **Tests that counted one request for a failed read** now use a read the service answers, since a read with no answer is sent three times.

**Decided in review** (raised by Sanket on the pull request, accepted by Abdul)

- **A read counts once for the breaker, after its retries run out.** At first each attempt counted, so two reads of one broken record were enough to reach the limit of 5, and every healthy call was refused for 30 seconds. The cost is that a real outage is noticed later: on a single live call where the service hangs, after five reads of up to 12 seconds each instead of about two. Refusing everyone because of one record is worse. A read already under way when the breaker opens finishes its attempts, and a probe is one read with its retries.
- **A failed authority check has its own error, `AuthorityNotChecked`.** Before a write the gateway reads who may make it. When that read got no answer, Ticket took it for a write that never left and asked again, which repeated a read that had already been retried. Now it hands off. The error is not a `ServiceUnreachable`, so nothing can take it for a request that may be resent.
- **Starting a call again stays inside one opened call.** The gateway opens a call once, so only the start is repeated and the guards are kept.

**Scope:** only the mock service is wired in VOI-6. Breakers are held by dependency name, so the model (VOI-7), the database (VOI-9), speech (VOI-12) and ClickSend (VOI-17) add their own. Bulkheads are left out: `calls.at_once` is the cap on the service. The connect and read timeouts stay in the HTTP client.

**Delivery:** one pull request for the ticket, test first. The contract change is raised with Dheepthi and Sanket before it is opened, and the change to Ticket with Sanket.

**Rejected:** a resilient wrapper around each port (about 40 methods to mirror); retries inside the gateway (transport handling mixed into authority code); refusing handoffs while the breaker is open (no call that ends then gets a next owner); a handoff that succeeds closing the breaker (only a read that cost nothing should decide); any request as the probe (a caller could lose their one push to a service that is still down); a background health check (one more task to start and stop); a turn budget carried in `RequestContext` now (changes a shared contract and every port call); a wait written into each agent (three owners, easy to leave out); logs only, with the trace event left for the dashboard; a waiting budget for each worker (four workers would wait four times as long); three pull requests (one per ticket is the rule).

**Consequences**

- The fake service has no retries and no breaker. They are tested against the broken-service test server.
- While the breaker is open, each call that ends still tries its handoff and its closing turn, at up to one timeout each.
- A service that answers reads but garbles them never trips the breaker and never closes it. Each such read fails closed in its own call.
- Ticket today tries a write that never left once more. It must tell `CircuitOpen` apart and hand off instead, a small change in Sanket's agent.
- The pull request changes a shared contract, so it waits on Dheepthi's and Sanket's agreement to the trace event.
