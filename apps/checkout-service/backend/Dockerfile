FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY sdk/python /app/sdk/python
COPY apps/checkout-service/backend /app/apps/checkout-service/backend

WORKDIR /app/apps/checkout-service/backend
RUN uv pip install --system --no-cache -e /app/sdk/python -e .

EXPOSE 8081

CMD ["uvicorn", "checkout_backend.main:app", "--host", "0.0.0.0", "--port", "8081"]
