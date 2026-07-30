"""ArbBot command-line entrypoint."""
from __future__ import annotations

import argparse
import asyncio

from arbbot.common.logging import get_logger

log = get_logger("cli")


def main() -> None:
    parser = argparse.ArgumentParser(prog="arbbot", description="ArbBot control CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ingest", help="Run the ingestion loop")
    sub.add_parser("pipeline", help="Run embed -> match -> validate -> detect pipeline")
    sub.add_parser("api", help="Run the FastAPI app (uvicorn)")
    sub.add_parser("backtest", help="Run the backtest replay engine")
    sub.add_parser("rebuild-index", help="Rebuild the FAISS index from Postgres")

    kill = sub.add_parser("kill", help="Toggle the kill switch")
    kill.add_argument("state", choices=["on", "off"])

    args = parser.parse_args()

    if args.cmd == "ingest":
        from arbbot.ingestion.runner import run

        asyncio.run(run())
    elif args.cmd == "pipeline":
        from arbbot.pipeline import run

        asyncio.run(run())
    elif args.cmd == "api":
        import uvicorn

        from arbbot.common.config import get_settings

        uvicorn.run("arbbot.api.app:app", host="0.0.0.0", port=get_settings().api_port)
    elif args.cmd == "backtest":
        from arbbot.backtest.replay import run

        asyncio.run(run())
    elif args.cmd == "rebuild-index":
        from arbbot.embeddings.worker import rebuild

        asyncio.run(rebuild())
    elif args.cmd == "kill":
        from arbbot.common.config import get_settings
        from arbbot.common.redis_client import get_redis

        async def _toggle() -> None:
            r = get_redis()
            key = get_settings().kill_switch_key
            if args.state == "on":
                await r.set(key, "1")
                log.warning("kill switch ENABLED")
            else:
                await r.delete(key)
                log.info("kill switch disabled")

        asyncio.run(_toggle())


if __name__ == "__main__":
    main()
