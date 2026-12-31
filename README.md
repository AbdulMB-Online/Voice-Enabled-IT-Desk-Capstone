# Voice-Enabled IT Service Desk: participant package

> **Our calls.** We build and test against our own set of 355 calls, generated from the policies, in `data/build/`. The client's 49 development calls are kept out of this repository on purpose, so they can test us later. The brief and the files in `docs/` still mention them. See `PLAN.md` and `CLAUDE.md` for the rules.

Start with the [capstone brief](BRIEF.md), the [domain primer](domain-primer.docx), and the [voice guide](docs/VOICE_GUIDE.md).

## Contents


| Path                        | What it is                                                                                                    |
| --------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `BRIEF.md`                  | Client problem, baseline, requirements, deliverables, and checkpoints                                         |
| `domain-primer.docx`        | Service desk concepts and worked examples                                                                     |
| `docs/API.md`               | Mock service reference, including the caller simulator                                                        |
| `docs/OUTPUT_CONTRACT.md`   | The structured outcome your system produces for each call                                                     |
| `docs/ASSESSMENT.md`        | Automated gates, rubric, and presentation agenda                                                              |
| `docs/VOICE_GUIDE.md`       | How the simulated calls relate to live speech, and tooling options                                            |
| `data/build/dataset.json`   | Our build world: 355 calls and the records behind them. Read it through the API, as on the holdout             |
| `data/policies/`            | Policy library, including a superseded procedure                                                              |
| `feedback/build_labels.json` | Expected handling of the build-set calls                                                                      |
| `evals/policy_set/`         | How the build set is made and checked. `SCENARIOS.md` lists every scenario and its policy section             |
| `deskagent/`                | Our system. Config files are in `deskagent/config/`                                                           |
| `harness/`                  | Runs our system on the build set and scores it                                                                |
| `tests/`                    | Our tests                                                                                                     |
| `tools/runtime.py`          | The mock service                                                                                              |
| `tools/evaluate.py`         | The automated checker                                                                                         |




## Set up and check our code

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.11 and the locked versions of everything else.

```sh
make install   # install dependencies
make hooks     # once: run ruff before each commit
make check     # everything CI runs: lint, types, import rules, tests and the build-set check
```

How configuration works: [docs/components/config.md](docs/components/config.md).

## Run the whole queue

```sh
make harness-run   # starts the service, works every build-set call and runs the checker
```

The results go to a new folder under `.state/harness/`. Offline, a question with no recorded model answer hands the call off, so gates fail for now. Details: [docs/components/orchestrator.md](docs/components/orchestrator.md).

`make evals` works the build set and changed versions of it with a test model in place of the real ones: [docs/components/evals.md](docs/components/evals.md).

When turned on, faults that several calls report are listed in the run folder for the desk lead: [docs/components/signals.md](docs/components/signals.md).

Each run also gets one page to look at, `run/dashboard.html` in that folder: [docs/components/dashboard.md](docs/components/dashboard.md).

To open one call and see what the desk did in order, a run can also be shown in Arize Phoenix on this machine: [docs/components/phoenix.md](docs/components/phoenix.md).

Records stay in memory unless you set up the optional database: [docs/components/database.md](docs/components/database.md).

This asks no model and needs no keys. To use real models, see [docs/components/llm.md](docs/components/llm.md).

## Take a call yourself

`python -m deskagent.cli live CALL-B033` opens a page where you speak to the desk. It waits for the speech vendors to be approved: [docs/components/voice.md](docs/components/voice.md).

## Run the service

The tools need Python 3.10 or later and use only the standard library. Your solution can use any stack.

> ```sh
> python tools/runtime.py serve --data data/build --state .state/build.sqlite
> curl -fsS http://127.0.0.1:8770/health
> curl -fsS http://127.0.0.1:8770/v1/calls
> ```

With uv: `uv run --python 3.12 python tools/runtime.py serve ...`.

## Check your results

The checker reads your submission and the service state file from the same run, because it checks what your system actually said and wrote.

```sh
python tools/evaluate.py --data data/build --labels feedback/build_labels.json \
  --submission submissions.json --state .state/build.sqlite --report build-report.json
```

The exit code is 0 when every gate passes, 1 when a gate fails, and 2 for an input error. The report has per-call checks, the writes the service recorded for each call, results by call type, and the gate table.

## Rules of the road

- Read build-set data through the API. Your holdout run gets only a service URL, and `dataset.json` will not be there.
- Build-set answers are for feedback. The holdout uses different people, workspaces, buildings, wording, and recognition errors. Tuning to build-set wording will cost us on the holdout.
- Use a fresh state file for every scored run. Writes, verification attempts, and lost acknowledgments are recorded in it, and the checker reads it.
- Restarting a call is allowed and recorded. Records written before the restart remain.

