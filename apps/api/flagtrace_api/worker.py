"""Standalone APScheduler worker entrypoint (`python -m flagtrace_api.worker`)."""

from __future__ import annotations

import logging
import signal
import time

from flagtrace_api.db import Base, get_engine
from flagtrace_api.guardrails.scheduler import scheduler_manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("flagtrace.worker")


def main() -> None:
    """Run the FlagTrace background scheduler as a standalone worker process."""
    Base.metadata.create_all(bind=get_engine())
    scheduler_manager.start()
    logger.info("FlagTrace worker started (scheduler_running=%s)", scheduler_manager.running)

    running = True

    def _stop(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    try:
        while running:
            time.sleep(1)
    finally:
        scheduler_manager.stop()
        logger.info("FlagTrace worker stopped cleanly")


if __name__ == "__main__":
    main()
