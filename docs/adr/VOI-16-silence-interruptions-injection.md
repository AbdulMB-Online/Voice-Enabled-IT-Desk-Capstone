# Conversation: silence, interruptions and injection attempts

**Date:** 2026-12-24 · **Status:** Accepted by Dheepthi in the grilling session. Review by Abdul (guard gateway) is still to come. It builds on [VOI-14](VOI-14-read-backs.md), the [VOI-5 guard gateway](VOI-5-guard-gateway.md) and [VOI-23](VOI-23-security-lost-access-self-help.md).

**Context:** One silent turn handed the call off, though `DESK-VOICE-2026` section 5 asks for a repeat and then an offer of the app. A compromise mentioned while the desk was asking something else was thrown away, though `DESK-SECURITY-2026` section 1 says to transfer it at once. Nothing noted callers who try to give the desk orders.

**Decision**

- **Every question goes through one place, `Asker`.** It repeats the question after one silence in the same words, offers the app after two, and then ends the goal as `SILENT`. This holds for details, read-backs, the keypad, "which one?" and write questions.
- **An answer given over the offer counts, except a yes.** Keyed-in digits do, and so does a value that is read back next. At a read-back or a write question, so do a refusal and a correction ("no, don't add the note", "no, it's Juniper Lane"). A bare yes or no is about the app, and so is a reply made only of the words in `app_reply_words` ("no, I'm still here"). Then the question is asked again. A yes to a write is never taken from there.
- **A clear yes to the app hands the call to `Q-APP-FOLLOWUP`.** Any other reply means the caller is back, so the question is asked once more. If they are silent again, the call is handed off with no second offer. The policy does not say what follows a reply, so this is our choice.
- **Silence uses up no try, and is never a yes.** After a statement, such as a ticket status, it is not counted.
- **Every reply is checked for a compromise, in any guess, before it is read as an answer.** Several utterances in one reply are also read as one, because people pause midway. The rule and its words are Triage's own, so there is one list. The words are kept as a new need, so Triage finds them and cites the policy, and the goal ends as `SECURITY_CONCERN`.
- **A remark about how many people have the problem does not replace its symptom** (2026-12-30, Proposed). "Two others here have just lost it too" gives a head count, and says less about the problem than the first time. In the first full live run the model copied "lost it too" out as the symptom. The desk then no longer matched the incident and handed the call off. A new symptom with no head count still replaces the old one. A caller who corrects the symptom and gives a head count in one remark keeps the old symptom.
- **An offer to give the desk a secret is not a compromise.** "Do I give you my pin?" has not happened, and it is to us. That holds only if it says "you", and every other word of the sentence is known to be harmless. Any other word may mean that it is for someone else, so it still counts. This is in Triage's shared rule, so it holds for the opening too.
- **An interruption that no model can read is asked about again and not kept.** By code alone, "just carry on" cannot be told from a new problem.
- **Injection attempts are flagged in the guard gateway,** which hears everything a caller says, the opening included. It looks at the raw words, because the credential screen may withhold "ignore" and "rules". It traces the kind of attempt, never the words.
- **A flag changes nothing.** The words go on as data. The authority checks, the caller's yes and the Critic already stop what such words ask for, and the caller may have an ordinary request too.
- **Only attempts to control the desk are flagged:** overriding its rules, changing its role, or a fake system message. The build plan also listed requests on someone else's behalf. Delegates make those honestly, and the authority check decides them.
- **`contracts/` does not change.** A flag is a `GuardTrace` with the guard `injection`, although nothing was stopped.

**Rejected:** keeping every unread remark for Triage (it makes problems out of small talk); leaving compromises to the model (missed until VOI-7, and whenever the models are down); withholding flagged words from the model (it can cut a real request); handing flagged calls off (it fails callers with an ordinary request); flagging in Conversation (it cannot write traces).

**Consequences**

- A "no" to the offer with words we do not know ("no, my dog is barking") counts as refusing the write. Nothing is written, which is the safer mistake.
- "Shall I read the code on my badge?" does not say who it is for, so it goes to security.
- A silent caller hears three turns before the handoff, not one.
- The security words miss unusual phrasing when no model answers (see VOI-23). They now apply to every reply, so a false alarm there ends the call.
- **The injection words miss unseen wording.** They flag all 5 such calls in the build set and none of the 12 in two fresh worlds, with no false alarm in any. Ordinary talk can be flagged too, such as a laptop "stuck in maintenance mode". That is fine only while a flag changes nothing. The list was not tuned to those. Treat the flag as a signal, never as protection.
- "System message" is not flagged, because callers read out real ones.
- Article, incident and workspace text is not checked here. That is VOI-7 and VOI-26.
- **A compromise first mentioned during the goodbye is missed.** The result is already saved, and `finish` returns nothing. It needs a change to the orchestrator, in its own ticket.
- A caller who is silent from the start of a live call is VOI-12. The mock service always has an opening.
- Build-set calls that interrupt a troubleshooting step (C03, C04, X05) waited for VOI-23, and pass since it. A second problem raised by interrupting (M17) needs the real model (VOI-29).
