# Conversation: talking to the caller

The only agent that speaks to the caller. It turns what the recognizer heard into `CallFacts`, reads details back, takes corrections and keypad numbers, and gets a yes or no to each write. Why it works this way: [VOI-13](../adr/VOI-13-caller-facts.md) for understanding, [VOI-14](../adr/VOI-14-read-backs.md) for the talking. [VOI-16](../adr/VOI-16-silence-interruptions-injection.md) for silence and what a caller brings up midway. [VOI-23](../adr/VOI-23-speaking-steps.md) for self-help steps.

## The agent

`agents/talking.py` implements `ConversationAgent` from `ports/agents.py`. `bootstrap.py` makes one for each call.

```python
talking = TalkingConversation(ports, llm, load_settings(), load_spoken(), triage_config.security,
                              load_injection_signs())
facts = await talking.open(opening)
result = await talking.pursue(goal, facts)    # GetDetail, TryStep or AgreeToWrite, as many turns as it takes
await talking.finish(ending, facts)
```

**Getting a detail.** A detail already heard is read back straight away. Otherwise it is asked for, then read back.

| The caller | What happens |
|---|---|
| Says a clear yes | The detail is confirmed: `REACHED` |
| Says something short that no rule knows, with nothing against it ("bang on") | Asked for a yes or a no. If the next reply has nothing against it either, the detail is confirmed |
| Gives another value, waiting or interrupting | It replaces the old one and is read back in turn |
| Says a plain no to a name | The closest other match is offered once ("Did you mean Juniper Lane?"), then the name is asked for again |
| Says a plain no to a number, or it was unclear | The keypad is offered. A number keyed in is not read back |
| Cannot use the keypad | Back to voice. This costs no try |
| Says something unclear | The read-back is repeated: "Please say yes or no" |
| Says there is none, such as no deadline | The detail is removed: `REACHED` |
| Changes something else instead of answering | `CHANGED`, and Triage decides again |

| Does not have the ticket number | `GAVE_UP`: a person follows up |

On the phone, the employee-number read-back says that a push will follow. A number that is already agreed is not asked about again, because an agreed employee number is fixed for the call.

Each value turned down and each answer that cannot be used costs one of the goal's `tries`. After the last one the result is `GAVE_UP`.

A symptom and "did it work before" are not read back. A device is `UNRESOLVED`. A ticket that is missing and one that is somebody else's get the same words, and a keyed ticket number goes to Triage either way, which refuses it with the right reason. A spoken one goes there as `UNRESOLVED` once a verified caller has given it in two replies ([why](../adr/VOI-23-anothers-ticket.md)).

**Agreeing to a write.** The question names the action, the target, and what the caller gave that goes in the record. A deadline that was only heard is left out. If Triage sent a ticket status, that is said first. The caller can interrupt it with a no (`DECLINED`) or a change (`CHANGED`).

| The caller | Result |
|---|---|
| Says a clear yes, without interrupting | `REACHED`, with a `Confirmation` |
| Says no, at any point | `DECLINED` |
| Says it is still broken, when asked to record a fix | `DECLINED` with the attempt `STILL_FAILING`, and the steps go on |
| Changes a detail, with or without a yes | `CHANGED`. The new value is only heard, so Triage has it read back |
| Says it is not the right one | Asked once which one it should be, then `CHANGED`, or `DECLINED` if they name no other. A ticket that was found by its workspace is asked for by workspace |
| Is unclear | Asked once more in plainer words, then `GAVE_UP`: nothing is written and a person follows up |
| Says it is not just them, with nothing new | Unclear, not a no ([why](../adr/VOI-14-answers-to-the-write-question.md)) |
| Says yes and to add, log or report it | `REACHED`: those words name what was read out |

Naming another workspace for a note drops the ticket that was found for the old one.

**Whatever was asked,** `Asker` in `agents/asking.py` sees to these first:

| The caller | What happens |
|---|---|
| Is silent once | The question is repeated in the same words |
| Is silent twice in a row | The support app is offered. A clear yes, or a third silence, is `SILENT` |
| Answers over the offer | Digits for that number count, and so does a value that is read back next. At a read-back or write question, so do a refusal and a correction. A yes never does |
| Says something else to the offer | The question is asked once more. Another silence is `SILENT` |
| Mentions a compromise, also over several utterances | `SECURITY_CONCERN`. The words are kept as a new need. "Do I give you my pin?" is not one |
| Hangs up | `HUNG_UP` |

