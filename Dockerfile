# Runs the same checks as CI in a clean Linux container: `make docker-check`.
# This is not the deployed image.
FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.11-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends make \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy

RUN useradd --create-home app && mkdir /app && chown app /app
USER app
WORKDIR /app

# Dependencies first, so a code change does not download them again.
COPY --chown=app pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-install-project
COPY --chown=app . .
RUN uv sync --locked

# Everything is installed now, so the checks must not reach the network.
ENV UV_OFFLINE=1
CMD ["make", "check"]
