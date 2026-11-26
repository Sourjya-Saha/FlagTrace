FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY apps/api/pyproject.toml /app/apps/api/pyproject.toml
COPY apps/api/README.md /app/apps/api/README.md
COPY apps/api/flagtrace_api /app/apps/api/flagtrace_api
COPY apps/api/alembic /app/apps/api/alembic
COPY apps/api/alembic.ini /app/apps/api/alembic.ini

WORKDIR /app/apps/api
RUN uv pip install --system --no-cache .

WORKDIR /app
EXPOSE 8080

CMD ["uvicorn", "flagtrace_api.main:app", "--host", "0.0.0.0", "--port", "8080", "--app-dir", "apps/api"]