Silence costs no try. After something that was only told, such as a ticket status, it does not count.

**What counts as a yes** is decided by rules in `domain/conversation/consent.py`. No yes is ever a model's ([VOI-34](../adr/VOI-34-model-reads-unclear-replies.md)). Every word has to be a yes, filler, or part of the question. "Okay" alone, a condition, a yes with a change, guesses that disagree, and a yes said over the question are not a yes.

A read-back is freer, because nothing is written. `nothing_against` accepts a reply of up to `longest_unlisted_yes` words (5, counted over the whole reply) that no rule could read, if nothing in it denies, doubts, asks, corrects, brings news, or asks us to wait or to speak differently ("one moment", "slow down"). The agent also checks that no word is in, or close to one in, the name of a workspace, service, place, person or access level, since that may be a correction that was half heard or misheard ("plain" for Juniper Plane). Such a reply counts only at the second read-back of the same value, which says "Please say yes or no": one remark that no rule can read may be anything. A write never uses this.

**A no that no rule can read** ([VOI-34](../adr/VOI-34-model-reads-unclear-replies.md)): at the second write question, the `conversation` model role reads the reply (prompt `read_reply`). If it answers `refuses`, the goal ends `DECLINED`. Any other answer changes nothing, and a model never gives a yes. A correction is looked for first. A reply with something withheld is never sent, and with no model the reply stays unclear. Read-backs never use it.

A misheard word is only found when its first three letters survived, because that is how the catalog is searched: "male" alone is not taken for Staff Mail.

**What is said** comes from `deskagent/config/spoken.json`. It is checked at startup: every prompt is there, holds no number of its own, has the right blanks, and stays under 40 words with everything filled in.

**Saying goodbye.** What was done for each need, with its reference, and then the goodbye, in as few turns as fit under 40 words. A ticket the caller may hear about, whose status has not been said yet in this call, gets its status instead: a finished ticket is offered no note, so this is where its state is told (DESK-RECORDS-2026 section 1). A need that was handed off says nothing of the ticket's state. A refused ticket gets words of its own (`ticket_refused`), the same when there is no such ticket.

**Trying a step.** `StepGiver` in `agents/trying_steps.py` reads the article again, says one step word for word, and asks whether the original problem is gone: "Restart the media service. Then try Huddle Meetings again. Does it work now?"

Before any step is said, every step of the article is checked. The result is `GAVE_UP`, and nothing is said, if the article is no longer current, a step names a password, a code or a recovery secret (`step_secrets` in `conversation.json`; any code counts, except those in `step_harmless`, such as an error code), a step tries to give the desk orders (`injection.json`), or a step does not fit in one turn.

| The caller | Result |
|---|---|
| Says it works, or a plain yes | `FIXED`. Nothing is written until they also agree to the record |
| Says it still fails, or a plain no | `STILL_FAILING` |
| Says only "okay", "done" or "one moment" | Asked whether it works now. The first time costs no try |
| Is unclear, or only partly better | Asked once more, then `NO_ANSWER`, and Triage hands off |
| Cannot do the step | The step is said once more, then `COULD_NOT_TRY` |
| Does not want to | `COULD_NOT_TRY` |
| Speaks over the step | Never a result. A change is taken, otherwise the step is said again |
| Changes the head count, place or service | `CHANGED`, and Triage decides again. "My colleague has it too", with no number, clears the count, so Triage asks for it |

Rules read the answer first (`domain/conversation/step_result.py`). Only words they cannot read go to the `conversation` model role (prompt `step_result`). The model cannot call it fixed when any guess denies or doubts it. With no model, the caller is asked once more.

## Understanding a reply

`agents/conversation.py` is the reader behind the agent.

```python
settings = load_settings()     # deskagent/config/conversation.json; refuses a bad file
ports = call.ports_for(Agent.CONVERSATION)                    # from the guard gateway, for this call
conversation = Conversation.for_call(ports, llm, settings)    # a new one for every call

understood = await conversation.open(context, opening)
understood = await conversation.hear(context, facts, Slot.RESOURCE, need_number, reply)
```

