# Pinned Toolchain & Dependency Versions (Day 0 Baseline)

| Layer | Version |
| --- | --- |
| Python | 3.12.x (`uv` managed `cpython-3.12.16`) |
| uv | 0.13.7+ |
| FastAPI | 0.165.0 (`>=0.115.0`) |
| Pydantic | 2.14.4 (`>=2.8.0`) |
| pydantic-settings | 2.16.3 (`>=2.4.0`) |
| SQLAlchemy | 2.1.9 (`>=2.0.30`) |
| Alembic | 1.20.1 (`>=1.13.2`) |
| psycopg[binary] | 3.3.9 (`>=3.2.0`) |
| PostgreSQL (FlagTrace DB) | `postgres:16-alpine` |
| Flagsmith | `docker.flagsmith.com/flagsmith/flagsmith:latest` (PostgreSQL `15.5-alpine`) |
| Prometheus | `prom/prometheus:v2.54.1` |
| NumPy | 2.5.5 (`>=1.26.4`) |
| APScheduler | 3.11.3 (`>=3.10.4`) |
| httpx | 0.28.1 (`>=0.27.0`) |
| ruff | 0.17.6 (`>=0.6.0`) |
| pytest | 9.2.0 (`>=8.3.0`) |
