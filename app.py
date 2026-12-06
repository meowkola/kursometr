import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import collector
import settings
import storage


@asynccontextmanager
async def lifespan(app):
    storage.initialize()
    jobs = [asyncio.create_task(collector.scheduler()), asyncio.create_task(collector.bootstrap())]
    try:
        yield
    finally:
        for task in jobs:
            task.cancel()
        for task in jobs:
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="Курсометр", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=settings.ROOT / "static"), name="static")


@app.get("/")
def home():
    return FileResponse(settings.ROOT / "static" / "index.html")


@app.get("/api/dashboard")
def dashboard(days: int = Query(30, ge=1, le=90)):
    return storage.dashboard(settings.now().date(), days)


@app.get("/health")
def health():
    with storage.connection() as db:
        db.execute("SELECT 1 FROM quotes LIMIT 1").fetchone()
    return {"ok": True}
