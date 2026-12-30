# Ticket

The only agent that writes. Why it works this way: [VOI-21](../adr/VOI-21-ticket-writes.md).

```python
ports = call.ports_for(Agent.TICKET)
ticket = Ticket(TicketPorts(ports.tickets, ports.incidents, ports.writes))  # one per call
```

## For the Orchestrator

`PluggedInTicket` fits Ticket to the [orchestrator](orchestrator.md). The result types are in `contracts/`.

1. `ticket.propose(decision, facts)` gives a `WriteProposal`, or `None` when nothing is written.
2. Ask the caller about `proposal.action`, record the answer, and have the Critic record a verdict on the proposal.
3. `ticket.send(context, facts, proposal, book)`, with a Ticket context.

| `send` returns | Meaning | Do |
|---|---|---|
| `Written` | Recorded. `reference` is what the call reports | Log the step |
| `Rebuild` | The text was blocked and nothing was sent | Have the Critic review `proposal`, then send it. The caller's yes still holds |
| `HandedOff` | Not written, or not provably written | Report `secure_handoff` with no reference. `receipt` is `None` if the handoff could not be confirmed. `never_left` is true when the service was never reached, so it is safe to try later |

`send` raises `Blocked` when an approval is missing or out of date, or when the caller spoke after their yes. That send did not leave. An earlier one may have failed first, so Ticket counts two sends for each record over the whole call, however often `send` is called.

`ticket.hand_off(decision)` sends a Triage `HandOff`. Handoffs for other reasons, such as silence, stay with the orchestrator. There is one handoff per queue per call, so a second is answered with the first receipt.

## Where things are

| What | Where |
|---|---|
| Record and handoff wording | `domain/ticket/text.py` |
| Did a lost write land? | `domain/ticket/lookup.py` |
| Reads, sends and the retry limit | `agents/ticket.py` |

## Limits

- A call that crashes mid-write is not resumed. The journal still says pending, which stops a resend, and recovery hands the call off.
- There are two wordings. The full one has the confirmed facts, corrections, action, status, steps tried and, apart from those, steps not tried. After the Critic refuses the text, `propose(..., plainly=True)` gives the plain one, which has none of those, except for a note with a deadline, which keeps its fuller words. The plain words of any other write keep a confirmed deadline. After any other refusal the words stay the same, so an unchanged write is recognised and handed off.
- Lookups are not retried here. The service adapter tries a read that got no answer again ([resilience](resilience.md)).
- A write the breaker refused (`CircuitOpen`) is not tried again. The call is handed off with `DEPENDENCY_DOWN`. The same goes for a write whose authority could not be checked (`AuthorityNotChecked`).
