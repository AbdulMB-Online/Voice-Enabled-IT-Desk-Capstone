# CI runs `make check`, so a pass here means a pass there.
.PHONY: check docker-check install hooks format lint types imports test build-set

check: install lint types imports test build-set

install:
	uv sync --locked

hooks:
	uv run pre-commit install

format:
	uv run ruff format deskagent tests scripts
	uv run ruff check --fix deskagent tests scripts

lint:
	uv run ruff check deskagent tests scripts
	uv run ruff format --check deskagent tests scripts

types:
	uv run mypy

imports:
	uv run lint-imports

test:
	uv run pytest --cov --cov-report=term-missing
	uv run coverage report --include='deskagent/guardrails/*,deskagent/resilience/*,deskagent/policy/*' --fail-under=100
	uv run coverage report --include='deskagent/domain/*,deskagent/agents/*' --fail-under=85

build-set:
	uv run python evals/policy_set/check_policy_set.py

# The same checks in a container with no network.
docker-check:
	docker build --tag deskagent-check .
	docker run --rm --network none deskagent-check
