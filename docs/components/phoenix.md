# Phoenix

Shows a run's traces in [Arize Phoenix](https://arize.com/docs/phoenix), call by call: which agent did what, what the desk asked the service, what each model was sent and answered, what a guard stopped, in order and with times. It is off unless you switch it on, and it never delays a call or stops a run. Why it works this way: [phoenix-traces](../adr/phoenix-traces.md).

The [dashboard](dashboard.md) sums a whole run up on one page. Phoenix is for opening one call.

## Use it

```sh
docker compose -f compose.phoenix.yaml up -d --wait     # Phoenix, on this machine only
DESK_PHOENIX__ENABLED=true uv run python -m deskagent.cli run --mode offline --service-url URL --run-dir RUN
```

Then open http://127.0.0.1:6006. The run prints its project and how much it sent:

```
phoenix: 1204 spans sent to project desk-offline-3f9a2c1b7d4e
phoenix: 56 spans were not sent: load them with: python -m deskagent.cli phoenix --run-dir RUN
```

A run that was not sent, or only partly, is loaded from its folder. This can be run again and again:

```sh
uv run python -m deskagent.cli phoenix --run-dir RUN [--checker-report report.json]
```

It needs no `--mode` and no `--service-url`: it reads both from the run folder. With `--checker-report` each call is labelled with the client's checker's results: `checker` (passed or failed), one `checker <name>` for each check, and `checker violations`.

`docker compose -f compose.phoenix.yaml down` stops Phoenix and keeps what it holds. Add `--volumes` to throw that away.

## What you see

| In Phoenix | What it is |
|---|---|
| A project | One run, named `desk-<mode>-<the first 12 characters of the run's ID>` |
| A trace | One call. One more trace holds what the run did outside any call |
| The span at the top of a trace | The call, named by its ID, from its first event to the end of its last |
| The blocks under it | One each time an agent takes over, named for the agent: `conversation`, `triage`, `identity`, `critic`, `ticket`, `orchestrator`. It holds that agent's events until another agent acts |
| The spans under a block | One for each line of `traces.jsonl`, in order |

| Event | Shown as | Red when |
|---|---|---|
| A request to the service | `request <method>:<route>`, a tool | The service gave no answer, or a 5xx |
| A model step | `model <role>`, with the model, the tokens, the prompt's version and hash, and what it was sent and answered | No model answered |
| A retry or a change of a breaker | `<dependency> <event>` | A breaker opened |
| Something a guard stopped | `guard <name>`, a guardrail | Never: that is the guards working |
| A step, a turn, a reply time, a read from the graph | `step <kind>`, `turn <act>`, `reply time`, `graph <operation>` | Never |

Every field of an event is on its span as `desk.<field>`.

A span is sent only when nothing can be added to it any more, because Phoenix keeps the first copy. So a block appears when the next agent takes over, and a call's own span once the call is closed. Until then, and for a call that `--recover` has still to finish, Phoenix lists the call under its first event. The span above what happened outside any call comes when the run has ended with every call closed.

## What a model was sent and answered

A model row shows the prompt, the data it was filled with and the answer, as Input and Output.

| | |
|---|---|
| What is shown | Exactly what the model was sent: the secret filter has already cut out what it suspects, and a `SecretStr` is asterisks |
| An answer that may hold a secret | Replaced by `(not shown: the answer may hold a secret)`, by the same check that keeps such an answer out of the recordings |
| Where it goes | To Phoenix, with the event's span. Never into a trace, `traces.jsonl` or the database |
| When there is none | A span that was dropped, a run loaded from its folder, and a run with a database show the model row without text |
| To switch it off | `DESK_PHOENIX__MODEL_TEXT=false` |

On a live call the data is what the caller said, after the filter. It stays on this machine: Phoenix accepts no other address.

## How it is sent

