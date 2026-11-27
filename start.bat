@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ============================================
echo   FlagTrace - Starting Full Stack
echo ============================================

if not exist ".env" (
    if exist ".env.example" (
        copy /Y ".env.example" ".env" >nul
        echo [INFO] Created .env from .env.example
    )
)

echo [1/4] Building and starting Docker Compose services...
docker compose up -d --build
if errorlevel 1 (
    echo [ERROR] docker compose up failed. Is Docker Desktop running?
    exit /b 1
)

echo [2/4] Waiting for Flagsmith (http://localhost:8000/health) and FlagTrace API (http://localhost:8080/healthz)...
powershell -NoProfile -Command "$deadline = (Get-Date).AddMinutes(4); while ((Get-Date) -lt $deadline) { try { $r1 = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 http://localhost:8000/health; $r2 = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 http://localhost:8080/healthz; if ($r1.StatusCode -eq 200 -and $r2.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Seconds 3 }; exit 1"
if errorlevel 1 (
    echo [WARN] Timed out waiting for health endpoints; continuing anyway.
)

echo [3/4] Bootstrapping Flagsmith project, flags, keys, and webhook...
python scripts\bootstrap_flagsmith.py
if errorlevel 1 (
    echo [WARN] bootstrap_flagsmith.py failed or python not found. You can run it manually later.
) else (
    echo [INFO] Refreshing shopkart and flagtrace-api with updated .env keys...
    docker compose up -d shopkart flagtrace-api
)

echo [4/4] Seeding sample incidents for dashboard exploration...
docker cp scripts\seed_demo.py flagtrace-flagtrace-api-1:/tmp/seed_demo.py >nul 2>&1
docker compose exec -T flagtrace-api python /tmp/seed_demo.py
if errorlevel 1 (
    echo [WARN] seed_demo.py failed; you can re-run it after API startup.
)

echo.
echo ============================================
echo   FlagTrace Stack is UP!
echo   Dashboard:   http://localhost:3000
echo   API Docs:    http://localhost:8080/docs
echo   Flagsmith:   http://localhost:8000
echo   Grafana:     http://localhost:3001
echo   Prometheus:  http://localhost:9090
echo   ShopKart:    http://localhost:8081
echo ============================================
