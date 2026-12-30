# Notifier

**Date:** 2026-12-29 · **Status:** Accepted by Dheepthi in the grilling session. Abdul still has to agree the small addition to the guard gateway, and the team the ClickSend account. It builds on [VOI-5](VOI-5-guard-gateway.md), [VOI-6](VOI-6-resilience.md), [VOI-9](VOI-9-database.md) and [VOI-21](VOI-21-ticket-writes.md), and it changes where the build plan and VOI-9 said the outbox lives.

**Context:** When a call opens a new incident, the people at that site should hear about it once. ClickSend may be down, slow, or lose its answer, and none of that may delay a call or change its result.

**Decision**

- **Only a new incident that this desk opened sends an email,** and only when it affects at least 3 people (a setting). It goes to the affected site's list and nowhere else. A smaller incident is listed as "not needed". A report added to an existing incident sends nothing.
- **The gateway says when an incident is known to be recorded.** It is the one place that knows, also for a write whose answer was lost and that a lookup found later. It tells the notifier just before the journal calls the write done. A crash in between leaves an email to send, never a finished write that nobody heard of.
- **The outbox is a file in the run folder,** next to the write journal, and not a PostgreSQL table. It works with or without a database, and it is there after a crash.
- **Emails leave in the background.** When the calls are done and the submission is saved, the notifier gets up to 30 seconds more. What is left then goes to the fallback, stays in the outbox, and is sent by `--recover`.
- **One email for each incident in a run.** ClickSend documents nothing that stops a second send. So each email is written down as "sending" before it leaves. If no answer comes, the notifier looks for it in ClickSend's sent history: found means done, not found means send again. If it cannot look, it does not send again, and a person is asked to check. Once one may have left, it always looks before the next, also when a later try is turned away.
- **The run is part of the marker in the subject,** because the mock service uses the same incident numbers in every run.
- **The fallback is a banner file and one text message.** The banner needs no outside service. The text message goes to the person on call, and helps when only email is failing. Both are used after three failed tries, at once when the breaker is open or the email is refused, and when the run ends.
- **A clear no is final.** A wrong key, a bad address or no credit goes straight to the fallback. "Too many requests" and "no answer" are tried again after 1 second, doubling up to 5 minutes, with full jitter.
- **ClickSend has its own breaker.** Only a read may test an open breaker (VOI-6), so a look in the sent history does that. For an email that never left, any answer to that look counts as "ClickSend is back", even one we cannot read, because there is nothing to find.
- **Real messages are off unless switched on.** They need the switch, the keys, a recipient and a phone number, or the app does not start. An offline run refuses the switch, and the harness always turns it off, because its incidents are made up.
- **The words are fixed,** in `config/incident_email.json`. They name the service, the site, the incident number, how many people, since when, and the team. They never hold the caller's name, their words or a ticket's text. No model has a part in them.
- **Addresses, the phone number and the keys come only from the environment.** They are secrets to the log, and only the adapter reads them.

**Rejected:** sending from inside the call (the caller would wait for ClickSend); a PostgreSQL outbox (nothing to recover from in a run without a database); sending again whenever an answer is lost (two emails about one incident); never sending again (none at all, when it had not left).

**Consequences**

- **ClickSend's site says it no longer offers transactional email to new customers.** The team must find out whether it has an account that can send email. If not, another vendor means one new file beside `adapters/messages/clicksend.py` that passes the same tests. Nothing else changes.
- The adapter was built from ClickSend's public documentation and tested against a pretend server. It has never spoken to the real one. Its history is a list in the example and an object in the schema, so both are read. The shape of one item is not shown, so an answer it does not recognise counts as "cannot tell", never as "not sent".
- A sent history that is slow to show an email could still allow a second one. The notifier waits at least 5 seconds before it believes one, and a recovery waits as long before its first look.
- The text message is tried once and is outside the breaker, as a handoff is: it is what is left when the breaker is open. One that is leaving when the run ends or is stopped is waited for, and never cut off. If the process itself is killed at that moment, it is not tried again.
- An email that is in a long wait when the calls end gets no last try in the 30 seconds. It goes to the fallback and stays for `--recover`. A follow-up can wake it.
- Names are read from the catalog outside any call, as the policies are. If they cannot be read, the email has the IDs.
- A crash after the service recorded an incident and before its answer reached us leaves no email. That call is handed off, and its journal entry stays open for a person.
- An incident that reaches the banner stays there if the email gets through later. Nobody takes notices down yet.
- Left out: an email when an incident is resolved, an email to the caller, and a dashboard section.
