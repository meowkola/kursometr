import asyncio
import re
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

import httpx
from lxml import html

import settings
from storage import Point

CBR_CODES = {"R01235": "USD/RUB", "R01239": "EUR/RUB"}
RBC_PAGES = {"USD/RUB": "https://www.rbc.ru/quote/ticker/338247",
             "EUR/RUB": "https://www.rbc.ru/quote/ticker/338243"}


def number(text):
    return float(str(text).replace(" ", "").replace("\xa0", "").replace(",", "."))


def cbr_day(s):
    return datetime.strptime(s, "%d.%m.%Y").date().isoformat()


async def cbr_today(client, day):
    response = await client.get(settings.CBR, params={"date_req": day.strftime("%d/%m/%Y")})
    response.raise_for_status()
    root = ET.fromstring(response.content)
    stamp = cbr_day(root.attrib["Date"])
    return [Point("cbr:" + CBR_CODES[v.attrib["ID"]], stamp,
                  number(v.findtext("Value")) / number(v.findtext("Nominal")), "official")
            for v in root.findall("Valute") if v.get("ID") in CBR_CODES]


async def cbr_history(client, code, start, end):
    response = await client.get("https://www.cbr.ru/scripts/XML_dynamic.asp", params={
        "VAL_NM_RQ": code, "date_req1": start.strftime("%d/%m/%Y"), "date_req2": end.strftime("%d/%m/%Y")})
    response.raise_for_status()
    return [Point("cbr:" + CBR_CODES[code], cbr_day(v.attrib["Date"]),
                  number(v.findtext("Value")) / number(v.findtext("Nominal")), "official")
            for v in ET.fromstring(response.content).findall("Record")]


async def yahoo(client, pair, day, historical=False):
    response = await client.get(f"{settings.YAHOO}/{settings.YAHOO_SYMBOLS[pair]}",
                                params={"interval": "1d", "range": "3mo" if historical else "1d"})
    response.raise_for_status()
    data = response.json()["chart"]["result"][0]
    series = "yahoo:" + pair
    if not historical:
        meta = data["meta"]
        stamp = datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)
        return [Point(series, stamp.isoformat(), number(meta["regularMarketPrice"]), "observed")]
    values = data["indicators"]["quote"][0]["close"]
    points = []
    for ts, value in zip(data.get("timestamp", []), values):
        trading_day = datetime.fromtimestamp(ts, settings.MSK).date()
        if value is not None and trading_day < day:
            points.append(Point(series, trading_day.isoformat(), number(value), "close"))
    return points


def futures_price(page, pair):
    root = html.fromstring(page)
    symbol = pair.replace("/", "") + "F"
    if not any(f"({symbol})" in title.text_content() for title in root.xpath("//h1")):
        raise ValueError("Unexpected futures contract")
    labels = root.xpath("//*[not(*) and normalize-space(text())=$label]", label=pair + " F")
    for label in labels:
        for block in label.iterancestors():
            if block.tag in ("main", "body") or block.xpath(".//h1"):
                break
            values = block.xpath(".//p[starts-with(normalize-space(.),'₽')]/text()")
            if len(values) == 1 and re.fullmatch(r"₽\s*\d+(?:[.,]\d+)?", values[0].strip()):
                return number(values[0].strip()[1:])
    raise ValueError("Missing futures price on the identified contract card")


async def rbc_future(client, pair, stamp):
    response = await client.get(RBC_PAGES[pair])
    response.raise_for_status()
    return Point("rbc:" + pair, stamp.isoformat(), futures_price(response.text, pair), "sampled")


async def telegram_snapshot(client):
    if not settings.TOKEN:
        raise ValueError("Missing existing service token")
    response = await client.get(settings.UPSTREAM + "/rates", headers={"X-Access-Token": settings.TOKEN},
                                timeout=httpx.Timeout(310, connect=8), follow_redirects=False)
    response.raise_for_status()
    return response.json()["data"]["telegram"]


def telegram_points(source, rates, stamp, kind):
    if source == "royal":
        return [Point("royal:USDT/RUB", stamp, number(rates["RUB/USDT"]["value"]), kind)]
    return [Point(side + ":" + pair, stamp, number(rates[pair.replace("/", "")][side]), kind)
            for pair in ("USD/RUB", "EUR/RUB") for side in ("buy", "sell")]


def channel_name(source):
    name = settings.CHANNELS[source].strip().rstrip("/").split("/")[-1].lstrip("@")
    if not re.fullmatch(r"[A-Za-z][A-Za-z_0-9]{3,31}", name):
        return None
    return name


def post_points(node, source, start, end):
    times = node.xpath(".//time/@datetime")
    if not times:
        return None, []
    dt = datetime.fromisoformat(times[0]).astimezone(settings.MSK)
    if not start <= dt.date() < end:
        return dt.date(), []
    text = " ".join(node.xpath('.//*[contains(concat(" ",normalize-space(@class)," ")," tgme_widget_message_text ")]//text()'))
    digits = r"([0-9]+(?:[.,][0-9]+)?)"
    if source == "royal":
        match = re.search(r"RUB\s*/\s*USDT\s*[-–—:]\s*" + digits, text, re.I)
        rows = {"RUB/USDT": {"value": match[1]}} if match else {}
    else:
        rows = {}
        for pair in ("USDRUB", "EURRUB"):
            match = re.search(pair + r"\s*:\s*" + digits + r"\s*/\s*" + digits, text, re.I)
            if match:
                rows[pair] = {"buy": match[1], "sell": match[2]}
    try:
        return dt.date(), telegram_points(source, rows, dt.isoformat(), "post")
    except KeyError:
        return dt.date(), []


async def public_archive(client, source, start, end, latest_id=None):
    name = channel_name(source)
    if not name:
        return
    before = None
    for _ in range(20):
        response = await client.get(f"https://t.me/s/{name}", params={"before": before} if before else {})
        response.raise_for_status()
        nodes = html.fromstring(response.text).xpath("//*[@data-post]")
        if not nodes:
            break
        found = []
        for node in reversed(nodes):
            day, rows = post_points(node, source, start, end)
            found.extend(rows)
            if day and day < start:
                yield found
                return
        yield found
        first = int(nodes[0].get("data-post").split("/")[-1])
        if first == before:
            return
        before = first
        await asyncio.sleep(.4)
    if before is not None:
        return
    if not latest_id:
        raise ValueError("Channel archive needs the latest Telegram message ID")

    async def widget(post_id):
        resp = await client.get(f"https://t.me/{name}/{post_id}", params={"embed": 1})
        resp.raise_for_status()
        nodes = html.fromstring(resp.text).xpath("//*[@data-post]")
        return post_points(nodes[0], source, start, end) if nodes else (None, [])

    for high in range(int(latest_id), max(0, int(latest_id) - 380), -3):
        batch = await asyncio.gather(*(widget(i) for i in range(high, max(0, high - 3), -1)))
        points = []
        for day, rows in batch:
            points.extend(rows)
            if day and day < start:
                yield points
                return
        yield points
        await asyncio.sleep(.45)
