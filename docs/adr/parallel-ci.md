# CI: tests on several workers, evals as jobs side by side

**Date:** 2026-12-31 · **Status:** Accepted by Abdul. How the parts are counted off was decided while building and is listed under the assumptions. It changes how [VOI-2](VOI-2-repo-ci-and-config.md) and [VOI-26](VOI-26-full-evals.md) run in CI, and nothing they hold.

**Context:** A CI run took 19 to 23 minutes, and `evals` once reached 22.9 of its 30. Two jobs set the wait. `check` ran 10,259 tests in one process with coverage, in 16 to 19 minutes. `evals` worked the whole build set 22 times in a row, in 17 to 21 minutes, then the database chaos runs. About 60 tests take half the test time, so having fewer tests would save little.

**Decision**

- **No test is dropped and no gate is changed.** Every pull request still runs every test, every world and every chaos run.
- **`make test` uses one worker for each processor** (`pytest-xdist`, `-n logical --dist loadfile`). A file's tests stay on one worker, so a fixture that works a whole build set for its file is made once. The coverage gates read the workers' combined data.
- **`uv run pytest` alone stays in one process,** for a debugger and for output in order.
- **The evals are five jobs:** three parts of the worlds, two parts of the chaos runs, and one job for the hostile runs and the database chaos runs.
- **`--part 2/3` shares out whatever there is.** `harness evals` and `harness chaos` count the changed worlds, or the dependencies, off in turn. Every one is in exactly one part, so a new world needs no job to be told of it. The workflow takes the number of parts from the length of its own list.
- **`make evals` is unchanged for a person:** the hostile runs, every world, then every chaos run.

**Rejected:** running the evals only on `main` or only for some paths, because authority compliance must hold on every change; naming the worlds of each job in the workflow, because a new world would be left out without a word; leaving out the slow tests on pull requests; splitting the tests over several jobs, which needs their coverage data merged.

**Consequences**

- The build set is worked once in each part of the worlds, as the twin: three times in CI, not once.
- The job called `evals` is gone. A branch rule that requires it by name would wait for ever. `main` required no named check on 2026-12-31.
- Tests of different files now run at the same moment. A test that needs a fixed port, or a file outside its own temporary folder, would fail now and then.
- With `--part`, an empty part is refused. To the commands an empty list means everything.

**Assumed**

- Worlds and dependencies are counted off in turn, not weighed by how long each takes.
- Three parts and two. More parts save little, because each job installs the packages first.
- Superseded runs are not cancelled. That was offered and not asked for.

**Measured, on a ten-core laptop:** the tests without coverage took 5.5 minutes in one process and 2.3 on four workers. The times on CI are known only once this has run there.
