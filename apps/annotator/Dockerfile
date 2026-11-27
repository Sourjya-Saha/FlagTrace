FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir uv

COPY apps/annotator /app/apps/annotator
WORKDIR /app/apps/annotator
RUN uv pip install --system --no-cache -e .

CMD ["python", "-m", "flagtrace_annotator.main"]
