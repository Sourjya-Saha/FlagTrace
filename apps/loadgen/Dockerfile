FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir locust==2.31.8

COPY apps/loadgen/locustfile.py /app/locustfile.py

CMD ["locust", "-f", "/app/locustfile.py", "--headless", "--host", "http://checkout-backend:8081", "-u", "40", "-r", "10"]
