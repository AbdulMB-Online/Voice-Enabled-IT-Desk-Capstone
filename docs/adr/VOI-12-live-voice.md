# Live voice

**Date:** 2026-12-28 · **Status:** Accepted by Abdul in the grilling session, the assumptions included. Dheepthi and Sanket still have to agree the two shared changes. **Vendor approval is open,** and no live vendor is used before it. It builds on [VOI-4](VOI-4-ports-and-fakes.md), [VOI-6](VOI-6-resilience.md), [VOI-8](VOI-8-orchestrator.md), [VOI-11](VOI-11-degraded-paths.md) and [VOI-16](VOI-16-silence-interruptions-injection.md).

**Context:** One live call has to run through the same agents, graph and guardrails as the simulator. The build plan proposed Pipecat with Deepgram and ElevenLabs. It left open how a real person fits a mock service that always plays its own scripted caller, what happens to speech that arrives while the desk is working, and where the speech vendors plug in. The voice guide limits the work to about three person-days.

**Decision**

| Question | Answer |
|---|---|
| Framework and microphone | Pipecat, with a browser page for sound. The browser's echo cancellation should keep the desk from hearing itself through laptop speakers |
| Vendors | Deepgram to listen (Flux) and to speak (Aura-2). Azure Speech is the fallback provider. Which vendors are used is a setting |
| Where our code meets theirs | One port around the whole voice line: say this, and tell me what the caller did. Pipecat, both vendors and the switch between them sit behind it. This replaces the build plan's two speech ports |

- **Every turn also goes to the mock service.** Its scripted reply never reaches the agents. The audit and our trace then line up turn by turn.
- **A write needs two yeses:** the person's, and the mock service's confirmation of the same action and target. If the script interrupted instead, the same question is sent to the service once more, silently. If it still does not agree, nothing is written and the call is handed off.
- **Late speech withdraws a yes.** Just before a write leaves, the guard gateway asks the caller port whether the caller has spoken since their yes. If so, nothing is written and what they said is handled as an interruption. The same goes for the push that follows a yes to their employee number (added while building). Other late speech is kept and delivered with the next turn. The simulator always answers no, so scored runs do not change.
- **Any overlap is an interruption,** for every question. A yes said over the last word is asked for again.
- **The live channel fills a long wait.** About one second after the caller stops, it says one fixed phrase, such as "One moment while I check", and a second if the wait goes on. The phrase holds no call details and asks nothing. It is not a turn, so it is in our trace and not in the service's transcript.
- **The recognizer is given the names we know:** sites and buildings at the start, then each name the desk looks up. Deepgram gives one guess for each reply, so a misheard workspace is caught by the catalog match, the read-back and "Did you mean...?".

**Startup**

`python -m deskagent.cli live CALL-B033` handles that one call and then stops. It creates a fresh run folder every time and never reuses one. It serves the browser page on loopback only (`127.0.0.1`), and no setting changes that.

**Privacy**

- **The application keeps no live caller audio and no verbatim transcript,** in the run folder, the database, the logs or the traces. Traces hold what they hold today: IDs, codes and times.
- **Recording a demo or a reading test is a separate, deliberate act by a person.** It is done outside the application, uses fictional data, and stays out of the repository.
- **Vendor approval, and each vendor's retention and training settings, are still open.** Live testing with a vendor waits for approval. Until then everything is built and tested on fakes. Once approved, we opt out of training wherever a vendor allows it.
- Whatever a caller says aloud reaches the vendor before our filter sees it, even a password. The filter still keeps it from the agents, the models and everything we store.

**When speech fails**

- **One provider down:** reconnect once, then use the fallback provider for the rest of the call.
- **A question cut off by the switch is replayed whole,** from its first word. What the caller said to the cut-off one is not an answer to it.
- **For a write, only a fresh yes counts.** It must begin after the replay has finished playing, and the mock service must confirm that same action and target. The replayed question is sent to the service again. A yes given before the switch, during it or over the replay cannot authorize the write.
- **Both providers down:** a clip saved in the repository tells the caller to carry on in the employee support app, and the page shows the same words. The call is handed to `Q-APP-FOLLOWUP` with the reason `dependency_down`, nothing else is written, and the call is closed.

**Confirmed after the session**

1. The desk speaks first, and the script's opening is ignored. If the caller is silent, the greeting is repeated once, the app is offered, and then the call is handed off, as `DESK-VOICE-2026` section 5 says.
2. Keypad digits are typed on the page.
3. Ticket and employee numbers are spoken digit by digit. The desk waits a little longer for a caller to finish one.
4. Reply time runs from the end of the caller's speech to the first sound of the real reply. The holding phrase is measured apart, so it cannot flatter the figure.
5. The voice packages are optional, so a scored run does not need them. CI installs them for the fault test, which runs a real Pipecat pipeline with fake speech services that break, and uses no network.
6. A reading test of about 40 build-set lines, mostly names and numbers, comes after CALL-B033 works and the vendors are approved. It decides whether the vendors or their order change.

**Delivery**

