# Notifier

Tells a site about a new incident, once, without any call waiting for it. Why it works this way: [VOI-17](../adr/VOI-17-notifier.md).

## What happens

1. The guard gateway tells the notifier that an incident is recorded.
2. The notifier writes a line in the outbox: `waiting`, or `not_needed` when fewer than 3 people are affected.
3. In the background it sends one email to the site's list.
4. If that keeps failing, it writes the notice to the banner file, sends one text message to the person on call, and goes on trying.
5. When the calls are done and the submission is saved, it gets up to 30 seconds more.

| What ClickSend does | What the notifier does |
|---|---|
| Takes the email | Done |
| Cannot be reached, or says "too many requests" | Tries again, a little later each time |
| Gives no answer, says that it ran out of time (408), or gives an answer we cannot read | Looks in the sent history. Sends again only if the email is not there |
| Says no: wrong key, bad address, no credit | Uses the fallback and does not try again |
| Lets nobody look in the history | Uses the fallback, and leaves the email for a person to check |
| Has stopped answering, so the breaker is open | Uses the fallback at once, and sends the email if ClickSend comes back |

## In the run folder

| File | What it holds |
|---|---|
| `incident_emails.json` | The outbox: each new incident and what became of its email |
| `incident_banner.json` | The notices for incidents that could not be emailed, by incident number |

The states are `waiting`, `sending` (one may have left), `sent`, `refused`, `unsure` (a person has to look) and `not_needed`. The run prints them in one line:

```
incident emails: 5 sent, 1 not needed (pretend only: real messages are off)
```

`--recover` sends what is `waiting`. For what is `sending` it waits 5 seconds, looks, and sends only what is not there. An email that was meant to be real is left alone when real messages are off, and the other way round.

## Sending real messages

Not before the team has a ClickSend account that can send email, and has agreed who receives them. Then set these in the environment, never in a file that Git keeps:

| Variable | What it is |
|---|---|
| `DESK_NOTIFIER__REAL_MESSAGES` | `true` |
| `DESK_NOTIFIER__SITE_ADDRESSES` | One list for each site, as JSON: `{"SITE-1": "..."}` |
| `DESK_NOTIFIER__TEST_ADDRESS` | Used for any site without its own list |
| `DESK_NOTIFIER__ON_CALL_PHONE` | For the text message |
| `DESK_NOTIFIER__CLICKSEND__USERNAME`, `__API_KEY` | The sign-in |
| `DESK_NOTIFIER__CLICKSEND__SENDER_ID` | ClickSend's number for the address we send from |

If one is missing, the app does not start and names it. An offline run refuses the switch. The harness always turns it off.

The other settings are under `notifier` in `config/base.yaml`, and the words are in `config/incident_email.json`.

## Code

| Where | What |
|---|---|
| `ports/notices.py` | The outbox, the banner, the sender and what the gateway tells |
| `notifier/notifier.py`, `delivery.py` | The background work, and one email from waiting to settled |
| `notifier/rules.py`, `wording.py`, `names.py`, `report.py` | Who gets one, the words, the names in it, and the line the run prints |
| `adapters/messages/` | ClickSend, and the stand-in that sends nothing |
| `adapters/files/outbox.py`, `banner.py` | The two files |

**To use another vendor,** write one class that satisfies `MessageSender`, add it to `tests/support/messages.py` so that `tests/ports/test_port_messages.py` runs against it, and open it in `adapters/messages/__init__.py`.

## In a test

`tests/support/clicksend.py` is a pretend ClickSend on your own computer. Give it a `Fault` for the next request, or for every one. `tests/support/notifier.py` runs the notifier in a time that jumps, so a wait of five minutes takes none.
