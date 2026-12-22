# Repository layout, CI and configuration

**Date:** 2026-12-22 · **Status:** Accepted

**Context:** Three people build in parallel, the system runs unattended on the holdout, and a secret or a mistyped setting must never pass unnoticed.

**Decision**

- **One environment.** `uv` with a committed lock file, on Python 3.11.
- **All packages from the start.** `deskagent/` holds every package in the build plan, empty, with the import rules enforced. Config and prompt files live inside it.
- **Config grows with the code.** VOI-2 adds the loader and the service and logging settings. Each later ticket adds its own section.
- **Four layers, later ones win:** `base.yaml`, then the file for the mode, then `DESK_` environment variables, then command-line flags.
- **No default for the mode or the service URL.** Offline mode uses scripted models, so picking it by accident would spoil a real run.
- **Fail on anything unrecognised.** An unknown key in a file or an unknown `DESK_` variable stops the app.
- **Secrets** come only from the environment. A secret written in a YAML file stops the app.
- **Strict type checking on all of `deskagent/`,** not only the three packages `CLAUDE.md` names.
- **`main` is protected:** CI must pass and someone other than the author must approve.

**Rejected:** `pip` with a requirements file or Poetry; each ticket creating its own package; defining every config section now; warning about unknown variables; a default mode.

**Consequences**

- Every command needs a mode, including the holdout run.
- A stray `DESK_` variable on a machine stops the app until it is removed.
- Branch protection is switched on by hand in the GitHub settings, and may need a paid plan if the repository is private.

**Assumed, and confirmed with the decisions**

- CI is GitHub Actions on every pull request and on `main`.
- The offline harness joins CI with VOI-8, when there is an agent to run.
- The app never reads `.env` itself. `uv` or Docker loads it.
- Logs are JSON from the standard library, with known secret values removed.
- Docker files arrive with the database (VOI-9). Changed 2026-12-22: a test image was added early (`docs/components/docker.md`). Compose and the database still come with VOI-9.
- The planted-secret test covers a config error and a simulated adapter failure. The real failed model call is added in VOI-7.
