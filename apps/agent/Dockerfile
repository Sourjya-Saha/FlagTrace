FROM python:3.12-slim

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY apps/agent /app/apps/agent
WORKDIR /app/apps/agent
RUN uv pip install --system --no-cache -e .

CMD ["python", "-m", "flagtrace_agent.main"]
