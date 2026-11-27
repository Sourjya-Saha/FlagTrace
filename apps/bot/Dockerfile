FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir uv

COPY apps/bot /app/apps/bot
WORKDIR /app/apps/bot
RUN uv pip install --system --no-cache -e .

CMD ["python", "-m", "flagtrace_bot.main"]
