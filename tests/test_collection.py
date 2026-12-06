import asyncio
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from lxml import html

import collector
import settings
import sources
import storage


class CollectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.at = datetime(2026, 12, 6, 9, tzinfo=settings.MSK)
        for obj, name, value in ((settings, "DB", Path(tmp.name) / "fx.db"),
                                 (settings, "now", lambda: self.at)):
            mock = patch.object(obj, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        storage.initialize()

    def test_idempotent_snapshots_keep_origin_day(self):
        self.assertTrue(storage.claim("royal", self.at))
        pt = storage.Point("royal:USDT/RUB", "2026-12-04T07:24:00+00:00", 83.8, "observed")
        storage.save_snapshot("royal", self.at, [pt], 101)
        self.assertFalse(storage.claim("royal", self.at + timedelta(hours=2)))
        next_day = self.at + timedelta(days=1)
        self.assertTrue(storage.claim("royal", next_day))
        storage.save_snapshot("royal", next_day, [pt], 101)
        data = storage.dashboard(next_day.date(), 7)
        self.assertEqual(len(data["history"]), 1)
        self.assertEqual(data["latest"][pt.series]["day"], "2026-12-04")
        self.assertEqual(data["latest"][pt.series]["collected"], next_day.isoformat())

    def test_partial_yahoo_retry_combines_successes(self):
        storage.claim("yahoo", self.at)
        p = storage.Point("yahoo:USD/RUB", "2026-12-06", 80, "observed")
        storage.save_snapshot("yahoo", self.at, [p])
        self.assertFalse(storage.claim("yahoo", self.at + timedelta(minutes=1)))
        self.assertTrue(storage.claim("yahoo", self.at + timedelta(minutes=21)))
        rest = [storage.Point("yahoo:"+pair, "2026-12-06", v, "observed")
                for pair, v in (("USD/RUB", 82), ("EUR/RUB", 90), ("EUR/USD", 1.1))]
        storage.save_snapshot("yahoo", self.at, rest)
        data = storage.dashboard(self.at.date(), 30)
        self.assertEqual(data["latest"][p.series]["value"], 80)
        self.assertEqual(data["runs"][0]["state"], "ok")

    def test_telegram_outage_does_not_block_other_sources(self):
        cbr = [storage.Point("cbr:"+pair, "2026-12-05", 90, "official") for pair in ("EUR/RUB", "USD/RUB")]
        async def yahoo(_http, pair, _day):
            return [storage.Point("yahoo:"+pair, "2026-12-05", 1.2, "observed")]
        async def future(_http, pair, at):
            return storage.Point("rbc:"+pair, at.isoformat(), 82.0, "sampled")
        with patch.object(sources, "cbr_today", AsyncMock(return_value=cbr)), \
             patch.object(sources, "yahoo", yahoo), \
             patch.object(sources, "rbc_future", future), \
             patch.object(sources, "telegram_snapshot", AsyncMock(side_effect=TimeoutError)):
            asyncio.run(collector.collect())
        results = {row["source"]:row["state"] for row in storage.dashboard(self.at.date(), 30)["runs"]}
        self.assertEqual(results, {"cbr":"ok","yahoo":"ok","rbc":"ok","profx":"error","royal":"error"})

    def test_cross_index_uses_matching_source_and_date_in_existing_history(self):
        storage.archive([storage.Point("cbr:EUR/RUB", "2026-09-05", 100.5693, "official"),
                         storage.Point("cbr:USD/RUB", "2026-09-05", 86.5857, "official"),
                         storage.Point("yahoo:EUR/USD", "2026-09-05", 1.162613981762918, "observed")])
        data = storage.dashboard(date(2026,9,5), 7)
        self.assertEqual(data["latest"]["cbr:EUR/USD"]["value"], 1.1615)
        self.assertEqual(data["latest"]["yahoo:EUR/USD"]["value"], 1.162613981762918)
        storage.archive([storage.Point("cbr:USD/RUB", "2026-09-06", 86, "official")])
        later = storage.dashboard(date(2026,9,6), 7)
        self.assertNotIn("cbr:EUR/USD", later["latest"])
        crosses = [r for r in later["history"] if r["series"] == "cbr:EUR/USD"]
        self.assertEqual([r["day"] for r in crosses], ["2026-09-05"])

    def test_futures_cross_needs_two_contracts_from_one_observation(self):
        def point(pair, at, v):
            return storage.Point("rbc:"+pair, at.isoformat(), v, "sampled")
        first = self.at
        storage.claim("rbc", first)
        storage.save_snapshot("rbc", first, [point("USD/RUB", first, 86.22)])
        self.assertNotIn("rbc:EUR/USD", storage.dashboard(first.date(), 7)["latest"])
        second = first + timedelta(minutes=21)
        storage.claim("rbc", second)
        storage.save_snapshot("rbc", second, [point("EUR/RUB", second, 100)])
        self.assertNotIn("rbc:EUR/USD", storage.dashboard(first.date(), 7)["latest"])
        third = second + timedelta(minutes=21)
        self.assertTrue(storage.claim("rbc", third))
        storage.save_snapshot("rbc", third, [point("USD/RUB", third, 85), point("EUR/RUB", third, 102)])
        data = storage.dashboard(first.date(), 7)
        self.assertEqual(data["latest"]["rbc:USD/RUB"]["value"],85)
        self.assertEqual(data["latest"]["rbc:EUR/USD"]["value"],1.2)
        self.assertEqual(data["runs"][0]["state"],"ok")

    def test_futures_card_checks_instrument_and_ignores_other_prices(self):
        page = "<main><h1>Фьючерс (USDRUBF)</h1><div><i>USD/RUB F</i><p>₽ 86,22</p></div><p>₽ 12,30</p></main>"
        self.assertEqual(sources.futures_price(page,"USD/RUB"),86.22)
        with self.assertRaises(ValueError):
            sources.futures_price(page,"EUR/RUB")
        with self.assertRaises(ValueError):
            sources.futures_price(page.replace("<p>₽ 86,22</p>", ""), "USD/RUB")

    def test_archive_does_not_replace_observation(self):
        day = self.at.date().isoformat()
        series = "yahoo:USD/RUB"
        storage.archive([storage.Point(series, day, 90, "close")])
        storage.claim("yahoo", self.at)
        storage.save_snapshot("yahoo", self.at, [storage.Point(series, day, 88, "observed")])
        storage.archive([storage.Point(series, day, 99, "close")])
        self.assertEqual(storage.dashboard(self.at.date(), 1)["history"][0]["value"], 88)

    def test_cbr_nominal_and_requested_date(self):
        def handler(req):
            self.assertEqual(req.url.params["date_req"], "06/12/2026")
            xml = '<ValCurs Date="05.12.2026"><Valute ID="R01235"><Value>825,50</Value><Nominal>10</Nominal></Valute></ValCurs>'
            return httpx.Response(200, text=xml)
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
                return await sources.cbr_today(c, self.at.date())
        point = asyncio.run(run())[0]
        self.assertEqual((point.day, point.value), ("2026-12-05",82.55))

    def test_post_date_uses_moscow_timezone(self):
        node = html.fromstring('<div><time datetime="2026-12-03T22:03:00+00:00"></time>'
                               '<div class="tgme_widget_message_text">USDRUB: 81,5/82,1<br/>EURRUB: 92/93</div></div>')
        day, rows = sources.post_points(node, "profx", date(2026,11,7), date(2026,12,6))
        self.assertEqual(day, date(2026,12,4))
        self.assertEqual({p.series:p.value for p in rows}, {
            "buy:USD/RUB":81.5,"sell:USD/RUB":82.1,"buy:EUR/RUB":92,"sell:EUR/RUB":93})

    def test_invalid_quote_never_saved(self):
        for value in (float("nan"), float("inf"), -1, 0):
            with self.assertRaises(ValueError):
                storage.Point("royal:USDT/RUB", "2026-12-06", value, "post")

    def test_scheduler_waits_for_moscow_morning_and_catches_up(self):
        async def once(hour):
            clock = self.at.replace(hour=hour)
            with patch.object(settings, "now", return_value=clock), \
                 patch.object(settings, "MORNING", self.at.time()), \
                 patch.object(collector, "collect", AsyncMock()) as collect, \
                 patch.object(asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError)):
                with self.assertRaises(asyncio.CancelledError):
                    await collector.scheduler()
                return collect.await_count
        self.assertEqual(asyncio.run(once(8)), 0)
        self.assertEqual(asyncio.run(once(9)), 1)
        self.assertEqual(asyncio.run(once(17)), 1)


if __name__ == "__main__":
    unittest.main()