Never share a `Conversation` or its name search between calls. The guarded ports belong to one call: they refuse another call, and must see every lookup a call relies on.

Both return an `Understood`: the new `facts` and an `answer`. Only the orchestrator records the facts, with `approvals.facts_are`. The revision goes up once for a reply that changed anything.

| `answer` | What it means |
|---|---|
| `RECORDED` | Read the detail back before using it. It is only heard |
| `NOTHING_TO_RECORD` | The caller answered, such as "no deadline". Do not ask again |
| `ASK_AGAIN` | Unclear, or about something else |
| `UNRESOLVED` | A device. `said` holds the caller's words, for an agent that may read devices |
| `NOT_SPOKEN` | Silence, keypad or hangup |

Three more calls serve the agent: `key_in` records keypad digits, `second_choice` puts in the next closest name, and `correct` finds what the caller changed when they were asked something else.

`degraded` is true when a model was needed and none answered, so code alone read what was said. The caller's words are still kept. Which models failed is for the trace, which the [model adapter](llm.md) writes.

A failed lookup raises a `PortError` and changes nothing. A model that is down, declines or answers in the wrong shape does not raise: whatever part of the opening it missed is kept, word for word, as one need, and replies are read by code.

## Who reads what

At a question for one detail, step 5 comes last and only for three details ([VOI-36](../adr/VOI-36-a-model-reads-unfamiliar-answers.md)).

1. Code reads a reply about one detail. If words are left over that are neither the answer nor filler, the model reads it too.
2. The model reads every opening. Pieces with pauses between them are joined first (`domain/conversation/pauses.py`): the likeliest guess of each, then the others, one at a time. It returns words, never an ID, using the prompt `deskagent/prompts/read_caller.v2.md`, pinned in `prompts.lock`.
3. Code drops anything the model returns that is not in a guess, word for word, then looks it up. A detail of more than `maximum_detail_words` words (100) is dropped too, and asked for.
4. A need's statement has to be in the likeliest guess, because Triage classifies from it. Otherwise the whole likeliest guess is kept.
5. **An answer about `scope`, `service` or `principal` that is still unread goes to a model for a value** (`agents/answer_reader.py`, prompt `read_answer`), from the first such answer. The value is only heard, so it is read back and needs the caller's yes.

| Detail | What the model may return | What code checks |
|---|---|---|
| `scope` | A number, or `unclear`. After `unclear` the next question asks for a rough number | It is from 1 to 9999 |
| `service` | One name from the services this run has already looked up, or `none` | It is on that list. With an empty list no model is asked |
| `principal` | The name or number, in the caller's own words | The words were said and are not part of a longer number. Then the person is looked up. Part of a name is enough when only one person has it, and a misheard name has to be a whole one |

Nothing is taken from an answer that corrects, denies or doubts itself, and a value the caller turned down is not offered again in that call unless they say it themselves in words the rules can read. An answer with something withheld is never sent. With no model, or a value that fails its check, the question is asked again and the try is spent, as before. A reply to a read-back or a write question never comes here.

| Detail | Read as |
|---|---|
| `resource`, `service`, `location`, `principal` | The closest name in the catalog or directory. Two records with the same name are unclear. So is a building the caller puts in a site it is not in, because the site decides which incidents match. A site named for another reason ("normally at Corrievale, but today in Potter House") does not count |
| `service` when the caller names a workspace | Both are recorded. Its runners-up are under `resource` |
| `employee_id`, `principal` by number | A number the directory knows. A less likely guess is not used once a likelier one ruled a number out |
| `ticket_ref` | The digits with `ticket_prefix`, from `minimum_ticket_digits` to `maximum_ticket_digits` of them. A year is not a reference. Conversation cannot check that the ticket exists |
| `scope` | People affected, counting the caller. "The two of us and three others" is 5, and unclear unless nothing else is said about the others, or that they are affected too ("have the same problem"). So is "me and three others who are fine". A number that is not about people, such as a floor, or that the caller denies ("not ten people"), is unclear |
| `deadline` | A time with am, pm or noon. A range, or "after three pm", is unclear. So is a time in the same clause as another day ("three pm tomorrow"), because the facts hold no day. The day the call started, by weekday or date, is today |
| `worked_before` | Yes or no, or words such as "it worked yesterday". Unclear if the yes or no is about the fault ("no, this has never happened before"), if the two disagree, or if there is doubt before the answer or directly on it. "No idea what happened" is not about the answer |
| `symptom` | The caller's words, unless they only say "I don't know" |

