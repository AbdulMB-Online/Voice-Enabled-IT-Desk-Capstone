# Traces in Arize Phoenix

**Date:** 2026-12-31 · **Status:** Accepted by Abdul in the grilling session, with the assumptions confirmed and three changes made by him afterwards. After a trial voice call he changed two more decisions: model text is shown, and a call is divided into blocks by agent (all marked below). Review by a teammate is still to come. There is no ticket for this work. It builds on [VOI-9](VOI-9-database.md) and [VOI-18](VOI-18-dashboard.md). How to use it: [Phoenix](../components/phoenix.md).

**Context:** A run's traces are kept in its folder, and the dashboard sums them up once for the whole run. Nobody can open one call and see, in order and with times, what the desk asked the service, which model answered and what a guard stopped.

**Decision**

- **Phoenix runs on this machine, in Docker,** bound to `127.0.0.1` like the database. No trace leaves the machine and no vendor needs approval.
- **`phoenix.url` accepts only an address on this machine** (changed by Abdul). A file or a variable that names another machine stops the app, so the decision above holds whatever sets the address.
- **Sign-in is off.** Phoenix 21 and later ask for a key by default, even to receive traces. The run folder already holds the same traces as a plain file here, so a key would protect nothing more.
- **A trace still holds no text.** `TraceEvent` is sent as it is: IDs, codes, times, models, prompt versions and token counts. It has no field for a prompt, an answer or a caller's words (VOI-9), and that stays so: no shared contract changes, and the run folder and the database hold what they held before.
- **Phoenix is also shown what each model was sent and answered** (changed by Abdul after the trial call; first decided against). The text goes from the model adapter to Phoenix with the event's span, and nowhere else. It is what the model was sent, so the secret filter has already been through it, and it has already gone to the model's vendor: a Phoenix that accepts only this machine exposes less. An answer is shown only if the filter would leave it as it is, the check that already keeps an answer out of the recordings. `phoenix.model_text` switches it off. No ready-made instrumentation of a model SDK is used: it would copy requests before our filter's check on answers.
- **Two ways in.** Each event is sent while the run goes on. A command loads a finished run's folder, which also fills in whatever the live sending lost.
- **A span's ID is the run's ID and the line number of its event in the trace file** (changed by Abdul). Both ways in then give an event the same ID, also when the same event happens twice and after a recovery, and Phoenix keeps one copy.
- **One trace for each call, divided into blocks by agent** (changed by Abdul after the trial call; first decided flat). A block begins each time another agent's event follows in the trace file, and holds that agent's events until the next agent acts. An event says which agent it belongs to, so nothing is guessed and no contract changes. Nothing is nested further, because an event has no link to a parent.
- **A call's span is sent when the call is closed, and not before** (changed by Abdul). A block is sent when the next agent takes over, by the same rule. Phoenix keeps the first copy of a span, so one sent for a call that `--recover` later finishes would leave the call's length frozen at the interruption. The span above what happened outside any call waits in the same way, for a run that has ended with every call closed.
- **A project for each run,** named from the mode and the run's ID, so Phoenix's totals are that run's totals. The run folder's name is not used, because a folder can be moved between sending and loading.
- **Off unless it is set,** in every mode. CI, the evals, the chaos runs and scored runs send nothing unless asked.
- **Phoenix never stops a run.** If it cannot be reached at startup there is a warning. During a run a span that cannot be sent is dropped, and the end of the run says how many and how to load them.
- **Only real failures are errors:** a request the service failed or timed out, a model step that no model answered, and a breaker opening. A guard stop, a retry that then worked and a Critic "no" are not, as on the dashboard.
- **Our own sender.** The desk builds the OpenTelemetry message and posts it with `httpx`, through our time limit and breaker and with no retries. The OpenTelemetry SDK's sender retries by itself and that cannot be switched off, which CLAUDE.md does not allow.
- **The checker's results come with the folder load.** Given `--checker-report`, the command labels each call's span with whether it passed, each check and its violations. The spans it finds there already are left as they are.

**Checked on a real Phoenix 22.1.0.** `make check-phoenix` asks the same of it and of the pretend Phoenix that every other test uses.

| Check | Result |
|---|---|
| Five events sent, their block and the span of their call not yet | One trace of 5 spans, with none above the others |
| The block and the call's span sent afterwards | The call is at the top, with the block and the 5 events under it |
| All 7 sent twice more, same project and IDs | Still 7 spans |
| A model span sent with its text | Phoenix shows it as the span's input and output |
| The same span IDs sent to a second project | Nothing stored there, and the sender was still told 200 |
| The checker's labels sent twice | One label of each name, on the call's span |

**Rejected:** Phoenix's hosted service (an outside service holding call data); prompts and answers in a trace or the run folder (VOI-9 stands); one block for each agent over the whole call (the order between agents is lost); nesting by time (guessed, so sometimes wrong); a parent link in `TraceEvent` (a shared contract, for a later pull request if wanted); refusing to start without Phoenix (a viewer should not cost a run); holding spans to send again (the folder load does this with no state); a span ID from what an event holds (it needs a count of equal events that a recovery would have to rebuild); Phoenix beside the database in `compose.yaml` (Docker then asks for the database's passwords before it starts Phoenix).

**Consequences**

- **The trace file tells Phoenix,** not the tracer: an event is sent once the file holds it, with its line number. A recovered run first sends what the file already held, so its gaps are filled and a recovered call's span covers what the call did before.
- **A run with a database is not shown while it goes on.** Its trace file is written when the run ends, so its events have no line numbers until then. They are loaded into Phoenix at that moment.
- **A run with a database should be loaded once it is complete.** If it is loaded and then recovered so that the database adds events it had missed, the file is written again with those in between, and later lines get new numbers. The project then has to be deleted in Phoenix and loaded again.
- **Phoenix's breaker reports to the log, not to the traces.** A run folder is the same with Phoenix on or off, which is also what keeps the line numbers the same.
- A 200 from Phoenix means received, not stored. The count at the end of a run is of sends that were refused or timed out.
- **Model text exists only in what was sent while the run went on.** A dropped span, a folder load and a run with a database show the model row without it, because nothing on disk holds it.
- **What a caller said on a live call is in Phoenix,** after the filter, as part of what a model was sent. The filter is not exhaustive. This is accepted because Phoenix is on this machine only, and `phoenix.model_text` is there for a run where it is not.
- A call that is never closed never gets a span of its own.
- One more container, started by `compose.phoenix.yaml`, and one small package (`opentelemetry-proto`).
- CI does not run `make check-phoenix` yet. Adding it is a change to the shared workflow.

**Assumptions, as confirmed**

1. Events outside any call go in one trace for the run.
2. A model event becomes an LLM span with the model, the tokens, and the prompt's name, version and hash. A request and a graph read become tool spans, a guard stop a guardrail span, and steps, turns and reply times plain spans.
3. The settings are under `phoenix` in `base.yaml`, with `DESK_PHOENIX__` overrides. The breaker counts transport failures only.
4. The command is `deskagent.cli phoenix --run-dir RUN [--checker-report FILE]`. The harness does not call it.
5. The image is pinned to the version the checks ran on, with a named volume, and with its own usage reports and outside requests switched off.
6. Tests use a pretend Phoenix, and opt-in tests run against the container, as `make check-db` does for PostgreSQL.
