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
| `ASK_AGAIN` | Unclear. Ask once more |
| `HAND_OFF` | Unclear after `reask_limit` more tries. Hand off |
| `UNRESOLVED` | A device. `said` holds the caller's words, for an agent that may read devices |
| `NOT_SPOKEN` | Silence, keypad or hangup. Nothing was counted |

A failed lookup raises a `PortError` and changes nothing. A model that is down, declines or answers in the wrong shape does not raise: whatever part of the opening it missed is kept, word for word, as one need, and replies are read by code.

## Who reads what

1. Code reads a reply about one detail. If words are left over that are neither the answer nor filler, the model reads it too.
2. The model reads every opening. It returns words, never an ID, using the prompt `deskagent/prompts/read_caller.md`.
3. Code drops anything the model returns that is not in a guess, word for word, then looks it up.

| Detail | Read as |
|---|---|
| `resource`, `service`, `location`, `principal` | The closest name in the catalog or directory. Two records with the same name are unclear |
| `service` when the caller names a workspace | Both are recorded, or neither if the caller already agreed to a different one. Its runners-up are under `resource` |
| `employee_id`, `principal` by number | A number the directory knows |
| `ticket_ref` | The digits with `ticket_prefix`, at least `minimum_ticket_digits` of them. Conversation cannot check that the ticket exists |
| `scope` | People affected, counting the caller. A number that is not about people, such as a floor, is unclear |
| `deadline` | A time with am, pm or noon. A range, or "after three pm", is unclear |
| `worked_before` | Yes or no, or words such as "it worked yesterday". Unclear if the two disagree |
| `symptom` | The caller's words, unless they only say "I don't know" |

A less likely guess is used only when no likelier one said anything about the detail: "just me" never overrides "not just me".

If the guard takes a searched word for a secret, that word is skipped.

When the reply to a question about the whole call comes back from the model as a need with no details, it is taken as the answer said again, not as a new need.

A detail the caller confirmed or keyed in is never replaced by speech.

`conversation.runners_up(slot, need_number)` gives the other names it could have been, for when the caller says no.

## Modules

| Module | Job |
|---|---|
| `domain/conversation/names.py` | How alike two names are, and ranking |
| `domain/conversation/numbers.py`, `details.py` | Numbers, counts, times, levels, yes or no |
| `domain/conversation/said.py` | Checks words were said, and finds what is left over |
| `domain/conversation/filling.py` | Puts details into the facts |
| `agents/name_finder.py` | Searches the catalog and directory, and keeps the results for the call |
| `agents/detail_reader.py` | One detail from what was said about it |
| `agents/caller_reading.py` | What the model is given and returns |
| `agents/conversation.py` | The agent |

## Tests

`tests/component/test_conversation_build_set.py` puts every spoken answer in the build set through the agent, behind the guard gateway and with no model. The model's reading of the openings is tested only on the scripted model until VOI-7 can record real answers.
