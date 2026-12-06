import os
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
LEGACY = Path(os.getenv("LEGACY_ENV_FILE", ROOT.parent / "finance_daily_bot" / ".env"))
SHARED = dotenv_values(LEGACY) if LEGACY.is_file() else {}
MSK = ZoneInfo("Europe/Moscow")
DB = Path(os.getenv("RATES_DB", ROOT / "data" / "kursometr.sqlite3"))
MORNING = time.fromisoformat(os.getenv("COLLECT_AT", "09:00"))
UPSTREAM = os.getenv("RATES_API_URL", "http://127.0.0.1:1212").rstrip("/")
TOKEN = os.getenv("ACCESS_TOKEN") or SHARED.get("ACCESS_TOKEN")
CBR = os.getenv("CBR_XML_URL") or SHARED.get("CBR_XML_URL") or "https://www.cbr.ru/scripts/XML_daily.asp"
YAHOO = os.getenv("YAHOO_CHART_BASE", "https://query1.finance.yahoo.com/v8/finance/chart")
AGENT = "Mozilla/5.0 (compatible; Kursometr/1.0)"
CHANNELS = {key: str(os.getenv(key.upper() + "_CHAT") or SHARED.get(key.upper() + "_CHAT") or default)
            for key, default in (("profx", "https://t.me/ProFX_live"), ("royal", "https://t.me/royalcommunitykg"))}
YAHOO_SYMBOLS = {pair: os.getenv("YAHOO_" + pair.replace("/", "") + "_SYMBOL", pair.replace("/", "") + "=X")
                 for pair in ("USD/RUB", "EUR/RUB", "EUR/USD")}


def now():
    return datetime.now(MSK)
