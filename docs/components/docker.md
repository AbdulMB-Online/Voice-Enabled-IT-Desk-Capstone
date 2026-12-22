# Docker test image

`make docker-check` builds the image and runs `make check` inside it, with no network. It needs Docker running.

- **What it is for:** showing that the checks pass on a clean Linux machine, not only on a developer's laptop.
- **What it is not:** the deployed image. Compose and the database come with VOI-9.
- **What goes in:** only what `.dockerignore` names. Everything else stays out, including `.env`, `.state/` and local notes. A new folder that the checks read must be added there and in `tests/architecture/test_docker_context.py`.
- **After changing** code or `uv.lock`, run `make docker-check` again. It rebuilds what changed.

CI does not use the image; it runs `make check` directly. Whether Docker is allowed on the holdout machine is still open in `PLAN.md`, and `make check` works without it.
