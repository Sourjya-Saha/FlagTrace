@echo off
cd /d "%~dp0"

if "%~1"=="--reset" (
    echo Stopping FlagTrace stack and removing volumes...
    docker compose down -v
) else (
    echo Stopping FlagTrace stack...
    docker compose down
)
echo Done.
