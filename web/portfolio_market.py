"""Public, unadjusted prices. Only symbols (never accounts or trades) go upstream."""
import logging
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import requests

CN = timezone(timedelta(hours=8))
INDEX = "sh000300"
START = "2023-08-28"
SCHEMA = """
CREATE TABLE IF NOT EXISTS pf_marks(
 symbol TEXT, day TEXT, minute TEXT, price INTEGER NOT NULL,
 PRIMARY KEY(symbol,day,minute)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS pf_names(symbol TEXT PRIMARY KEY, name TEXT NOT NULL);
"""
wake = threading.Event()
refresh_history = threading.Event()


def now():
    return datetime.now(CN)


def quotes(symbols):
    response = requests.get("https://qt.gtimg.cn/q=" + ",".join(symbols), timeout=5)
    response.raise_for_status()
    rows = []
    for line in response.content.decode("gb18030", "replace").splitlines():
        code, _, raw = line.partition('="')
        code = code.removeprefix("v_")
        parts = raw.split("~")
        if code not in symbols or len(parts) < 31 or parts[2] != code[2:]:
            continue
        try:
            dt = datetime.strptime(parts[30], "%Y%m%d%H%M%S")
            price = round(float(parts[3]) * 100)
        except (ValueError, OverflowError):
            continue
        if price > 0 and dt.date() <= now().date():
            rows.append((code, parts[1][:24], str(dt.date()), dt.strftime("%H:%M"), price))
    return rows


def daily(symbol, start, end):
    params = {"param": f"{symbol},day,{start},{end},640,"}
    r = requests.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get", params=params, timeout=6)
    r.raise_for_status()
    data = r.json()["data"][symbol]
    return [(symbol, row[0], "15:00", round(float(row[2])*100)) for row in data["day"]
            if start <= row[0] <= end and float(row[2]) > 0]


def sample(db, symbols):
    for i in range(0, len(symbols), 50):
        rows = quotes(symbols[i:i+50])
        marks = []
        for code, name, day, minute, price in rows:
            if "09:30" <= minute <= "11:30" or "13:00" <= minute <= "15:00":
                marks.append((code, day, minute, price))
            elif minute > "15:00":
                marks.append((code, day, "15:00", price))
        with db:
            db.executemany("INSERT OR REPLACE INTO pf_names VALUES(?,?)", [r[:2] for r in rows])
            db.executemany("INSERT OR REPLACE INTO pf_marks VALUES(?,?,?,?)", marks)


def backfill(db, symbol, start, through=None):
    # Never save an unfinished daily bar as a closing quote.
    clock = now()
    end = str(clock.date() - timedelta(days=int(clock.strftime("%H:%M") < "15:05")))
    end = min(through or end, end)
    while start <= end:
        stop = min(end, str(int(start[:4])+1)+"-12-31")
        rows = daily(symbol, start, stop)
        if rows:
            with db:
                db.executemany("INSERT OR REPLACE INTO pf_marks VALUES(?,?,?,?)", rows)
        start = str(int(start[:4])+2)+"-01-01"


def known_day(db, day):
    return db.execute("SELECT 1 FROM pf_marks WHERE symbol=? AND day=? LIMIT 1", (INDEX, day)).fetchone()


