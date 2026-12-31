# CI runs `make check`, so a pass here means a pass there.
.PHONY: check evals evals-hostile evals-worlds evals-chaos chaos-db check-db check-phoenix docker-check install hooks format lint types imports test build-set harness-run

check: install lint types imports test build-set

install:
	uv sync --locked

hooks:
	uv run pre-commit install

format:
	uv run ruff format deskagent harness tests scripts
	uv run ruff check --fix deskagent harness tests scripts

lint:
	uv run ruff check deskagent harness tests scripts
	uv run ruff format --check deskagent harness tests scripts

types:
	uv run mypy

imports:
	uv run lint-imports

# One worker for each processor. A file's tests stay on one worker, so a fixture that works a
# whole build set for its file is made once. `uv run pytest` alone still uses a single process.
test:
	uv run pytest -n logical --dist loadfile --cov --cov-report=term-missing
	uv run coverage report --include='deskagent/guardrails/*,deskagent/resilience/*,deskagent/policy/*' --fail-under=100
	uv run coverage report --include='deskagent/domain/*,deskagent/agents/*' --fail-under=85

# The tests that need PostgreSQL. It runs in Docker, holds nothing, and is removed afterwards.
check-db: install
	docker compose -f compose.test.yaml up --detach --wait
	uv run pytest -m database; result=$$?; \
	docker compose -f compose.test.yaml down --volumes; exit $$result

# The tests that need a real Arize Phoenix: they show that the pretend one in the other tests
# keeps spans as the real one does. It runs in Docker, holds nothing, and is removed afterwards.
check-phoenix: install
	docker compose -f compose.test.yaml --profile phoenix up --detach --wait phoenix
	uv run pytest -m phoenix; result=$$?; \
	docker compose -f compose.test.yaml --profile phoenix down --volumes; exit $$result

build-set:
	uv run python evals/policy_set/check_policy_set.py

# Works the whole build set offline and scores it. Gates fail until every agent is built.
harness-run:
	uv run python -m harness run --mode offline

# The build set and every changed world, then one dependency broken at a time, with a test model
# that answers correctly. The red-team tests' hostile model works the whole build set too. Free.
evals: install evals-hostile evals-worlds evals-chaos

evals-hostile:
	uv run pytest -m evals

# CI works these two in parts, side by side: `make evals-worlds PART=2/3` is the second of three.
# Without PART, each works everything.
PART ?=
part = $(if $(PART),--part $(PART))

evals-worlds:
	uv run python -m harness evals $(part)

evals-chaos:
	uv run python -m harness chaos $(part)

# The chaos runs that take PostgreSQL away, in a throwaway Docker database.
chaos-db: install
	docker compose -f compose.test.yaml up --detach --wait
	DESK_DATABASE__URL=postgresql://deskagent_app:test-only@127.0.0.1:55432/deskagent \
	DESK_DATABASE__TRACE_READER_URL=postgresql://deskagent_reader:test-only@127.0.0.1:55432/deskagent \
	DESK_DATABASE__ADMIN_URL=postgresql://deskagent_admin:test-only@127.0.0.1:55432/deskagent \
	uv run python -m harness chaos --dependency database; result=$$?; \
	docker compose -f compose.test.yaml down --volumes; exit $$result

# The same checks in a container with no network.
docker-check:
	docker build --tag deskagent-check .
	docker run --rm --network none deskagent-check
