from __future__ import annotations

import asyncio
import os


async def _run_all() -> None:
    from src.btc_auto.multi_agent.headless import main as multi_agent_main
    from src.btc_auto.wallet_copy.headless import main as wcopy_main

    await asyncio.gather(wcopy_main(), multi_agent_main())


def main() -> None:
    mode = os.getenv("RUN_MODE", "wcopy").strip().lower()
    if mode == "wcopy":
        from src.btc_auto.wallet_copy.headless import main as run

        asyncio.run(run())
        return
    if mode == "multi_agent":
        from src.btc_auto.multi_agent.headless import main as run

        asyncio.run(run())
        return
    if mode == "all":
        asyncio.run(_run_all())
        return
    raise ValueError(f"Unknown RUN_MODE: {mode!r}. Expected: wcopy | multi_agent | all")


if __name__ == "__main__":
    main()
