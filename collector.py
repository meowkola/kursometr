import asyncio
import logging
from datetime import date, datetime, timedelta

import httpx

import settings
import sources
import storage

LOG = logging.getLogger("uvicorn.error")
ARCHIVE_PROVIDERS = ("profx", "royal", "cbr", "yahoo")
PROVIDERS = (*ARCHIVE_PROVIDERS, "rbc")


def client():
    return httpx.AsyncClient(headers={"User-Agent": settings.AGENT}, timeout=20, follow_redirects=True)


async def collect(retry_failed=False):
    at = settings.now()
    due = {s for s in PROVIDERS if storage.claim(s, at, retry_failed=retry_failed)}
    async with client() as http:
        async def direct(source):
            points = []
            try:
                if source == "cbr":
                    points = await sources.cbr_today(http, at.date())
                elif source == "rbc":
                    results = await asyncio.gather(*(sources.rbc_future(http, pair, at)
                                                    for pair in sources.RBC_PAGES), return_exceptions=True)
                    for result in results:
                        if isinstance(result, storage.Point):
                            points.append(result)
                        else:
                            LOG.warning("Collection rbc: %s", type(result).__name__)
                else:
                    results = await asyncio.gather(*(sources.yahoo(http, p, at.date()) for p in settings.YAHOO_SYMBOLS),
                                                   return_exceptions=True)
                    for result in results:
                        if isinstance(result, list):
                            points.extend(result)
                points = [p for p in points if p.day <= at.date().isoformat()]
            except Exception as exc:
                LOG.warning("Collection %s: %s", source, type(exc).__name__)
            storage.save_snapshot(source, at, points)

        async def telegram():
            try:
                payload = await sources.telegram_snapshot(http)
            except Exception as exc:
                LOG.warning("Telegram service: %s", type(exc).__name__)
                payload = {}
            for source in ("profx", "royal"):
                if source not in due:
                    continue
                points = []
                message_id = None
                try:
                    item = payload[source]
                    if item["ok"]:
                        points = sources.telegram_points(source, item["rates"], item["date"], "observed")
                        points = [p for p in points if p.day <= at.date().isoformat()]
                        if item.get("message_id"):
                            message_id = int(item["message_id"])
                except (KeyError, ValueError, TypeError):
                    LOG.warning("Incomplete Telegram result: %s", source)
                storage.save_snapshot(source, at, points, message_id)

        jobs = [direct(s) for s in ("cbr", "yahoo", "rbc") if s in due]
        if due & {"profx", "royal"}:
            jobs.append(telegram())
        await asyncio.gather(*jobs)


async def backfill(source, force=False):
    at = settings.now()
    day = at.date()
    through = day - timedelta(days=1)
    start = day - timedelta(days=89 if source in ("cbr", "yahoo") else 29)
    with storage.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT * FROM imports WHERE source=?", (source,)).fetchone()
        post = db.execute("""SELECT p.message_id FROM post_ids p JOIN runs r ON r.source=p.source
                           WHERE p.source=? AND r.day=? AND r.state='ok'""",
                          (source, day.isoformat())).fetchone()
        if source == "profx" and not post:
            return
        if previous and not force:
            if previous["through_day"]:
                start = max(start, date.fromisoformat(previous["through_day"]) + timedelta(days=1))
            if start > through or at - datetime.fromisoformat(previous["attempted"]) < timedelta(hours=2):
                return
        db.execute("""INSERT INTO imports VALUES(?,NULL,?) ON CONFLICT(source)
                   DO UPDATE SET attempted=excluded.attempted""", (source, at.isoformat()))
    async with client() as http:
        if source in ("profx", "royal"):
            async for batch in sources.public_archive(http, source, start, day, post[0] if post else None):
                storage.archive(batch)
        else:
            keys = sources.CBR_CODES if source == "cbr" else settings.YAHOO_SYMBOLS
            jobs = [sources.cbr_history(http, k, start, day - timedelta(days=1)) if source == "cbr"
                    else sources.yahoo(http, k, day, True) for k in keys]
            results = await asyncio.gather(*jobs, return_exceptions=True)
            for result in results:
                if isinstance(result, list):
                    storage.archive(result)
            for result in results:
                if isinstance(result, Exception):
                    raise result
    with storage.connection() as db:
        db.execute("UPDATE imports SET through_day=? WHERE source=?", (through.isoformat(), source))


async def import_history(providers=ARCHIVE_PROVIDERS, force=False):
    results = await asyncio.gather(*(backfill(s, force) for s in providers), return_exceptions=True)
    for provider, result in zip(providers, results):
        if isinstance(result, Exception):
            LOG.warning("Archive %s: %s", provider, type(result).__name__)


async def scheduler():
    while True:
        try:
            if settings.now().time() >= settings.MORNING:
                await collect()
        except Exception:
            LOG.exception("Collection loop failed")
        await asyncio.sleep(30)


async def bootstrap():
    while True:
        await import_history()
        await asyncio.sleep(60)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["collect", "backfill"])
    parser.add_argument("--retry", action="store_true", help="Retry failed sources or reimport the full archive")
    args = parser.parse_args()
    storage.initialize()
    asyncio.run(collect(args.retry) if args.command == "collect" else import_history(force=args.retry))
