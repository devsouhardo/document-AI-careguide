# One image for the API, the background job and the migrations. Only the command differs.
FROM ghcr.io/astral-sh/uv:0.12.7 AS uv

FROM python:3.14-slim AS build
COPY --from=uv /uv /bin/uv
WORKDIR /srv/api
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

FROM python:3.14-slim
WORKDIR /srv/api
ENV PATH=/srv/api/.venv/bin:$PATH PYTHONUNBUFFERED=1
RUN useradd --system app
COPY --from=build /srv/api/.venv .venv
COPY . .
USER app
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
