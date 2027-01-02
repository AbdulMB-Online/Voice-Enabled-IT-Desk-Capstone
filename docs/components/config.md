# Configuration and startup

Code: `deskagent/settings.py`, `deskagent/bootstrap.py`, `deskagent/cli.py`. Decision: `docs/adr/VOI-2-repo-ci-and-config.md`.

## How values are chosen

Later layers win:

1. `deskagent/config/base.yaml`, then `models.yaml`
2. `deskagent/config/<mode>.yaml`
3. `DESK_` environment variables, with `__` between levels, such as `DESK_LOGGING__LEVEL`
4. Command-line flags: `--mode`, `--service-url`

The mode (`offline`, `live` or `deployed`) and the service URL have no default.

```sh
uv run python -m deskagent.cli check-config --mode offline --service-url http://127.0.0.1:8770
```

It exits 0 when the configuration is valid and 2 with a `config error:` line when it is not.

## Using a `.env` file

```sh
cp .env.example .env    # then fill it in. Git ignores .env
uv run --env-file .env python -m deskagent.cli check-config
```

`.env.example` holds only what a live run needs. `env.example` lists every variable. Delete a line you do not fill in: a blank value is not the same as an unset one.

## Adding settings in your ticket

1. Subclass `Section` in `settings.py` and add it as a field of `Settings`.
2. Put values in `base.yaml`, not in code. Use a mode file only for what differs.
3. Add each new variable to `env.example`, without a value. A test fails if you forget.
4. Type secrets as `SecretStr`. Set them in the environment only; a YAML file that holds one stops the app. The log redactor picks them up by type.
5. Call `get_secret_value()` only inside `adapters/`. A test enforces this.

## Call limits

| Under `calls` | Default | What it limits |
|---|---|---|
| `at_once` | 4 | Calls worked together |
| `tries_per_detail` | 3 | Tries for one detail |
| `turns` | 30 | Turns on one call |
| `turns_to_finish` | 3 | Turns kept for the goodbye |
| `steps` | 60 | Steps the orchestrator takes on one call |
| `rounds_without_progress` | 3 | Times Triage is asked the same thing |
| `quote_seconds` | 3 | Time to read the incidents and articles a call quotes |
| `model_summary` | false | Whether a model may rewrite the details of a call summary |
| `offer_deadline` | true | Whether a caller is asked once for a deadline before a request, a note or a lost-access ticket is proposed |

Reaching one of the counts hands the call off. `quote_seconds` does not: the quote that was not read in time is left out.

## Incident emails

All under `notifier`. What they do: [notifier](notifier.md).

| Setting | Default | What it sets |
|---|---|---|
| `real_messages` | false | Whether anything is really sent |
| `fewest_affected` | 3 | An incident with fewer people gets no email |
| `tries_before_fallback` | 3 | Failed tries before the banner and the text message |
| `finish_seconds` | 30 | Time for what is left when the calls are done |
| `look_after_seconds` | 5 | The shortest wait before the sent history is believed |
| `backoff.base_seconds`, `cap_seconds` | 1, 300 | The longest wait before another try starts at the base, doubles, and stops at the cap |
| `breaker.*` | as for the service | When to stop sending to ClickSend, and for how long |
| `clicksend.history_pages` | 10 | Pages of the sent history to read before giving up |

## Faults compared across calls

The `signals` settings are listed in [signals](signals.md).

## Retries and the breaker

All under `service`. What they do: [resilience](resilience.md).

| Setting | Default | What it sets |
|---|---|---|
| `connections` | 5 | Connections open at once to the service, and so requests out at once. One past that waits its turn, untimed |
| `reads.attempts` | 3 | Sends of one read, the first included |
| `reads.deadline_seconds` | 12 | Time for all attempts of one read and the waits between |
| `reads.backoff.base_seconds`, `cap_seconds` | 0.1, 1 | The longest wait before a retry starts at the base, doubles, and stops at the cap |
| `resend.base_seconds`, `cap_seconds` | 0.25, 2 | The same, before a second push, write or handoff, or before trying again a call start that never left |
| `breaker.failures_in_a_row` | 5 | Requests in a row with no answer that open the breaker. A read counts once, after its retries |
| `breaker.window`, `failure_rate` | 20, 0.5 | Or this share of the last requests, once that many were counted |
| `breaker.open_seconds` | 30 | How long it stays open before one read probes |
| `breaker.wait_for_recovery_seconds` | 300 | How long calls not yet started wait, in all, for one outage |

How many times a push, a write or a handoff may be sent is not a setting. Those limits are safety rules and stay in code.

## Database

All under `database`. Without the two logins, records stay in memory. How to set it up: [database](database.md).

| Setting | Default | What it sets |
|---|---|---|
| `url`, `trace_reader_url` | none | The app's login and the one that reads traces. Set both or neither, in the environment only |
| `admin_url` | none | The login `init-db` uses. A run never does |
| `connect_timeout_seconds` | 2 | Time to connect |
| `connections` | 5 | Connections open at once for the app |
| `operations.attempts`, `deadline_seconds`, `backoff` | 3, 2, 0.05 to 0.5 | As for `reads` above, for one read or save |
| `breaker` | 5, 20, 0.5, 30 | As for the service. There is no wait for recovery: calls go on without the database |

## Models

In `models.yaml`: the models of each role, their time limits and their rests. What they do, and the variables for keys: [models](llm.md). A list, such as the models of one role, is one variable written as JSON. A role with a single model stops the app.

## Voice

Under `voice`, and used by a live call only: [voice](voice.md). `vendors_approved` is `false` until a person sets it. That the page is on `127.0.0.1` is not a setting.

## Phoenix

Under `phoenix`, and off as shipped: [Phoenix](phoenix.md). `url` accepts only an address on this machine, so no file and no variable can send traces anywhere else.

## Logging

`bootstrap` makes one JSON handler the only log handler. It removes known secret values from the message, traceback and stack, and also catches uncaught errors. Pass `extra={"call_id": ...}` to tag a line with its call.

## Limits

- Only secrets held in settings are removed. What a caller says is not covered here; the secret filter is VOI-5.
- A secret that a library cuts short inside its own error message will not match.
- A library that adds its own log handler after startup would skip the redactor. Check this when adding a vendor SDK.
- Never pass a secret as a command-line flag. The argument parser repeats flags it doesn't know.
