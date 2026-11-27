FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY sdk/python /app/sdk/python
COPY apps/shopkart /app/apps/shopkart

WORKDIR /app/apps/shopkart
RUN uv pip install --system --no-cache -e /app/sdk/python -e .

EXPOSE 8081

CMD ["uvicorn", "shopkart.main:app", "--host", "0.0.0.0", "--port", "8081"]
