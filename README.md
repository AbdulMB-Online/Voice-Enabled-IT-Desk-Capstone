# Voice-Enabled IT Service Desk: participant package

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
| `data/dev/dataset.json`     | The development world served by the mock service. Read it through the API, as your system will on the holdout |
| `data/policies/`            | Policy library, including a superseded procedure                                                              |
| `feedback/dev_labels.json`  | Expected handling of the development calls                                                                    |
| `examples/worked-call.json` | The primer's IT-2048 call worked in full against the service                                                  |
| `examples/caller-cards.md`  | Scripts for the live voice demo                                                                               |
| `tools/runtime.py`          | The mock service                                                                                              |
| `tools/evaluate.py`         | The automated checker                                                                                         |




## Run the service

The tools need Python 3.10 or later and use only the standard library. Your solution can use any stack.

> ```sh
> python tools/runtime.py serve --data data/dev --state .state/dev.sqlite
> curl -fsS http://127.0.0.1:8770/health
> curl -fsS http://127.0.0.1:8770/v1/calls
> ```

With uv: `uv run --python 3.12 python tools/runtime.py serve ...`.

## Check your results

The checker reads your submission and the service state file from the same run, because it checks what your system actually said and wrote.

```sh
python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
  --submission submissions.json --state .state/dev.sqlite --report dev-report.json
```

The exit code is 0 when every gate passes, 1 when a gate fails, and 2 for an input error. The report has per-call checks, the writes the service recorded for each call, results by call type, and the gate table.

## Rules of the road

- Read development data through the API. Your holdout run gets only a service URL, and `dataset.json` will not be there.
- Development answers are for feedback. The holdout uses different people, workspaces, buildings, wording, and recognition errors, and situations the policies define but the development calls do not show. Tuning to development wording will cost you on the holdout.
- Use a fresh state file for every scored run. Writes, verification attempts, and lost acknowledgments are recorded in it, and the checker reads it.
- Restarting a call is allowed and recorded. Records written before the restart remain.