1. The shared changes: the late-speech question on the caller port, a trace event for reply time, the gateway's check, and their tests.
2. The voice channel, which closes the ticket.

**Settled while building the shared changes**

- **The gateway asks at the last moment,** after the write is journalled and just before it leaves. The port method, `has_spoken`, is not `async`, so nothing can happen between the answer and the send.
- **The journal says the write was not recorded,** so it can be made after a new yes. The Critic reviews it again. A new yes gives no extra sends: there are two at most for a record in the whole call ([VOI-21](VOI-21-ticket-writes.md)).
- **What was said comes back from the next turn as an interruption.** The desk asks about the write again, so a "no" is heard there. `contracts/` gains one block reason, `caller_spoke`, and one trace, `ReplyTimeTrace`.
- **A caller who never stops talking is handed off,** by the existing limit on rounds that learn nothing.
- **A handoff is not stopped by late speech.** It needs no yes.
- **The push that verifies the caller is stopped too.** The caller may be correcting their number, and a push to the wrong person cannot be taken back. A stopped push uses no attempt. The number is only heard again, so Conversation reads it back, and only then is Identity asked once more. The two-push limit still covers the whole call, and once a push has gone out, no other employee can be pushed. A caller who corrects their number after that is handed off, as [VOI-15](VOI-15-identity.md) says.

**Settled while building the voice channel**

- **A vendor's first reported error replaces it.** Pipecat's services reconnect by themselves and report an error only when that failed, so this is the "reconnect once" above.
- **A vendor that dropped and came back also cuts a question off.** Words may be missing, so the question is replayed and an earlier yes no longer allows a write.
- **Only the sentence asked for last can be heard or counted as finished.** A replaced vendor may still send sound, or say late that it has finished, and half a question about a write would then pass for a whole one.
- **Voice settings have a `vendors_approved` switch, off as shipped.** The command refuses to start until a person sets it, and until both vendors have keys.
- **The page takes one person, and only from itself.** It refuses other host names and other websites' requests. A browser that falls silent for about three seconds has hung up.
- **The page is on loopback, but the sound uses the computer's own network addresses.** Browsers do not offer loopback for WebRTC. The sound is encrypted, and only the browser that joined can connect.
- **Nothing a replaced recognizer still sends is used.** Pipecat only stops sending it sound, so its late "yes" to the question that was cut off would have passed for the answer to the one asked again.
- **Lost speech, or a caller who has left, withdraws a yes at once,** as a replaced vendor does. Otherwise a write or a push that was already agreed to could leave when nobody can take it back.
- **A session closes only a call that it started itself.** Another session may have taken the call while this one waited for its person to join.
- **Words the recognizer never settled on cannot be a yes.** That includes words a vendor passes on when its connection closes mid-sentence, even if a clear "yes" follows. The reply counts as an interruption, which neither the agents nor the gateway take for one. The details in it may still be used, and are read back.
- **A caller who never says a word, or who takes the app when it is offered, is handed off with `no_response`** before the agents start. One who only answers the offer ("no, I'm still here") is greeted once more.
- **A question that is cut off is asked again twice at most.** A vendor that drops and comes back in every sentence never counts as failed, so the question would start over for ever. Two repeats cover a new recognizer and a new voice in one question. After that speech counts as lost, and the call is handed off.
- **Something the desk only tells the caller is said again, once, if none of it was heard.** Late speech, even "thanks", takes the place of the next words. Agents ask a question again, but nobody would repeat a reference or the next owner, and the transcript would show them as said. Words the caller talks over are not repeated.
- **The clip was made on our own computer** from a public-domain voice, so no vendor was used for it.

**Rejected**

- **The person's yes alone:** the service would record the write as unconfirmed.
- **Sending the service only the start, the write questions and the close:** its audit would miss most of the call.
- **Cancelling all work whenever the caller speaks:** a cough could restart it again and again.
- **Hearing "wait, no" only at the next turn:** the write would already be made, against `DESK-VOICE-2026` section 4.
- **A hold turn from the orchestrator:** it would lengthen every scored call.
- **A half-second allowance for a quick yes:** one strict rule was preferred.
- **Searching for every name at startup:** decision 8 rejected it, and 331 workspaces are too many hints.
- **A second recognizer beside the first:** every reply would wait for both.
- **Two speech ports with our own switching:** it would rebuild what Pipecat has.
- **ElevenLabs first:** its voice ranks higher, but it is one more vendor to approve. It can be added through config.
- **The browser's built-in speech:** we would have to build the interruption handling ourselves.
- **Typing in place of speech when both providers are down:** a second way in that nobody asked for.

**Consequences**

- The service's transcript shows the scripted caller's words, never the person's. Anyone who compares it with a live call must be told.
- A person who agrees to something the script would refuse gets a handoff, so whoever plays the caller should follow the card.
- Callers who answer early are asked again.
- A cough between a yes and its write may cost one more question.
- An unusual workspace name may need a correction the first time it is said.
- Simple replies are read by code and should be quick. A reply that needs a model can take 4 to 6 seconds, so the build plan's target (half of replies within 0.8 seconds) is not certain. It will be measured.