A less likely guess is used only when no likelier one said anything about the detail: "just me" never overrides "not just me".

If the guard takes a searched word for a secret, that word is skipped.

When the reply to a question about the whole call comes back from the model as a need with no details, it is taken as the answer said again, not as a new need.

When the caller says there is none ("it's my own", "no deadline"), a value that was only heard is cleared.

Words the caller ruled out ("not Larkspur Glen") or left open ("this one or that one") are not recorded. This also holds for words the model copied out: "three pm" from "some time after three pm" is dropped. The model never changes what code read for the detail we asked about.

A new workspace also replaces a heard service it does not belong to, and a new service drops a heard workspace of another one.

A whole problem with a different service or workspace, raised in reply to a question, becomes its own need. A different name alone may be a correction, so it stays with the need.

A problem the caller only mentions again does not become a second need, when it is about the same workspace or service. What was missing is added, and the first symptom is kept. A different ticket, person or access level, or a fault beside an access request, is a new need.

A new value replaces the old one, even one the caller agreed to, and is only heard until it is read back. The agreed employee number is the exception.

`conversation.runners_up(slot, need_number)` gives the other names it could have been, for when the caller says no.

## Known limits

Of the talking:

- A symptom told together with a head count does not replace the one we have ("two others have lost it too").
- Words that nothing could read are not kept, unless they show a compromise. A new problem raised by interrupting needs the model.
- A compromise first mentioned during the goodbye is missed.
- With no model, or when the model finds no need, the opening is kept as one need in the caller's words, and the details are asked for one at a time. Code still finds a ticket number said as "it four seven one two" ([VOI-29](../adr/VOI-29-ticket-number-without-a-model.md)). So is a deadline, which is only heard until it is read back. A workspace said only in the opening is then lost.
- An answer to the question about a deadline may give an hour alone. It is read as the one in the working day (`working_day` in `conversation.json`), so "before three" is 15:00, and it is read back like any deadline. A part of the day said right after the hour decides instead ("by ten this evening" is 22:00) ([VOI-8](../adr/VOI-8-offering-a-deadline.md)).
- Four readings follow what the client's callers say ([VOI-29](../adr/VOI-29-what-the-clients-callers-say.md)): colleagues who share the problem are counted with the caller, an answer to the service question may give one word of the name, a person is read back to the service by their ID, and "multi factor" is a second factor.
- An opening that says one word of a service's name and nothing else, such as "um hello the vpn", names that service as heard ([VOI-29](../adr/VOI-29-a-service-named-alone.md)). An opening that says more is asked which service it is.
- A model's answer is put right in three ways before it is recorded ([VOI-29](../adr/VOI-29-needs-the-model-misreads.md)): a statement copied around words the screen withheld is kept, two needs in one reply that name the same ticket are one, and a need for access with a ticket number said outside its own words is two.
- Without a model, a change is looked for only among the details that belong to the write. "It's for my colleague" is then unclear, so it is asked again and handed off.
- "Yes" said over the end of the question is asked again.

- A caller who says midway that it is the other laptop is not understood, so the call ends in a handoff.
- A caller who says no to recording a fix is handed off, even with steps left. So is one who could not do a step. Both change in the next part of VOI-23.
- A step before a silence that ends the call is not in the step log.

Of the reading:

Words that show doubt ("I don't think it's just me") are unclear, never an answer. So is a request that is "for me" when somebody else is mentioned, or a name of which only a shared word was said.

Each of these stays because the caller is asked again or hears a read-back, unless it says otherwise ([VOI-29](../adr/VOI-29-real-model-openings.md)).

