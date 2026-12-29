"""Start the web API:  uv run python -m app.server [--port 8000]

Opens the database (or memory when DATABASE_URL is empty), the Sarvam and Tavily
clients, resumes runs a restart cut off, and serves the API and the built frontend
(frontend/dist, when it exists) on one origin.
Runs uvicorn inside our own event loop, because on Windows async psycopg needs
the selector loop (see persistence.run_async). Prints no key and no database URL.
"""

from __future__ import annotations

import argparse
import os
import sys

import uvicorn

from app.api import create_app
from app.config import load_settings
from app.persistence import open_persistence, run_async
from app.research import Researcher
from app.sarvam import SarvamClient
from app.search import TavilyClient
from app.web import DIST


async def serve(host: str, port: int) -> None:
    settings = load_settings()
    settings.require("sarvam_api_key", "tavily_api_key")
    async with open_persistence(settings.database_url) as (store, saver, saved):
        if not saved:
            print("No DATABASE_URL: runs are kept in memory and are lost when the server stops.")
        async with SarvamClient(settings) as llm:
            app = create_app(settings=settings, store=store, saver=saver, llm=llm,
                             search=TavilyClient(settings), web=DIST,
                             researcher=Researcher(settings))
            config = uvicorn.Config(app, host=host, port=port, log_level="info",
                                    proxy_headers=settings.trust_proxy, access_log=False)
            await uvicorn.Server(config).serve()


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m app.server")
    p.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = p.parse_args(argv)
    run_async(serve(args.host, args.port))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
