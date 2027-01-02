# Dashboard

One HTML page about one run. Why it works this way: [VOI-18](../adr/VOI-18-dashboard.md). Its graphics: [dashboard-graphics](../adr/dashboard-graphics.md).

```sh
make harness-run      # makes the page after the run, and prints where it is
uv run python -m deskagent.cli dashboard --run-dir RUN_FOLDER [--checker-report report.json] [--service-state state.sqlite] [--out FILE]
                     [--live-calls FOLDER...] [--compare FOLDER...]
uv run python -m deskagent.cli dashboard --run-dir RUN_FOLDER --watch    # while the run goes on
```

`make harness-run` gives the page both files. Without the checker's report or the service's state file, the targets that need them are "not measured" ([why](../adr/measure-build-plan-targets.md)).

`--live-calls` takes folders of microphone calls (`.state/live/...`) and puts their reply times on this run's page. Nothing else of them is counted. `--compare` takes folders of other harness runs (`.state/harness/...`) and adds the table "Runs compared". A folder that holds no run is left out, and the page says so ([why](../adr/measure-build-plan-targets.md)). With `--watch`, these folders are read again for each page, like the run itself.

For a load test, run with `DESK_CALLS__AT_ONCE=72`.

The page is `dashboard.html` in the run folder, unless `--out` says otherwise. Open it in any browser. The command needs no mode, service address or key, and changes nothing but the page. `--watch` stops when the run ends. A run that was cut short never ends, so stop that with Ctrl-C.

Exit codes: 0 when the page was made or the watch was stopped, 2 when the folder holds no run, the config file is wrong or the page cannot be written.

## What it shows

| Section | From |
|---|---|
| The six figures at the top | The sections below. Violations are read from their target, so a run with no calls is "not measured" |
| Where the calls went | `calls/`: contained, handed off, a new incident or a specialist ticket, and calls with no result |
| Targets | Section 6 of the build plan: met, missed, or not measured and why. A measured target has a meter, with a line at the goal. For first-contact resolution, also how many more calls may miss |
| Runs compared | Only with `--compare`. One row for each run, the oldest first, with a mark on runs that worked other calls |
| How calls ended, who took over, checking who the caller is | `calls/` |
| Violations | The checker's report. Without one, "not measured" |
| Duplicates, unlinked reports, approver, article | The checker's report, and for the last two the state file |
| Handle time | Words in the state file, and the time in the traces |
| Stopped by our guards, attempts to give the desk orders | `guard` traces |
| Cost | Tokens in `model` traces, and the prices in the config file. "At most" when more than one model used tokens, "at least" when a request timed out, "about" when both did. Speech is not included |
| Speed | Simulated calls: from what the caller says to the desk's next turn. The first turn counts from the start of the call, which brings the caller's opening. Live calls: the reply time, with those from `--live-calls` |
| Models, models passed over | `model` traces. The bar splits each role's requests into first choice, a backup and no answer |
| Retries and breakers | `resilience` traces |
| How long calls took, what calls cost | The rows of the calls table, counted in ranges of a round width. Each opens as a table |
| Calls | One row each. The time runs from the call's start request to the last thing done on it. A model asked after the goodbye, or after the caller hung up, is not counted. Never an employee ID, a ticket reference or a note |

## Where things are

| File | Job |
|---|---|
| `config/dashboard.json` | Targets, prices with their source, and the seconds between pages of a watch |
| `observability/dashboard/figures.py` | Works out each number from the run folder |
| `observability/dashboard/quality.py` | The targets that need the checker's report, the state file or overlapping calls |
| `observability/dashboard/targets.py` | Compares them with the targets |
| `observability/dashboard/comparison.py` | The row of each run in "Runs compared" |
| `observability/dashboard/summary.py` | Everything the page may show, and the warnings |
| `observability/dashboard/page.py` | Turns the summary into HTML. All text is escaped |
| `observability/dashboard/charts.py` | Draws the bars, meters and columns in HTML, and sorts values into columns |
| `observability/dashboard/style.py` | The page's style sheet, with the colours for light and dark |
| `adapters/files/run_records.py` | Reads a run folder and says what was damaged |
| `adapters/files/service_records.py` | Reads the mock service's state file, and keeps only counts and IDs |

**To add a model** to `models.yaml`, add its price too. A test fails without it. Update `prices_checked` when you check the prices again.

**To draw something new,** use `charts.py`: HTML and CSS only, with the figures also on the page as text. A script, a font or a picture from elsewhere fails a test.

**To show something new,** add it to the summary. Never add a field that could hold something private: a test looks for those on the page.
