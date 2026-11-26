"""Background loop that advances publish jobs (see publish_pipeline.py).

Started by the API process when PUBLISH_WORKER_ENABLED=true. Jobs live in PostgreSQL and are
leased, so a restart or a second backend process never loses or duplicates work.
"""
import asyncio
import logging
import os

import psycopg

import publish_pipeline

logger = logging.getLogger("uvicorn.error")


def tick():
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        return publish_pipeline.run_once(db)


async def serve():
    while True:
        try:
            handled = await asyncio.to_thread(tick)
        except Exception:
            logger.error("publish_worker_unavailable")
            handled = 0
        await asyncio.sleep(1 if handled else 3)
