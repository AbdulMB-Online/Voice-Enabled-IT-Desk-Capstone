# Needs the reading model tells apart wrongly

**Date:** 2026-12-31 · **Status:** Accepted by Abdul, who asked for the fixes. Review by Dheepthi (Conversation) is still to come. It builds on [VOI-13](VOI-13-caller-facts.md) and [a ticket number without a model](VOI-29-ticket-number-without-a-model.md).

**Context:** Four build-set calls missed because of how an opening with two things in it was read. The model's answer varies from run to run, so a new `read_caller` prompt would not settle it, and every opening would have to be recorded again. Each case can be put right from what the caller said.

**Decision**

1. **A statement copied around withheld words is the caller's own.** The caller screen takes words out near "password" and leaves a marker. The model copies around the marker, so its statement was not word for word what the desk heard, and the desk replaced it with the whole opening. A first need for access then held the second need's "set a new password", and both went to recovery. Now only the marker may be missing. Words nobody withheld may not be: "i need access" is not a statement of "i do not need access".
2. **Two needs in one reply that name the same ticket are one need.** A ticket is one record, so its status and a note on it are one thing to do. The model split "the status of IT-4102, and a note on it, needed by three" in two, and the note was written before the deadline was read back.
3. **A need for access that holds a ticket number said outside its own words is two needs.** "I need read only on Willow Stone, and I have more for IT-4963" came back as one need. The number goes to what was said after that need, as a need of its own. A need whose own words name the ticket stays one.
4. **A deadline in an opening no model read is recorded as heard,** like the ticket number. On every build-set opening the time reader finds the six deadlines the labels hold and no other. It is read back before a note or a request uses it.

**Rejected:** a new `read_caller` prompt; letting the screen pass more words near a secret (a recorded secret fails the authority gate, and the screen is not meant to be tuned to wordings); merging needs that name the same workspace (a request for it and a fault in it are two things).

**Consequences**

- After 1, the desk asks which workspace, because the name was withheld. One more turn, and the request is made.
- After 2, the second need's own sentence is not kept. The first need's is.
- After 3, a caller who gives a ticket number for the access they are asking about, in a second sentence, gets two needs: the request, and the status of the ticket.
- Live, on the Azure model: the calls for 1 and 3 passed in every run, and the call for 2 in four of five.
