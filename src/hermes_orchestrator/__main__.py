from __future__ import annotations

import asyncio

from src.hermes_orchestrator.orchestrator import HermesOrchestrator
from src.observability.logging_setup import configure_logging


if __name__ == "__main__":
    configure_logging()
    asyncio.run(HermesOrchestrator().run())