| When | What happens |
|---|---|
| Without a database | Each event is sent as soon as the trace file holds it, a batch at a time, in the background |
| With a database | The traces reach the run folder when the run ends, and are loaded into Phoenix then |
| Phoenix does not answer at the start | A warning in the log. The run goes on |
| Phoenix does not take a batch | The batch is dropped and never sent again. After 3 failures in a row a breaker stops sending for 30 seconds |
| More than 20,000 spans wait | The rest are dropped |
| The run ends | What still waits gets 10 seconds more. The run says how many spans were not sent |
| The run is cut short | What waits is dropped. `--recover` sends the whole trace file again, and Phoenix keeps one copy of each span |

**Span IDs.** A span's ID is made from the run's ID and the line number of its event in `traces.jsonl`. So an event has the same ID whether it was sent while the run went on, sent again after `--recover`, or loaded from the folder, and Phoenix keeps one copy. The same event on two lines is two spans.

## Settings

Under `phoenix` in `config/base.yaml`:

| Setting | Shipped | What it is |
|---|---|---|
| `enabled` | false | `DESK_PHOENIX__ENABLED=true` switches sending on. The `phoenix` command does not need it |
| `url` | `http://127.0.0.1:6006` | Only an address on this machine is accepted, whatever sets it |
| `model_text` | true | Whether Phoenix is also shown what each model was sent and answered |
| `timeout_seconds` | 2 | For one request |
| `batch_spans`, `waiting_spans` | 200, 20000 | The most in one request, and the most that wait |
| `finish_seconds` | 10 | For what still waits when the calls are done |
| `breaker` | 3, 10, 0.5, 30 | As for the service |

`compose.phoenix.yaml` starts Phoenix 22.1.0 with sign-in off, bound to `127.0.0.1`, reporting nothing about its use and fetching nothing from the internet. `PHOENIX_PORT` moves it to another port; set `DESK_PHOENIX__URL` to match.

## Code

| Where | What |
|---|---|
| `observability/phoenix_spans.py` | An event as a span, the IDs, the blocks, a whole run's spans, the checker's labels. It sends nothing |
| `ports/traces.py` | `TraceMirror`: shown each event the trace file holds, with its line number. `ModelTexts`: shown the text of a model request |
| `observability/model_report.py`, `adapters/llm/requests.py` | Hand over the text of each request, apart from its trace |
| `adapters/files/trace_file.py` | Tells the mirror, and reads a trace file back with its line numbers |
| `adapters/phoenix/otlp.py` | The OpenTelemetry message, which the desk builds itself |
| `adapters/phoenix/client.py` | One request with a time limit and a breaker, and no retries |
| `adapters/phoenix/mirror.py` | Sends while the run goes on, and hears from the checkpoints when a call is closed |
| `adapters/phoenix/load.py` | Loads a run folder, and labels its calls |

## Tests

`tests/phoenix/` and `tests/component/test_phoenix_run.py` use a pretend Phoenix on this computer, with no Docker. `make check-phoenix` runs `tests/phoenix/test_phoenix_contract.py` against the real one in Docker, to show that the pretend one keeps spans the same way. CI does not run it yet.

## Limits

- **Phoenix says 200 before it stores a span.** "Sent" means Phoenix took it. Load the folder again if a run looks incomplete.
- **A run with a database is not shown while it goes on.** Its trace file is written at the end, so its events have no line numbers until then.
- **Load a run with a database once it is complete.** If such a run is loaded, then recovered so that the database adds events it had missed, the trace file is written again with those events in between, and later lines get new numbers. Phoenix then holds some spans under old numbers. Delete the project in Phoenix and load the folder again.
- **Model text is only in what was sent while the run went on.** Loading a folder fills in a missing model row, but without its text.
- **A call that was never closed has no span of its own,** however long ago the run ended. Its last block is missing too.
- **What a call did after it was closed** is in a block of its own, which may end later than the call's span. Loaded from the folder, it joins the block before it when the agent is the same.
- **A model row starts when the model answered,** not when it was asked: that is the time its trace holds.
- **A run sent before blocks were added** keeps its flat shape. Delete its project in Phoenix and load the folder to see blocks.
- **A run from before the desk kept a history** (VOI-9) has no run ID, so it cannot be loaded.
- **Moving to a newer Phoenix:** change the image in both compose files and run `make check-phoenix`.
