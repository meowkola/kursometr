import math
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import settings

SERIES = {}
for pair in ("USD/RUB", "EUR/RUB"):
    for code, label in (("cbr", "Банк России"), ("yahoo", "Yahoo Finance"),
                        ("buy", "ProFX · покупка"), ("sell", "ProFX · продажа")):
        SERIES[f"{code}:{pair}"] = (pair, label)
SERIES["yahoo:EUR/USD"] = ("EUR/USD", "Yahoo Finance")
SERIES["royal:USDT/RUB"] = ("USDT/RUB", "Royal")
for pair in ("USD/RUB", "EUR/RUB"):
    SERIES["rbc:" + pair] = (pair, "Фьючерсы РБК")
PROVIDER_SERIES = {source: [] for source in ("profx", "royal", "cbr", "yahoo", "rbc")}
for key in SERIES:
    code = key.split(":")[0]
    PROVIDER_SERIES["profx" if code in ("buy", "sell") else code].append(key)

CROSS_SOURCES = {"cbr": "Банк России", "rbc": "Фьючерсы РБК"}
DISPLAY_SERIES = {**SERIES, **{source + ":EUR/USD": ("EUR/USD", label)
                              for source, label in CROSS_SOURCES.items()}}


@dataclass(frozen=True)
class Point:
    series: str
    stamp: str
    value: float
    kind: str

    def __post_init__(self):
        if self.series not in SERIES or not math.isfinite(self.value) or self.value <= 0:
            raise ValueError("Invalid quotation")
        if len(self.stamp) == 10:
            date.fromisoformat(self.stamp)
        elif datetime.fromisoformat(self.stamp).tzinfo is None:
            raise ValueError("Source timestamp needs a timezone")

    @property
    def day(self):
        if len(self.stamp) == 10:
            return self.stamp
        return datetime.fromisoformat(self.stamp).astimezone(settings.MSK).date().isoformat()