- When no model answers, an opening said in pieces is kept whole, as one need.
- A second problem said along with a location, that the model gives no details, is kept only if it holds one of the `trouble_signs` in `conversation.json` or a word of asking. Otherwise it is lost, and nothing asks for it again.
- "No, I never had this before" is read as never having worked: "this" may be the fault or the access.
- Six build-set names are misheard as another real one, or two buildings are said: workspaces in B043, B224, B287, B319 and B343, and the building in B186. The read-back puts them right.
- Comparing a very long symptom takes up to 0.8 s and holds up other calls meanwhile. `maximum_detail_words` limits it.
- A known problem mentioned again without its workspace or service ("it's still freezing") becomes a new need, unless it is said along with a location and is clearly the same trouble with the same thing. A known request, a word only mentioned in passing ("when I open mail") or one new word ("the screen is broken") keeps it as a new need.
- "As soon as possible" and "tomorrow" are not clock times, so the caller is asked again.
- A name search stops after `maximum_searches` lookups for one reply (40). Build-set answers need 16 at most.
- Extra details inside a symptom, or a head count beside a deadline, are not picked up, so the caller is asked again.
- The model sometimes shortens a name ("huddle" for Huddle Meetings). If two services fit, the caller is asked which one it is ([A larger model for Conversation](../adr/terra-reads-callers.md)).
- When the model copies only the site out of "Corrievale, in Potter House", the site is recorded as heard and the building is lost.
- When the model takes a need from a less likely guess, the need's statement is the whole of the likeliest guess, also if that holds two needs.
- A cut-off search is not narrowed when its first word was misheard and shortened.

## Modules

| Module | Job |
|---|---|
| `domain/conversation/names.py` | How alike two names are, and ranking |
| `domain/conversation/numbers.py`, `details.py` | Numbers, counts, times, levels, yes or no |
| `domain/conversation/pauses.py` | Joins an opening said in pieces |
| `domain/conversation/days.py` | Whether a time is on another day than the call |
| `domain/conversation/places.py` | Whether a building was put in another site |
| `domain/conversation/wording.py` | Whether nearby words rule an answer out or leave it open |
| `domain/conversation/said.py` | Checks words were said, and finds what is left over |
| `domain/conversation/filling.py` | Puts details into the facts |
| `agents/name_finder.py` | Searches the catalog and directory, and keeps the results for the call |
| `agents/detail_reader.py` | One detail from what was said about it |
| `agents/caller_reading.py` | What the model is given and returns |
| `agents/conversation.py` | What a reply or an opening says, as facts |
| `domain/conversation/consent.py` | Whether a reply is a yes, a no, or neither |
| `domain/conversation/reply_question.py` | What the model is asked about a reply no rule can read |
| `domain/conversation/spoken.py` | Times and counts as people say them |
| `agents/spoken_config.py`, `agents/wording.py` | What is said, and filling it in |
| `agents/asking.py` | Silence, the offer of the app, a compromise said midway |
| `agents/replies.py` | Silence, keypad and consent in one reply |
| `domain/conversation/step_result.py`, `step_question.py` | How a step went: the rules, and what the model is asked |
| `domain/conversation/step_text.py` | Whether a step asks for a secret |
| `agents/getting_details.py`, `agents/trying_steps.py`, `agents/agreeing.py` | The three kinds of goal |
| `agents/talking.py` | The agent the orchestrator uses |

## Tests

`tests/component/test_spoken_calls.py` runs 31 build-set calls end to end on the mock service, scored by the client's checker. 17 have a model scripted for the opening only, and 14 use no model. The Critic is the real one, with a model that says yes to whatever its code checks passed.

`tests/component/test_spoken_self_help.py` runs the 51 build-set calls that start as a problem only the caller has, scored by the checker. Real recorded answers read the openings, and the rules alone read each step's result. The three M11 calls are left out: the recorded reading loses who has the second problem.

`tests/component/test_fresh_world.py` runs a whole queue in wording held back from the build set, with no model. Never copy its phrases into the code, the config or a test.

`tests/component/test_conversation_build_set.py` puts every spoken answer in the build set through the agent, behind the guard gateway and with no model. The model's reading of the openings is tested only on the scripted model until real answers are recorded. The command for that is in [llm.md](llm.md#one-model-on-the-openings).
