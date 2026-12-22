# Shared contracts

**Date:** 2026-12-22 · **Status:** Accepted. Review by all three is still to come.

**Context:** Conversation, Identity, Triage, Ticket, Critic and the orchestrator are built by three people. What passes between them has to be fixed early, and a mistake in it can cause an unconfirmed or wrong write.

**Decision**

- **Scope:** the seven contracts in the ticket, plus the identity result, the agent's turn, the caller's answer to a read-back, and the submission entry. Service records and ports come with VOI-4.
- **Details** are named, typed fields. Each says whether it was heard, keyed or confirmed, and in which turn.
- **Revisions:** every change to the facts raises their revision. Decisions, approvals and proposals record the revision they used, so anything older is stale.
- **Needs:** a call holds shared details once and a list of needs, each with its own decision.
- **Decision** is one of three types: `NeedMore`, `Proceed` or `HandOff`.
- **Writes:** one type for each of the five writes.
- **Fingerprints:** the caller's yes is tied to the exact action and its fields. The Critic's approval is also tied to the text. Any change cancels them.
- **Handoffs** need neither, so a call can always be handed off.
- **Critic refusals** carry codes from a fixed list and a short note. Code acts on the codes only.
- **IDs** have a separate type for each kind and no format check. The type checker catches mix-ups in our code. An ID a model proposes is checked against the service's records.
- **Resolution steps** have one detail type per kind, with nowhere to put a name, an employee number or the caller's words.
- **Examples** are JSON files in `deskagent/contracts/examples/`, telling `CALL-B011`. A test loads each one.

**Assumed, and confirmed with the decisions**

- Contract objects are frozen and reject unknown fields. The definitions change with the agreement of everyone affected, in their own pull request.
- The recognizer's text and keypad digits are `SecretStr`. Text that has passed the secret filter is typed `RedactedText`.
- Times are the call's own local time, without a time zone, as the service sends them.
- A prompt is under 40 words, as `DESK-VOICE-2026` §1 says. The build plan says "at most 40".

**Rejected:** a dictionary of slots; one `Decision` class with optional fields; one generic write; format patterns for IDs, which the client's data would fail.

**Consequences**

- An adapter reading a service response must pass `extra="ignore"` when it builds a contract.
- The service can send a field we don't model, so adapters, not contracts, absorb changes to it.
- Changing what a field means passes every check. Only review catches it.