@contextmanager
def connection():
    settings.DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.DB, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with connection() as db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS quotes(
                day TEXT, series TEXT, value REAL NOT NULL, stamp TEXT NOT NULL, kind TEXT NOT NULL,
                PRIMARY KEY(day, series)
            );
            CREATE TABLE IF NOT EXISTS snapshots(
                day TEXT, series TEXT, value REAL NOT NULL, stamp TEXT NOT NULL, kind TEXT NOT NULL,
                collected TEXT NOT NULL, PRIMARY KEY(day, series)
            );
            CREATE TABLE IF NOT EXISTS runs(
                day TEXT, source TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL, touched TEXT NOT NULL, PRIMARY KEY(day, source)
            );
            CREATE TABLE IF NOT EXISTS post_ids(source TEXT PRIMARY KEY, message_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS imports(
                source TEXT PRIMARY KEY, through_day TEXT, attempted TEXT NOT NULL
            );
        """)


def archive(points):
    with connection() as db:
        db.executemany("INSERT OR IGNORE INTO quotes VALUES(?,?,?,?,?)",
                       [(p.day, p.series, p.value, p.stamp, p.kind) for p in points])


def save_snapshot(source, at, points, message_id=None):
    day = at.date().isoformat()
    with connection() as db:
        paired = (source == "rbc" and {p.series for p in points} == set(PROVIDER_SERIES["rbc"])
                  and len({p.stamp for p in points}) == 1)
        for p in points:
            if p.day > day:
                continue
            inserted = db.execute("""INSERT INTO snapshots VALUES(?,?,?,?,?,?) ON CONFLICT(day,series)
                DO UPDATE SET value=excluded.value,stamp=excluded.stamp,kind=excluded.kind,
                collected=excluded.collected WHERE ?""",
                (day, p.series, p.value, p.stamp, p.kind, at.isoformat(), paired))
            if not inserted.rowcount:
                continue
            db.execute("""INSERT INTO quotes VALUES(?,?,?,?,?) ON CONFLICT(day,series)
                DO UPDATE SET value=excluded.value,stamp=excluded.stamp,kind=excluded.kind
                WHERE (quotes.kind IN ('close','post','official') AND excluded.kind='observed') OR ?""",
                       (p.day, p.series, p.value, p.stamp, p.kind, paired))
        if message_id:
            db.execute("INSERT OR REPLACE INTO post_ids VALUES(?,?)", (source, int(message_id)))
        keys = PROVIDER_SERIES[source]
        marks = ",".join("?" for _ in keys)
        count, stamps = db.execute(f"""SELECT COUNT(*),COUNT(DISTINCT stamp) FROM snapshots
                                   WHERE day=? AND series IN ({marks})""", (day, *keys)).fetchone()
        complete = count == len(keys) and (source != "rbc" or stamps == 1)
        state = "ok" if complete else "partial" if count else "error"
        db.execute("UPDATE runs SET state=?, touched=? WHERE day=? AND source=?",
                   (state, settings.now().isoformat(), day, source))


def claim(source, at, retry_minutes=20, retry_failed=False):
    day = at.date().isoformat()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM runs WHERE day=? AND source=?", (day, source)).fetchone()
        if row:
            minutes = (at - datetime.fromisoformat(row["touched"])).total_seconds() / 60
            retry = retry_failed and (row["state"] in ("error", "partial") or minutes >= retry_minutes)
            if row["state"] == "ok" or not retry and (row["attempts"] >= 4 or minutes < retry_minutes):
                return False
        db.execute("""INSERT INTO runs VALUES(?,?,1,'running',?) ON CONFLICT(day,source)
            DO UPDATE SET attempts=runs.attempts+1,state='running',touched=excluded.touched""",
                   (day, source, at.isoformat()))
    return True


def cross_rates(rows):
    by_stamp = {(r["series"], r["stamp"]): r for r in rows}
    for usd in rows:
        source, pair = usd["series"].split(":")
        if source not in CROSS_SOURCES or pair != "USD/RUB":
            continue
        eur = by_stamp.get((source + ":EUR/RUB", usd["stamp"]))
        if eur and eur["value"] > 0 and usd["value"] > 0:
            yield {**usd, "series": source + ":EUR/USD", "kind": "cross",
                   "value": round(eur["value"] / usd["value"], 4)}


def dashboard(today, days):
    start = (today - timedelta(days=days - 1)).isoformat()
    end = today.isoformat()
    with connection() as db:
        history = [dict(r) for r in db.execute("SELECT * FROM quotes WHERE day BETWEEN ? AND ? ORDER BY day", (start, end))]
        latest = [dict(r) for r in db.execute("""SELECT q.* FROM quotes q JOIN
            (SELECT series,MAX(day) day FROM quotes WHERE day<=? GROUP BY series) last
            USING(series,day) ORDER BY q.series""", (end,))]
        runs = [dict(r) for r in db.execute("SELECT source,state,touched FROM runs WHERE day=? ORDER BY source", (end,))]
        snapshots = [dict(r) for r in db.execute("SELECT * FROM snapshots WHERE day=?", (end,))]
    indexed = {r["series"]: r for r in latest}
    if any(run["source"] == "rbc" for run in runs):
        for series in PROVIDER_SERIES["rbc"]:
            indexed.pop(series, None)
    for r in snapshots:
        r["day"] = r["stamp"][:10] if len(r["stamp"]) == 10 else datetime.fromisoformat(r["stamp"]).astimezone(settings.MSK).date().isoformat()
        indexed[r["series"]] = r
    history.extend(list(cross_rates(history)))
    history.sort(key=lambda row: row["day"])
    indexed.update({r["series"]: r for r in cross_rates(indexed.values())})
    return {"today": end, "start": start, "schedule": settings.MORNING.strftime("%H:%M"),
            "history": history, "latest": indexed, "runs": runs, "series": DISPLAY_SERIES,
            "provider_count": len(PROVIDER_SERIES)}
