# Configuration and startup

Code: `deskagent/settings.py`, `deskagent/bootstrap.py`, `deskagent/cli.py`. Decision: `docs/adr/VOI-2-repo-ci-and-config.md`.

## How values are chosen

Later layers win:

1. `deskagent/config/base.yaml`
2. `deskagent/config/<mode>.yaml`
3. `DESK_` environment variables, with `__` between levels, such as `DESK_LOGGING__LEVEL`
4. Command-line flags: `--mode`, `--service-url`

The mode (`offline`, `live` or `deployed`) and the service URL have no default.

```sh
uv run python -m deskagent.cli check-config --mode offline --service-url http://127.0.0.1:8770
```

It exits 0 when the configuration is valid and 2 with a `config error:` line when it is not.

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

Reaching one hands the call off.

`identity.retry_wait_seconds` (2, and 0 offline) is the wait before the second push: [Identity](identity.md).

## Logging

`bootstrap` makes one JSON handler the only log handler. It removes known secret values from the message, traceback and stack, and also catches uncaught errors. Pass `extra={"call_id": ...}` to tag a line with its call.

## Limits

- Only secrets held in settings are removed. What a caller says is not covered here; the secret filter is VOI-5.
- A secret that a library cuts short inside its own error message will not match.
- A library that adds its own log handler after startup would skip the redactor. Check this when adding a vendor SDK.
- Never pass a secret as a command-line flag. The argument parser repeats flags it doesn't know.
