# Database

Keeps the reference graph, call records and traces of each run in PostgreSQL. It is optional. Why it works this way: [VOI-9](../adr/VOI-9-database.md).

## Set it up

You need Docker. Put three passwords in `.env`, which Git ignores: `DB_ADMIN_PASSWORD`, `DB_APP_PASSWORD` and `DB_TRACE_READER_PASSWORD`. Use letters and digits only, because they also go into an address.

```sh
docker compose up --detach --wait db

set -a; . ./.env; set +a
export DESK_DATABASE__ADMIN_URL="postgresql://deskagent_admin:$DB_ADMIN_PASSWORD@127.0.0.1:5432/deskagent"
export DESK_DATABASE__URL="postgresql://deskagent_app:$DB_APP_PASSWORD@127.0.0.1:5432/deskagent"
export DESK_DATABASE__TRACE_READER_URL="postgresql://deskagent_reader:$DB_TRACE_READER_PASSWORD@127.0.0.1:5432/deskagent"

uv run python -m deskagent.cli init-db --mode offline --service-url http://127.0.0.1:8770
```

Runs and the harness now use it. To go back to memory, unset `DESK_DATABASE__URL` and `DESK_DATABASE__TRACE_READER_URL`.

The passwords are set when the database is first made. Changing `.env` later does not change them.

| Login | May | Used by |
|---|---|---|
| `deskagent_admin` | Everything | `init-db`, and deleting old runs |
| `deskagent_app` | Read and save the graph and call records. Add traces, but not read them | Runs |
| `deskagent_reader` | Read runs, call records and traces | The export. The dashboard reads the run folder instead ([VOI-18](../adr/VOI-18-dashboard.md)) |

## The run folder

| File | What it is |
|---|---|
| `calls/`, `journal/` | Each call's result and each write. **Recovery uses only these**, with or without a database |
| `traces.jsonl` | Every trace, one JSON event to a line. Without a database it is written as the run goes on. With one, it is exported at the end |
| `history.json` | The run ID, where the records are, what could not be kept, and what `--recover` can still add |
| `missed_history.jsonl` | What the database missed, one entry to a line. It is there only until the database holds every entry |
| `unconfirmed_handoffs.json` | Handoffs a person must check. See [orchestrator](orchestrator.md#handoffs-to-check) |
| `incident_emails.json`, `incident_banner.json` | Emails about new incidents, and the notices that replaced them. See [notifier](notifier.md) |
| `dashboard.html` | A page about the run, once someone or the harness makes it. See [dashboard](dashboard.md) |

A run also prints `history: complete`, or what is missing. An incomplete history does not change the exit code.

## What a trace holds

IDs, codes, lengths and times. Never a word that was said, and never a whole record.

| `kind` | One for each |
|---|---|
| `request` | Request sent to the service, a retry included. They match the service's own audit one for one |
| `graph` | Read the graph answered, so nothing was sent |
| `turn` | Turn the desk spoke, with the kind of reply |
| `step` | Step in the call's log |
| `model`, `guard`, `resilience` | Model request, blocked action, and retry or breaker change |

## When the database stops answering

- **Before the first call:** the run stops, with exit code 2.
- **During a run:** the call goes on, and reference records come from the service. Private reads and writes are refused with `cannot_keep_records`, also for a record the call has already read, and that need is handed off. So is a need that was being decided on a private record when the database stopped. This ends with the next operation the database answers, at most 30 seconds after it is back.
- **What was missed** is saved to `missed_history.jsonl`: steps, call records and traces, with every field. It is added to the database after the last call, before the export. If the file cannot be written either, `history.json` counts what was lost. Reference records are neither saved nor counted, because the service has them. An incident signal is counted, not saved (VOI-25).
- **If the database is still down at the end,** the file stays and the history is incomplete. Run again with `--recover` and the same `--run-dir`. That adds the file before it touches any call, and stops with exit code 2 if it cannot.
- **If the database refuses an entry,** the others are still added, the whole file stays, and the run says how many were refused. Adding an entry twice changes nothing.
- **The history is complete** only when the run was not cut short, nothing was lost and nothing is left to add.
- **If only the export failed,** run again with `--recover` and the same `--run-dir`.
- **To finish the run without the database,** unset the two addresses and use `--recover`. A run that began without a database cannot move into one. After that, `missed_history.jsonl` can no longer be added, and the history stays incomplete.
- **If the database no longer holds the run,** `--recover` stops with exit code 2 and changes nothing. Use the database the run began in, or finish without one.

## Delete old runs

Runs stay until you delete them. Everything that belongs to a run goes with it, so finish a run before you delete it.

```sh
docker compose exec db psql --username deskagent_admin --dbname deskagent
```

```sql
SELECT run_id, begun_at, mode, service_url FROM run ORDER BY begun_at;
DELETE FROM run WHERE run_id = '...';
DELETE FROM run WHERE begun_at < now() - interval '30 days';
```

`docker compose down --volumes` deletes the whole database.

## Change the schema

Add the next numbered file to `deskagent/adapters/postgres/schema/`, then run `init-db`. Never edit a file that has been applied: `init-db` and every run refuse a schema that does not match. Say in the file which login may use a new table.

## Test it

```sh
make check-db    # starts a throwaway PostgreSQL, runs the tests marked `database`, removes it
```

`make check` leaves these tests out, so it needs no Docker. The stores pass the same contract tests as the ones in memory (`tests/ports/`). A test that needs the database is marked `@pytest.mark.database` and uses `tests/support/postgres.py`.

## Where things are

| What | Where |
|---|---|
| Stores and schema | `adapters/postgres/` |
| Retries, deadline and breaker | `adapters/postgres/database.py` |
| Reading through the graph | `graph/read_through.py` |
| Recording a trace | `observability/tracer.py` |
| What was not kept | `observability/persistence_report.py` |
| `traces.jsonl` | `adapters/files/trace_file.py` |
| What an outage kept out | `ports/missed_history.py`, `adapters/files/missed_history.py`, `adapters/postgres/replay.py` |

## Limits

- The graph never notices a reference record that changes during a run.
- A crash can lose what was being saved at that moment, so a recovered run always reports an incomplete history.
- There is no `history` command yet. It is in `PLAN.md`.
