# Conversation: caller speech to facts

Turns what the recognizer heard into `CallFacts`. Why it works this way: [VOI-13](../adr/VOI-13-caller-facts.md). Read-backs, corrections and keypad entry are VOI-14. Silence and interruptions are VOI-16.

```python
settings = load_settings()     # deskagent/config/conversation.json; refuses a bad file
ports = call.ports_for(Agent.CONVERSATION)                    # from the guard gateway, for this call
conversation = Conversation.for_call(ports, llm, settings)    # a new one for every call

understood = await conversation.open(context, opening)
understood = await conversation.hear(context, facts, Slot.RESOURCE, need_number, reply)
```

Never share a `Conversation` or its name search between calls. The guarded ports belong to one call: they refuse another call, and must see every lookup a call relies on.

Both return an `Understood`: the new `facts` and an `answer`. Only the orchestrator records the facts, with `approvals.facts_are`. The revision goes up once for a reply that changed anything.

| `answer` | What the orchestrator does |
|---|---|
| `RECORDED` | Read the detail back before using it. It is only heard |
| `NOTHING_TO_RECORD` | The caller answered, such as "no deadline". Do not ask again |
| `CONFLICTS` | The answer differs from what the caller agreed to or keyed in, which is kept. `said` holds the new words. Ask which is right |
| `ASK_AGAIN` | Unclear. Ask once more |
| `HAND_OFF` | Unclear after `reask_limit` more tries. Hand off |
| `UNRESOLVED` | A device. `said` holds the caller's words, for an agent that may read devices |
| `NOT_SPOKEN` | Silence, keypad or hangup. Nothing was counted |

`conflicts` lists every agreed detail the reply spoke against, also when the question itself was answered: "just me, on Larkspur Glen" is `RECORDED` with a conflict on `resource`.

`degraded` is true when a model was needed and none answered, so code alone read what was said. The caller's words are still kept. Which models failed is for the trace, which the LLM adapter writes (VOI-7).

A failed lookup raises a `PortError` and changes nothing. A model that is down, declines or answers in the wrong shape does not raise: whatever part of the opening it missed is kept, word for word, as one need, and replies are read by code.

## Who reads what

1. Code reads a reply about one detail. If words are left over that are neither the answer nor filler, the model reads it too.
2. The model reads every opening. It returns words, never an ID, using the prompt `deskagent/prompts/read_caller.v1.md`, pinned in `prompts.lock`.
3. Code drops anything the model returns that is not in a guess, word for word, then looks it up. A detail of more than `maximum_detail_words` words (100) is dropped too, and asked for.
4. A need's statement has to be in the likeliest guess, because Triage classifies from it. Otherwise the whole likeliest guess is kept.

| Detail | Read as |
|---|---|
| `resource`, `service`, `location`, `principal` | The closest name in the catalog or directory. Two records with the same name are unclear. So is a building the caller puts in a site it is not in, because the site decides which incidents match. A site named for another reason ("normally at Corrievale, but today in Potter House") does not count |
| `service` when the caller names a workspace | Both are recorded, or neither, with `CONFLICTS`, if the caller already agreed to a different one. Its runners-up are under `resource` |
| `employee_id`, `principal` by number | A number the directory knows. A less likely guess is not used once a likelier one ruled a number out |
| `ticket_ref` | The digits with `ticket_prefix`, from `minimum_ticket_digits` to `maximum_ticket_digits` of them. A year is not a reference. Conversation cannot check that the ticket exists |
| `scope` | People affected, counting the caller. A number that is not about people, such as a floor, or that the caller denies ("not ten people"), is unclear |
| `deadline` | A time with am, pm or noon. A range, or "after three pm", is unclear. So is a time in the same clause as another day ("three pm tomorrow"), because the facts hold no day. The day the call started, by weekday or date, is today |
| `worked_before` | Yes or no, or words such as "it worked yesterday". Unclear if the two disagree, or if there is doubt before the answer or directly on it. "No idea what happened" is not about the answer |
| `symptom` | The caller's words, unless they only say "I don't know" |

A less likely guess is used only when no likelier one said anything about the detail: "just me" never overrides "not just me".

If the guard takes a searched word for a secret, that word is skipped.

When the reply to a question about the whole call comes back from the model as a need with no details, it is taken as the answer said again, not as a new need.

When the caller says there is none ("it's my own", "no deadline"), a value that was only heard is cleared.

Words the caller ruled out ("not Larkspur Glen") or left open ("this one or that one") are not recorded. This also holds for words the model copied out: "three pm" from "some time after three pm" is dropped. The model never changes what code read for the detail we asked about.

A new workspace also replaces a heard service it does not belong to, and a new service drops a heard workspace of another one. If the caller had agreed to the other, it is a conflict.

A whole problem with a different service or workspace, raised in reply to a question, becomes its own need. A different name alone may be a correction, so it stays with the need.

A problem the caller only mentions again does not become a second need, when it is about the same workspace or service. What was missing is added, and the first symptom is kept. A different ticket, person or access level, or a fault beside an access request, is a new need.

A detail the caller confirmed or keyed in is never replaced by speech. If they agreed to a site and then name a building in it, the building is only heard, but another site is still a conflict.

`conversation.runners_up(slot, need_number)` gives the other names it could have been, for when the caller says no.

## The agent port

`ports/agents.py` defines `ConversationAgent`, with `open`, `pursue` and `finish`. This class is the reader behind it. VOI-14 adds the piece that implements the port on top.

## Known limits

Words that show doubt ("I don't think it's just me") are unclear, never an answer. So is a request that is "for me" when somebody else is mentioned, or a name of which only a shared word was said.

- One request split by a pause in the opening becomes two needs. The fix changes what the model is given, so it waits for the real-model test.
- "The two of us and three others" is counted as 2, and "no, this has never happened before" is read as never having worked.
- A second problem said along with a location can be lost if the model gives it no details.
- A workspace and a service can mismatch when both are named and one is ruled out.
- A known problem mentioned again without its workspace or service ("it's still freezing") becomes a new need.
- "As soon as possible" and "tomorrow" are not clock times, so the caller is asked again.
- A name search stops after `maximum_searches` lookups for one reply (40). Build-set answers need 16 at most.
- Extra details inside a symptom, or a head count beside a deadline, are not picked up, so the caller is asked again.
- When the model copies only the site out of "Corrievale, in Potter House", the site is recorded as heard and the building is lost.
- When the model takes a need from a less likely guess, the need's statement is the whole of the likeliest guess, also if that holds two needs.
- A cut-off search is not narrowed when its first word was misheard and shortened.

## Modules

| Module | Job |
|---|---|
| `domain/conversation/names.py` | How alike two names are, and ranking |
| `domain/conversation/numbers.py`, `details.py` | Numbers, counts, times, levels, yes or no |
| `domain/conversation/days.py` | Whether a time is on another day than the call |
| `domain/conversation/places.py` | Whether a building was put in another site |
| `domain/conversation/wording.py` | Whether nearby words rule an answer out or leave it open |
| `domain/conversation/said.py` | Checks words were said, and finds what is left over |
| `domain/conversation/filling.py` | Puts details into the facts |
| `agents/name_finder.py` | Searches the catalog and directory, and keeps the results for the call |
| `agents/detail_reader.py` | One detail from what was said about it |
| `agents/caller_reading.py` | What the model is given and returns |
| `agents/conversation.py` | The agent |

## Tests

`tests/component/test_conversation_build_set.py` puts every spoken answer in the build set through the agent, behind the guard gateway and with no model. The model's reading of the openings is tested only on the scripted model until VOI-7 can record real answers.
