"""Full trading sessions and price candles for the two overseas monitors."""
from datetime import datetime, timedelta, timezone
import json

import requests

import feeds
import technical

KST = timezone(timedelta(hours=9))
NAVER = "https://api.stock.naver.com/chart/domestic/index/KOSPI/"
SINA = "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20k=/GlobalFuturesService."
SYMBOLS = {"nq": "NQ=F", "kospi": "^KS11"}
SOURCE_ERRORS = (requests.RequestException, ValueError, KeyError, TypeError, IndexError, OverflowError)


def _get(url, referrer):
    response = requests.get(url, headers={"Referer": referrer, "User-Agent": "Mozilla/5.0"}, timeout=4)
    response.raise_for_status()
    return response.content


def _session(points, prev=None):
    # Keep both calendar dates of a cross-midnight session. A missing quote
    # stays missing and opens a visible gap in the line, never a flat trade.
    prices = {}
    for stamp, value in points:
        price = feeds._num(value)
        if price and price > 0:
            prices[stamp.replace(second=0, microsecond=0)] = price
    if not prices:
        raise ValueError("Missing intraday prices")
    start, end = min(prices), max(prices)
    if end - start > timedelta(hours=24):
        raise ValueError("Unexpected session length")
    bars = []
    while start <= end:
        bars.append(dict(time=start.strftime("%Y-%m-%d %H:%M"), close=prices.get(start)))
        start += timedelta(minutes=1)
    return dict(bars=bars, prev=feeds._num(prev), samples=len(prices))


def _daily(rows):
    bars = feeds._bars(rows, hands=False)
    if len(bars) < 2:
        raise ValueError("Missing daily prices")
    return dict(bars=bars)


def _sina(minute):
    method = "getGlobalFuturesMinLine" if minute else "getGlobalFuturesDailyKLine"
    raw = _get(SINA + method + "?symbol=NQ", "https://finance.sina.com.cn/")
    data = json.loads(raw.split(b"=(", 1)[1].rsplit(b");", 1)[0])
    if minute:
        ticks = data["minLine_1d"]
        # The first tick has a four-field session header, including previous close.
        points = ((datetime.fromisoformat(row[-1]), row[-5]) for row in ticks)
        result = _session(points, ticks[0][1])
    else:
        result = _daily([x["date"], x["open"], x["close"], x["high"], x["low"], None]
                        for x in data[-850:])
    return dict(result, source="新浪财经 · NQ")


def _naver(minute):
    today = datetime.now(KST).date()
    path = "minute" if minute else (
        f"day?startDateTime={today-timedelta(days=1000):%Y%m%d}&endDateTime={today:%Y%m%d}")
    data = json.loads(_get(NAVER + path, "https://finance.naver.com/"))
    if minute:
        last = max(x["localDateTime"][:8] for x in data)
        points = ((datetime.strptime(x["localDateTime"], "%Y%m%d%H%M%S").replace(tzinfo=KST).astimezone(feeds.CN),
                   x["currentPrice"]) for x in data if x["localDateTime"].startswith(last))
        result = _session(points)
    else:
        # Naver's domestic index history reports thousands of shares.
        result = _daily([datetime.strptime(x["localDate"], "%Y%m%d").date().isoformat(),
                         x["openPrice"], x["closePrice"], x["highPrice"], x["lowPrice"],
                         x["accumulatedTradingVolume"]*1000 if x.get("accumulatedTradingVolume") is not None else None]
                        for x in data)
    return dict(result, source="Naver 证券 · KOSPI")


def _yahoo(code, minute):
    symbol = SYMBOLS[code]
    # A midnight-to-midnight request would cut off part of the NQ night session.
    period = ("1m&range=5d" if code == "nq" else "1m&range=1d") if minute else "1d&range=2y"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={period}"
    data = json.loads(_get(url, "https://finance.yahoo.com/"))["chart"]["result"][0]
    meta, q = data["meta"], data["indicators"]["quote"][0]
    if meta["symbol"] != symbol:
        raise ValueError("Unexpected instrument")
    stamps = [datetime.fromtimestamp(ts, feeds.CN) for ts in data["timestamp"]]
    if minute:
        points = [(s, p) for s, p in zip(stamps, q["close"]) if p is not None and p > 0]
        if code == "nq":
            # Keep the latest session after the maintenance break. Restrict
            # the boundary to early morning in Beijing, allowing for US DST.
            for i in range(len(points)-1, 0, -1):
                stamp = points[i][0]
                if 6 <= stamp.hour <= 7 and stamp - points[i-1][0] >= timedelta(minutes=45):
                    points = points[i:]
                    break
        result = _session(points, meta.get("previousClose"))
    else:
        result = _daily([stamp.date().isoformat(), q["open"][i], q["close"][i], q["high"][i],
                         q["low"][i], q["volume"][i]] for i, stamp in enumerate(stamps))
    return dict(result, source="Yahoo Finance · " + symbol, fallback=True)


def _load(code, minute):
    try:
        return (_sina if code == "nq" else _naver)(minute)
    except SOURCE_ERRORS:
        return _yahoo(code, minute)


def _job(code, minute):
    return feeds._job(("world-history", code, minute), 45 if minute else 180, _load, code, minute)


def history(code, period="minute"):
    if code not in SYMBOLS or period not in ("minute", "day", "week"):
        raise ValueError("Unsupported market or period")
    minute = period == "minute"
    pending = _job(code, minute)
    daily = _job(code, False) if minute and code == "kospi" else None
    result = dict(pending.result(timeout=10), code=code, period=period)
    if not minute:
        bars = technical.aggregate(result["bars"], period)[-96:]
        for bar in bars:
            bar.pop("amount", None)
            if code == "nq" and not result.get("fallback"):
                bar.pop("volume", None)
        result["bars"] = bars
    elif daily is not None and not result["prev"]:
        # The price line remains usable if the previous close is unavailable.
        try:
            days = daily.result(timeout=1)["bars"]
            day = result["bars"][-1]["time"][:10]
            result["prev"] = next((x["close"] for x in reversed(days) if x["time"] < day), None)
        except (*SOURCE_ERRORS, OSError):
            pass
    return result
