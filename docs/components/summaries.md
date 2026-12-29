# Summaries and citations

What a call's submission entry says and quotes. Decisions: [VOI-24](../adr/VOI-24-summaries-citations.md).

## Citations

- Every need on the call is cited: its rules, the incident it was linked to and the article it used.
- An incident or article is quoted only if the secret screen leaves all of it unchanged, and it does not both name a credential and hold anything shaped like a value (letters mixed with digits or signs). A record ID is not one. This covers a value on another line from the word that names it.
- Incidents and articles are read together, within `calls.quote_seconds`, so a slow service cannot hold back the goodbye.
- A policy quote is the rule's quote in `config/policy_rules.json`, checked against the text in force. An incident is quoted by its title or summary, an article by a line of its text.
- A handoff with no rule cites one only for denied or unavailable verification and for no answer (`config/citations.json`).
- A source that cannot be read, or a changed section, drops that quote and changes nothing else.

## The call summary

1. Code builds the template: fixed sentences for the reported need, then for each need (the reported one first, the others labelled) its confirmed facts, corrections, steps tried, reference and next owner. It is kept with the result before the goodbye.
2. Only with `calls.model_summary` on, which it is not by default: after the call is closed, and only for a call with one need, the `summary` model role is given the step log as numbered lines. It returns sentences, each naming its lines (`prompts/summary.v1.md`).
3. The draft replaces only the facts, corrections and steps. The fixed sentences, how each need ended, references, next owners and unconfirmed handoffs stay. It is used only if every sentence names lines that exist, holds no ID or number they lack, makes no forbidden claim, holds no suspected secret, and the draft is 150 to 1200 characters (`config/summary.json`).

With no model, no recording or a failed check, the template stands.

## Ticket numbers

A ticket is named only where the call wrote to it, or read it for a caller who may hear of it. Confirmed facts never include one, and a handoff adds none.

## Where things are

| What | Where |
|---|---|
| Quotes | `domain/call/citations.py` |
| Reading the incidents and articles quoted | `orchestration/evidence.py` |
| Template and the numbered lines | `domain/call/summary.py` |
| Model draft and its checks | `agents/summary.py` |
| Record and handoff text | `domain/ticket/text.py` |

## Limits

- The model draft is off (`calls.model_summary`). The checks do not catch every false claim, and the checker scores only the note's length and secrets.
- No real model has written a summary yet. The checks are tested with scripted replies.
- The checks compare IDs and numbers, not meaning. A sentence can cite a real line and still misstate it.
- One handoff goes to each queue. When a later need's details never reached it, the call summary says so.
- A correction is named only when one need alone holds that detail, so some are left out. The step log does not say which need a correction was for.
- A call finished by recovery after a crash has the fixed sentences only, and no citations.