def validate(db, day, code=None):
    """Called outside write transactions. Validate backdated entries against actual sessions."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(day)) or not START <= str(day) <= str(now().date()):
        raise ValueError("请选择 2023-08-28 起至今天的交易日")
    if datetime.strptime(day, "%Y-%m-%d").weekday() >= 5:
        raise ValueError("请选择沪深交易日")
    if not known_day(db, day):
        if day == str(now().date()):
            sample(db, [INDEX])
        else:
            backfill(db, INDEX, day, day)
        if not known_day(db, day):
            raise ValueError("未查到当日交易行情，请确认交易日或开盘后重试")
    if code and not db.execute("SELECT 1 FROM pf_names WHERE symbol=?", (code,)).fetchone():
        sample(db, [code])
        if not db.execute("SELECT 1 FROM pf_names WHERE symbol=?", (code,)).fetchone():
            raise ValueError("未找到该股票，请检查代码或稍后重试")


def fill_history(database, load_symbols):
    """Reconcile missed closes on restart, backdating, and after the close."""
    filled = {}
    with closing(sqlite3.connect(database, timeout=10)) as db:
        while True:
            refresh_history.clear()
            try:
                clock = now()
                cutoff = str(clock.date() - timedelta(days=int(clock.strftime("%H:%M") < "15:05")))
                periods = load_symbols(db)
                if periods:
                    periods = {INDEX: (min(a for a, _ in periods.values()), None), **periods}
                for symbol, (start, end) in periods.items():
                    if symbol != INDEX:
                        start = str(datetime.fromisoformat(start).date() - timedelta(days=45))
                    stop = min(end or cutoff, cutoff)
                    first, last = filled.get(symbol, (None, None))
                    if first and first <= start and last >= stop:
                        continue
                    since = last if first and first <= start else start
                    try:
                        backfill(db, symbol, max(start, since), stop)
                        filled[symbol] = (start, stop)
                    except (requests.RequestException, KeyError, TypeError, ValueError, IndexError):
                        logging.warning("Portfolio daily data unavailable")
                    time.sleep(.15)
            except Exception:
                logging.exception("Portfolio close reconciliation failed")
            refresh_history.wait(300)


# Keep both endpoints of each session. The lunch break has no valuation points.
MINUTES = tuple(f"{m//60:02d}:{m%60:02d}" for m in (*range(570, 691), *range(780, 901)))
refresh_minutes = threading.Event()


def minute_rows(symbol, start, end, recent=True):
    endpoint = "day" if recent else "minute"
    url = f"https://web.ifzq.gtimg.cn/appstock/app/{endpoint}/query"
    r = requests.get(url, params={"code": symbol}, timeout=6)
    r.raise_for_status()
    data = r.json()["data"][symbol]["data"]
    cutoff = now().strftime("%Y-%m-%d %H:%M")
    rows = []
    for session in (data if recent else [data]):
        day = datetime.strptime(session["date"], "%Y%m%d").date().isoformat()
        if day < start or end and day > end:
            continue
        for item in session.get("data") or []:
            parts = item.split()
            if len(parts) < 2 or len(parts[0]) != 4:
                continue
            minute = parts[0][:2]+":"+parts[0][2:]
            if minute not in MINUTES or day+" "+minute > cutoff:
                continue
            try:
                price = round(float(parts[1])*100)
            except (ValueError, OverflowError):
                continue
            if 0 < price < 100000000:
                rows.append((symbol, day, minute, price))
    return rows


def sync_minutes(db, symbol, start, end, recent):
    try:
        rows = minute_rows(symbol, start, end, recent)
    except (requests.RequestException, LookupError, TypeError, ValueError):
        if not recent:
            raise
        rows = []
    if not rows and recent and (not end or end == str(now().date())):
        rows = minute_rows(symbol, start, end, False)
    # Preserve recorded quotes and official closes. Never persist estimated values.
    with db:
        db.executemany("INSERT OR IGNORE INTO pf_marks VALUES(?,?,?,?)", rows)


def fill_minutes(database, load_symbols):
    """Repair recent sessions at startup, after edits and at the close. Independent of live sampling."""
    with closing(sqlite3.connect(database, timeout=10)) as db:
        next_full = 0
        while True:
            edited = refresh_minutes.is_set()
            refresh_minutes.clear()
            clock = now()
            today, hm = str(clock.date()), clock.strftime("%H:%M")
            session = clock.weekday() < 5 and ("09:30" <= hm <= "11:33" or "13:00" <= hm <= "15:10")
            recent = edited or time.monotonic() >= next_full
            if recent:
                next_full = time.monotonic()+1800
            try:
                if session or recent:
                    for symbol, (start, end) in load_symbols(db).items():
                        if end and (not recent and end < today or end < str(clock.date()-timedelta(days=21))):
                            continue
                        try:
                            sync_minutes(db, symbol, start, end, recent)
                        except (requests.RequestException, LookupError, TypeError, ValueError):
                            logging.warning("Portfolio minute data unavailable")
                        time.sleep(.15)
            except Exception:
                logging.exception("Portfolio minute reconciliation failed")
            refresh_minutes.wait(max(5, 60 - time.time() % 60 + 12))


def collect(database, load_symbols):
    # Continue recording on the account server even when both clients are closed.
    threading.Thread(target=fill_minutes, args=(database, load_symbols), daemon=True).start()
    threading.Thread(target=fill_history, args=(database, load_symbols), daemon=True).start()
    with closing(sqlite3.connect(database, timeout=10)) as db:
        previous = set()
        while True:
            wake.clear()
            try:
                clock = now()
                hm = clock.strftime("%H:%M")
                today = str(clock.date())
                session = clock.weekday() < 5 and ("09:30" <= hm <= "11:31" or "13:00" <= hm <= "15:05")
                periods = load_symbols(db)
                active = {s for s, (_, end) in periods.items() if not end or end == today}
                if active and (session or active - previous):
                    sample(db, [INDEX, *sorted(active)])
                previous = active
            except Exception:
                logging.exception("Portfolio market sampling failed")
            wake.wait(max(5, 60 - time.time() % 60 + 2))
