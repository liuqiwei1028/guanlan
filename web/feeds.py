"""Read-only, public market feeds. Clock times use Asia/Shanghai except US stocks (New York).

Daily bars retain the exchange's session date. Date-only releases have
dateOnly=True and use 00:00:00 solely for sorting. A-share volume is in
shares, amount in CNY. A missing field stays None.
"""
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import csv
import html
import io
import json
import math
import re
from threading import Lock
from time import monotonic
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import requests

CN = timezone(timedelta(hours=8))
TIME = "%Y-%m-%d %H:%M:%S"
INDICES = ("sh000001", "sz399001", "sz399006", "sh000300", "sh000688", "sh000016", "sh000852")
GLOBAL = {"gold": ("GC=F", "COMEX 黄金"), "btc": ("BTC-USD", "比特币")}
EM_DATA = "https://datacenter-web.eastmoney.com/api/data/v1/get?"
EM_LINK = "https://data.eastmoney.com/cjsj/"
_pool = ThreadPoolExecutor(12, thread_name_prefix="feeds")
_lock = Lock()
_cache = {}


def _job(key, ttl, fn, *args):
    """Share a request across tabs and endpoints. Never cache an exception."""
    with _lock:
        now = monotonic()
        if key in _cache:
            expires, pending = _cache[key]
            if not pending.done() or (expires > now and pending.exception() is None):
                return pending
        if len(_cache) >= 96:
            for k, (_, future) in list(_cache.items()):
                if future.done():
                    del _cache[k]
                if len(_cache) < 80:
                    break
        current = _pool.submit(fn, *args)
        _cache[key] = (now + ttl, current)
        return current


def _collect(jobs, timeout=4.6):
    done, _ = wait(list(jobs.values()), timeout=timeout)
    results, errors = [], []
    for label, job in jobs.items():
        if job not in done:
            errors.append(f"{label} 连接超时")
        elif job.exception() or not job.result():
            errors.append(f"{label} 暂无可用数据")
        else:
            results.extend(job.result())
    return {"items": results, "errors": errors}


def _get(url, timeout=3.2):
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.content


def _json(url, timeout=3.2):
    return json.loads(_get(url, timeout))


def _num(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _bars(rows, hands=True):
    """K-line inputs use the order date, open, close, high, low, volume, amount."""
    result = {}
    for row in rows:
        key = row[0]
        o, c, h, l, v = map(_num, row[1:6])
        if None in (o, c, h, l) or min(o, c, h, l) <= 0:
            continue
        # The newest quote can arrive before the vendor's low/high roll up.
        result[key] = dict(time=key, open=o, high=max(o, h, c), low=min(o, l, c), close=c,
                           volume=round(v * 100) if hands and v is not None else v,
                           amount=_num(row[6]) if len(row) > 6 else None)
    if not result:
        raise ValueError("No valid prices")
    return [result[k] for k in sorted(result)]


def _spark(bars):
    n = min(76, len(bars))
    return [bars[round(i * (len(bars)-1) / max(1, n-1))]["close"] for i in range(n)]


def _quote(code, name, source, price, prev, stamp, op, high, low, amount, volume, bars):
    if not price or not prev:
        raise ValueError("Missing price or previous close")
    return dict(code=code, name=name, source=source, price=price, prev=prev, time=stamp,
                change=round(price-prev, 5), pct=round((price/prev-1)*100, 4),
                high=max(price, high) if high else None, low=min(price, low) if low else None,
                open=op, volume=volume, amount=amount, spark=_spark(bars))


def _cn_snapshot(code, qt, bars=()):
    stamp = datetime.strptime(qt[30], "%Y%m%d%H%M%S").strftime(TIME)
    return _quote(code, qt[1], "腾讯证券", _num(qt[3]), _num(qt[4]), stamp,
                  _num(qt[5]), _num(qt[33]), _num(qt[34]), _num(qt[35].split("/")[-1]),
                  round(float(qt[6])*100), bars if bars and stamp[:10] == bars[-1]["time"][:10] else [])


def _cn_batch():
    """Provide the index level even if a minute series is unavailable."""
    raw = _get("https://qt.gtimg.cn/q="+",".join(INDICES)).decode("gb18030", "replace")
    result = {}
    for code, fields in re.findall(r'v_([a-z]{2}\d{6})="([^"]+)"', raw):
        if code in INDICES:
            try:
                result[code] = _cn_snapshot(code, fields.split("~"))
            except (ValueError, IndexError, TypeError):
                continue
    return result


def _cn_minute(code):
    payload = _json("https://web.ifzq.gtimg.cn/appstock/app/minute/query?code="+code)
    data = payload["data"][code]
    qt, minute = data["qt"][code], data["data"]
    now = datetime.now(CN).strftime("%Y%m%d%H%M")
    def usable(session):
        return session and any("0930" <= line[:4] <= "1500" and session["date"]+line[:4] <= now
                               for line in session.get("data") or [])
    if not usable(minute):
        # A new pre-open quote can replace yesterday's intraday response.
        sessions = _json("https://web.ifzq.gtimg.cn/appstock/app/day/query?code="+code)["data"][code]["data"]
        minute = max((s for s in sessions if usable(s)), key=lambda s: s["date"])
    date = datetime.strptime(minute["date"], "%Y%m%d").date().isoformat()
    bars = []
    volume = amount = 0
    for item in minute["data"]:
        fields = item.split()
        hhmm = fields[0]
        if not ("0930" <= hhmm <= "1130" or "1300" <= hhmm <= "1500") or minute["date"]+hhmm > now:
            continue
        price, lots, total = map(_num, fields[1:4])
        if not price or price <= 0 or lots is None:
            continue
        # These are sampled prices with cumulative trades, not OHLC candles.
        current = round(lots * 100)
        bars.append(dict(time=f"{date} {hhmm[:2]}:{hhmm[2:]}", close=price, open=price,
                         low=price, high=price, volume=max(current-volume, 0),
                         amount=round(max(total-amount, 0), 2)
                         if total is not None and amount is not None else None))
        volume, amount = current, total
    if not bars:
        raise ValueError("Empty intraday session")
    quote = _cn_snapshot(code, qt, bars)
    if quote["time"][:10] != date and _num(minute.get("prec")):
        quote = _quote(code, qt[1], "腾讯证券", bars[-1]["close"], _num(minute["prec"]),
                       bars[-1]["time"]+":00", bars[0]["close"], max(b["close"] for b in bars),
                       min(b["close"] for b in bars), amount, volume, bars)
    return dict(name=qt[1], source="腾讯证券", bars=bars, sampled=True, quote=quote)


def _sina_day(code, name):
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={code}&scale=240&ma=no&datalen=640")
    rows = ([r[key] for key in ("day", "open", "close", "high", "low", "volume")]
            for r in _json(url))
    return dict(name=name, source="新浪财经 · 不复权", bars=_bars(rows, hands=False))


def _china(code, period):
    if not code.startswith("BK"):
        try:
            if period == "minute":
                return _cn_minute(code)
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,640,qfq"
            data = _json(url)["data"][code]
            name = data["qt"][code][1]
            adjusted = data.get("qfqday")
            if code.startswith("bj") and len(adjusted or data["day"]) <= 1:
                return _sina_day(code, name)
            return dict(name=name, bars=_bars(adjusted or data["day"]),
                        source="腾讯证券 · 前复权" if adjusted else "腾讯证券")
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
            if period == "day" and not code.startswith("bj"):
                return _sina_day(code, code)
    market = "90."+code if code.startswith("BK") else ("1." if code.startswith("sh") else "0.")+code[2:]
    base = "https://push2his.eastmoney.com/api/qt/stock/"
    if period == "day":
        url = (f"{base}kline/get?secid={market}&klt=101&fqt=1&lmt=640&end=20500101"
               "&fields1=f1,f2,f3,f4,f5&fields2=f51,f52,f53,f54,f55,f56,f57")
        key = "klines"
    else:
        url = (f"{base}trends2/get?secid={market}&ndays=1&iscr=0"
               "&fields1=f1,f2,f3,f4,f5,f6,f8,f9,f10,f11,f12,f13,f14,f17"
               "&fields2=f51,f52,f53,f54,f55,f56,f57,f58")
        key = "trends"
    data = _json(url)["data"]
    bars = _bars(line.split(",") for line in data[key])
    result = dict(name=data["name"], source="东方财富", bars=bars)
    if period == "minute":
        result["quote"] = _quote(code, data["name"], "东方财富", bars[-1]["close"],
                                 _num(data["preClose"]), bars[-1]["time"]+":00",
                                 bars[0]["open"], max(b["high"] for b in bars),
                                 min(b["low"] for b in bars), sum(b["amount"] for b in bars),
                                 sum(b["volume"] for b in bars), bars)
    return result


def _world(code, period):
    symbol, name = GLOBAL[code]
    query = "1d&range=5y" if period == "day" else "1m&range=1d"
    payload = _json(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={query}")
    data = payload["chart"]["result"][0]
    meta, q = data["meta"], data["indicators"]["quote"][0]
    times = data["timestamp"]
    # GC sessions open the evening before their nominal trading day. In UTC+8
    # this is already the trading date. BTC's daily candle starts at UTC 00:00.
    fmt = "%Y-%m-%d" if period == "day" else "%Y-%m-%d %H:%M"
    rows = [[datetime.fromtimestamp(ts, CN).strftime(fmt), q["open"][i], q["close"][i],
             q["high"][i], q["low"][i], q["volume"][i]] for i, ts in enumerate(times)]
    bars = _bars(rows, hands=False)
    source = "Yahoo Finance"
    result = dict(name=name, bars=bars, source=source)
    if period == "minute":
        prev = _num(meta.get("previousClose"))
        stamp = datetime.fromtimestamp(meta["regularMarketTime"], CN).strftime(TIME)
        result["quote"] = _quote(code, name, source, meta["regularMarketPrice"], prev,
                                 stamp, bars[0]["open"], meta["regularMarketDayHigh"],
                                 meta["regularMarketDayLow"], None, meta.get("regularMarketVolume"), bars)
    return result



US_CODE = re.compile(r"us\.[a-z]{1,6}(?:-[a-z])?")


def _us_session(code, name, source, bars, previous=None):
    # Use the most recent regular session, even on weekends and exchange holidays.
    date = bars[-1]["time"][:10]
    bars = [b for b in bars if b["time"].startswith(date)]
    last = bars[-1]
    quote = dict(code=code, name=name, time=last["time"]+":00", price=last["close"],
                 prev=previous, open=bars[0]["open"], high=max(b["high"] for b in bars),
                 low=min(b["low"] for b in bars), source=source)
    return dict(name=name, bars=bars, source=source, quote=quote)


def _us_yahoo(code, period):
    symbol = code[3:].upper()
    minute = period == "minute"
    query = "1m&range=1d&includePrePost=false" if minute else "1d&range=3y"
    payload = _json(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={query}", 3)
    data = payload["chart"]["result"][0]
    meta, q = data["meta"], data["indicators"]["quote"][0]
    if (meta["symbol"] != symbol or meta["currency"] != "USD"
            or meta["exchangeTimezoneName"] != "America/New_York"
            or meta["instrumentType"] not in ("EQUITY", "ETF")):
        raise ValueError("Not a US stock")
    name = (meta.get("shortName") or symbol)[:80]
    # Daily candles are stamped at market open. UTC dates match their NY session,
    # unlike the Shanghai date of a live afternoon update. Intraday data cover a
    # single NY session, so the provider's EST/EDT offset applies to every minute.
    tz = timezone(timedelta(seconds=meta["gmtoffset"])) if minute else timezone.utc
    rows = []
    for i, ts in enumerate(data["timestamp"]):
        when = datetime.fromtimestamp(ts, tz)
        if minute and not ("09:30" <= when.strftime("%H:%M") <= "16:00"):
            continue
        key = when.strftime("%Y-%m-%d %H:%M" if minute else "%Y-%m-%d")
        rows.append([key, q["open"][i], q["close"][i], q["high"][i], q["low"][i], q["volume"][i]])
    bars = _bars(rows, hands=False)
    source = "Yahoo Finance · 美股常规盘 · 美东时间 · 美元"
    if minute:
        return dict(_us_session(code, name, source, bars, _num(meta.get("previousClose"))),
                    utcOffset=meta["gmtoffset"])
    return dict(name=name, bars=bars, source=source)


def _us_backup(code, period):
    symbol = code[3:].upper().replace("-", ".")
    # Tencent quotes contain the exchange suffix needed by the daily history API.
    quote = []
    try:
        raw = _get("https://qt.gtimg.cn/q=us"+symbol, 2).decode("gb18030", "replace")
        parts = raw.split('"')[1].split("~")
        if (len(parts)>35 and parts[35]=="USD" and
                re.fullmatch(re.escape(symbol)+r"\.[A-Z]{1,4}", parts[2])):
            quote = parts
    except (requests.RequestException, IndexError):
        if period == "day":
            raise
    name = quote[1][:80] if quote else symbol
    if period == "day":
        key = "us"+quote[2]
        data = _json(f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param={key},day,,,640,qfq")["data"][key]
        field = "qfqday" if data.get("qfqday") else "day"
        bars = _bars((row[:6] for row in data[field]), hands=False)
        source = "腾讯证券 · 美东时间 · 美元"+(" · 前复权" if field=="qfqday" else "")
        return dict(name=name, bars=bars, source=source)
    url = ("https://stock.finance.sina.com.cn/usstock/api/jsonp.php/var_data=/"
           f"US_MinKService.getMinK?symbol={symbol}&type=1")
    raw = _get(url).decode("utf8")
    records = json.loads(raw.split("var_data=(",1)[1].rsplit(")",1)[0])
    rows = ([r["d"][:16], r["o"], r["c"], r["h"], r["l"], r["v"], r.get("a")]
            for r in records if "09:30" <= r["d"][11:16] <= "16:00")
    bars = _bars(rows, hands=False)
    # Never substitute an intraday close for the official previous close.
    prev = _num(quote[4]) if quote and quote[30][:10] == bars[-1]["time"][:10] else None
    source = "新浪财经 · 美股常规盘 · 美东时间 · 美元"+(" · 昨收来自腾讯" if prev else "")
    return _us_session(code, name, source, bars, prev)


def _us_stock(code, period):
    try:
        return _us_yahoo(code, period)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return _us_backup(code, period)


def _symbol(raw):
    code = str(raw).strip().lower()
    if code in GLOBAL or US_CODE.fullmatch(code):
        return code
    if re.fullmatch(r"bk[0-9]{4,5}", code):
        return code.upper()
    if re.fullmatch(r"[0-9]{6}", code):
        if code.startswith(("4", "8", "92")):
            return "bj"+code
        return ("sh" if code.startswith(("5", "6", "9")) else "sz")+code
    if re.fullmatch(r"(sh|sz|bj)[0-9]{6}", code):
        return code
    raise ValueError("Unknown symbol")


def _market_job(code, period):
    ttl = 15 if period == "minute" else 180
    if US_CODE.fullmatch(code):
        return _job((code, period), ttl, _us_stock, code, period)
    if code not in GLOBAL:
        now = datetime.now(CN)
        if now.weekday() > 4 or now.hour < 9 or now.hour > 16:
            # Keep completed sessions for ten minutes at most. Recheck from
            # 09:00 Shanghai time, including on the first weekday after a break.
            ttl = min(600, 3600 - now.minute * 60 - now.second)
    return _job((code, period), ttl,
                _world if code in GLOBAL else _china, code, period)


def history(code, period="day"):
    empty = dict(code=code, name=code, period=period, source="", bars=[])
    try:
        symbol = _symbol(code)
    except ValueError:
        return dict(empty, error="请检查股票、指数或板块代码")
    if period not in ("minute", "day"):
        return dict(empty, error="仅支持日线与分时")
    job = _market_job(symbol, period)
    if not wait([job], timeout=10 if US_CODE.fullmatch(symbol) else 4.8).done:
        return dict(empty, error="行情源连接超时，请稍后重试")
    if job.exception():
        return dict(empty, error="未取得行情，请检查代码或稍后重试")
    data = job.result()
    return dict(code=symbol, period=period, name=data["name"], source=data["source"],
                quote=data.get("quote"),
                sampled=data.get("sampled", False), bars=data["bars"], utcOffset=data.get("utcOffset"))


def quotes():
    backup = _job("cn_snapshot", 15, _cn_batch)
    jobs = {code: _market_job(code, "minute") for code in (*INDICES, *GLOBAL)}
    done, _ = wait(list(jobs.values()), timeout=4.8)
    snapshots = backup.result() if backup.done() and not backup.exception() else {}
    items, errors = [], []
    for code, job in jobs.items():
        if job in done and job.exception() is None:
            items.append(job.result()["quote"])
        elif code in snapshots:
            items.append(snapshots[code])
        else:
            errors.append(f"{code} 报价暂不可用")
    return {"items": items, "errors": errors}


def _clean(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()


def _item(key, title, summary, stamp, category, source, url, important=False, **extras):
    date_only = len(stamp) == 10
    if date_only:
        stamp += " 00:00:00"
    return dict(id=key, title=title, summary=summary, time=stamp, dateOnly=date_only,
                category=category, source=source, url=url, important=important, **extras)


_FOREIGN = re.compile(
    r"美[国股债元联]|纽约|华尔街|纳斯达克|纳指|道指|标普|特朗普|白宫|国会|加州|鲍曼|联邦政府|参议员|"
    r"欧[元盟洲佩]|英国|伦敦|法国|德国|意大利|米兰|加拿大|澳大利亚|澳洲|日本|东京|日经|韩国|"
    r"俄[乌罗]|乌克兰|伊朗|伊拉克|中东|沙特|以色列|阿联酋|叙利亚|印度|巴西|印尼|泰国|墨西哥|"
    r"阿根廷|尼泊尔|阿富汗|新加坡|越南|菲律宾|巴基斯坦|瑞士|波兰|西班牙|国际足联|"
    r"黄金|白银|比特币|以太坊|特斯拉|英伟达|谷歌|亚马逊|三星电子|[a-zA-Z]{5,}|OPEC|EIA|BTC|美油"
)
_DOMESTIC = re.compile(r"中国|我国|习近平|国务院|证监会|商务部|财政部|人民银行|央行今日|上交所|深交所|沪深|A股|人民币|港股|沪金|沪银|上期所|上海原油")
_MAJOR = re.compile(r"美联储.{0,10}(决议|加息|降息|纪要|声明)|央行.{0,10}(决议|加息|降息|降准)|非农|国务院|政治局|证监会|停火|熔断|紧急状态")


def _sina_news(focus=False, before=None):
    scope = "60&tag_id=9" if focus else "100"
    if before is not None:
        scope += "&type=1&id=" + str(int(before))
    data = _json("https://zhibo.sina.com.cn/api/zhibo/feed?zhibo_id=152&page=1&page_size="+scope,
                 **({"timeout": 12} if before else {}))
    rows = data["result"]["data"]["feed"]["list"]
    found = {}
    for row in rows:
        text = _clean(row.get("rich_text"))
        if not text or str(row.get("is_delete")) == "1":
            continue
        tags = {tag["name"] for tag in row.get("tag") or []}
        us_market = re.search(r'"market"\s*:\s*"us"', str(row.get("ext") or ""))
        foreign = "国际" in tags or ((us_market or _FOREIGN.search(text)) and not _DOMESTIC.search(text[:24]))
        category = "国际" if foreign else "国内"
        important = bool("焦点" in tags or str(row.get("is_focus")) == "1" or _MAJOR.search(text))
        match = re.match(r"【(.+?)】(.*)", text)
        if match:
            title = match[1].strip()
            summary = match[2].strip()
        else:
            first = re.split("(?<=[。？！])", text, maxsplit=1)[0]
            title = first if len(first) <= 58 else first[:57]+"…"
            summary = text[len(first):].strip() if title == first else text
        url = row.get("docurl") or ""
        if (not url.startswith("https://") or
                urlparse(url).hostname not in ("finance.sina.cn", "finance.sina.com.cn")):
            url = "https://finance.sina.com.cn/7x24/"
        key = "sina-"+str(row["id"])
        found[key] = _item(key, title, summary, row["create_time"], category,
                           "新浪财经", url, important)
    return sorted(found.values(), key=lambda x: x["time"], reverse=True)


def news():
    # Retain recent priority stories even when high-frequency releases swamp
    # the rolling window. Prefer the main stream if a release was amended.
    result = _collect({"新浪财经": _job("sina", 10, _sina_news),
                       "焦点回顾": _job("focus", 300, _sina_news, True)})
    unique = {item["id"]: item for item in reversed(result["items"])}
    result["items"] = sorted(unique.values(), key=lambda x: (x["time"], x["id"]), reverse=True)
    return result


def _policies():
    url = "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"
    items = []
    for p in _json(url)[:24]:
        title = _clean(p["TITLE"])
        link = p["URL"]
        if not link.startswith(("https://www.gov.cn/", "http://www.gov.cn/")):
            continue
        relevant = re.search("资本市场|证券|金融|经济|消费|科技|税|投资|产业|贸易|财政|货币|债|能源|地产|外资", title)
        items.append(_item("cn-"+link.split("/")[-1], title, _clean(p.get("SUB_TITLE")),
                           p["DOCRELPUBTIME"], "国内政策", "中国政府网", link, bool(relevant)))
    return items


def _fed():
    feed = ET.fromstring(_get("https://www.federalreserve.gov/feeds/press_monetary.xml"))
    items = []
    for item in feed.findall("./channel/item"):
        original = item.findtext("title").strip()
        link = item.findtext("link")
        stamp = parsedate_to_datetime(item.findtext("pubDate")).astimezone(CN)
        if "FOMC statement" in original:
            title = "美联储发布 FOMC 货币政策声明"
        elif "economic projections" in original:
            title = "美联储公布经济预测与利率点阵图"
        elif "Minutes of the Federal Open Market Committee" in original:
            title = "美联储公布 FOMC 会议纪要"
        elif "discount rate meetings" in original:
            title = "美联储公布贴现率会议纪要"
        else:
            title = original
        key = "fed-"+link.split("/")[-1]
        items.append(_item(key, title, original if title != original else "",
                           stamp.strftime(TIME), "美联储", "美联储", link, "FOMC" in title))
    return items


# Source indicator ID, localized label, source unit and the provider's detail page.
_US = {
    "EMG00002790": ("ISM 制造业 PMI", "", 0),
    "EMG00002791": ("ISM 服务业 PMI", "", 1),
    "EMG00152118": ("新增非农就业", "千人", 2),
    "EMG00000700": ("贸易差额", "百万美元", 3),
    "EMG00001039": ("失业率", "%", 4),
    "EMG00342249": ("未决房屋销售环比", "%", 5),
    "EMG00177897": ("PPI 环比", "%", 6),
    "EMG00177909": ("核心 PPI 环比", "%", 7),
    "EMG00177799": ("核心 PPI 同比", "%", 8),
    "EMG00003722": ("零售销售环比（剔除汽车）", "%", 9),
    "EMG00003721": ("零售销售环比", "%", 10),
    "EMG00000770": ("CPI 环比", "%", 11),
    "EMG00000733": ("CPI 同比", "%", 12),
    "EMG00000771": ("核心 CPI 环比", "%", 13),
    "EMG00000746": ("核心 CPI 同比", "%", 14),
    "EMG00003224": ("新屋开工年化", "千套", 15),
    "EMG00002846": ("密歇根大学消费者信心初值", "", 16),
    "EMG00003078": ("成屋销售", "万套", 17),
    "EMG00342254": ("耐用品订单环比", "%", 18),
    "EMG00002847": ("咨商会消费者信心指数", "", 20),
}


def _show(v, unit="%"):
    return f"{round(v, 3):g}{unit}" if v is not None else "暂无"


def _indicator(key, label, value, prev, unit, period, stamp, source, link, important=True):
    title = ("美国 " if label[0].isascii() else "美国")+f"{label}  {_show(value, unit)}"
    summary = f"{period} · 前值 {_show(prev, unit)}"
    if prev is not None:
        delta = round(value-prev, 3)
        suffix = " 个百分点" if unit == "%" else unit
        summary += (" · 与前值持平" if not delta
                    else f" · 较前值{'上升' if delta > 0 else '下降'} {_show(abs(delta), suffix)}")
    return _item("us-"+key+"-"+period, title, summary, stamp, "美国经济", source, link,
                 important, value=value, prev=prev, unit=unit, report=period)


def _us():
    url = (EM_DATA+"reportName=RPT_ECONOMICVALUE_USA&columns=ALL&pageNumber=1&pageSize=150"
           "&sortColumns=REPORT_DATE&sortTypes=-1")
    data = _json(url)["result"]["data"]
    today = datetime.now(CN).date().isoformat()
    # Scheduled releases have a timestamp but no value. Keep only the most
    # recent published observation for each indicator, including real zeros.
    current = {}
    for row in data:
        date = (row.get("PUBLISH_DATE") or "")[:10]
        if date and date <= today and _num(row["VALUE"]) is not None:
            current.setdefault(row["INDICATOR_ID"], row)
    items = []
    for key, (label, unit, page) in _US.items():
        if key not in current:
            continue
        r = current[key]
        items.append(_indicator(key, label, _num(r["VALUE"]), _num(r["PRE_VALUE"]), unit,
                                r["REPORT_DATE_CH"], r["PUBLISH_DATE"][:10], "东方财富",
                                EM_LINK+f"foreign_0_{page}.html", page in (0, 1, 2, 4, 10, 12, 14)))
    lower, upper = current.get("EMG00358536"), current.get("EMG00342250")
    if lower and upper and lower["PUBLISH_DATE"] == upper["PUBLISH_DATE"]:
        val, prev = _num(upper["VALUE"]), _num(upper["PRE_VALUE"])
        stamp = upper["PUBLISH_DATE"][:10]
        title = f"联邦基金利率目标区间  {_show(_num(lower['VALUE']))}–{_show(val)}"
        summary = f"前值 {_show(_num(lower['PRE_VALUE']))}–{_show(prev)}"
        if prev is not None:
            summary += " · 上限不变" if prev == val else f" · 上限变动 {(val-prev)*100:+g} 个基点"
        items.append(_item("fed-rate-"+stamp, title, summary, stamp, "美联储", "东方财富",
                           EM_LINK+"foreign_0_22.html", True, value=val, prev=prev, unit="%"))
    return items


_BEA = {
    "GDP": ("实际 GDP 环比折年率", "gdp/gross-domestic-product"),
    "PCE": ("PCE 物价指数同比", "personal-consumption-expenditures-price-index"),
    "corePCE": ("核心 PCE 物价指数同比", "personal-consumption-expenditures-price-index-excluding-food-and-energy"),
}


def _bea(key):
    title, path = _BEA[key]
    url = "https://www.bea.gov/data/"+path
    page = _get(url).decode("utf-8")
    rows = re.findall(r'<tr class="item-fact-row">(.*?)</tr>', page, re.S)
    date = re.search(r"Current release:\s*(\w+ [0-9]+, [0-9]{4})", _clean(page), re.I)[1]
    stamp = datetime.strptime(date, "%B %d, %Y").date().isoformat()
    data = [_clean(r).replace("−", "-").rsplit(" ", 1) for r in rows[:2]]
    period = data[0][0]
    if key == "GDP":
        match = re.match(r"Q([1-4]) (\d{4})", period)
        period = f"{match[2]} 年第 {match[1]} 季度"
    else:
        period = datetime.strptime(period, "%B %Y").strftime("%Y 年 %m 月")
    now, prev = (float(row[1].rstrip("%")) for row in data)
    return [_indicator(key, title, now, prev, "%", period, stamp, "美国经济分析局", url)]


_BANKS = {
    "CN": "中国 1 年期 LPR", "JP": "日本隔夜拆借目标利率", "KR": "韩国基准利率",
    "GB": "英国银行利率", "CA": "加拿大隔夜目标利率", "XM": "欧元区存款便利利率",
    "CH": "瑞士政策利率", "AU": "澳大利亚现金利率目标", "NZ": "新西兰官方现金利率",
    "IN": "印度回购利率", "BR": "巴西 SELIC 目标利率", "RU": "俄罗斯关键利率",
}


def _bis():
    """BIS observation days may differ from announcement dates."""
    url = ("https://stats.bis.org/api/v1/data/WS_CBPOL/D."+"+".join(_BANKS)
           +"?lastNObservations=90&format=csv")
    records = csv.DictReader(io.StringIO(_get(url).decode("utf-8-sig")))
    countries = {}
    for row in records:
        k, v = row["REF_AREA"], _num(row["OBS_VALUE"])
        if k in _BANKS and v is not None:
            countries.setdefault(k, []).append((row["TIME_PERIOD"], v))
    items = []
    for k, series in countries.items():
        series.sort()
        stamp, val = series[-1]
        title = f"{_BANKS[k]}  {_show(val)}"
        summary = f"截至 {stamp} 的利率观测值"
        prev = None
        for i in range(len(series)-2, -1, -1):
            if series[i][1] != val:
                prev = series[i][1]
                summary += f" · {series[i+1][0]} 自 {_show(prev)} 调整 {(val-prev)*100:+g} 个基点"
                break
        link = f"https://data.bis.org/topics/CBPOL/BIS,WS_CBPOL,1.0/D.{k}"
        items.append(_item("bis-"+k+"-"+stamp, title, summary, stamp, "全球央行",
                           "国际清算银行", link, prev is not None, value=val, prev=prev, unit="%"))
    return items


def _decisions():
    url = EM_DATA+"reportName=RPT_MAIN_COUNTRY_IR&columns=ALL&pageNumber=1&pageSize=100"
    records = _json(url)["result"]["data"]
    items = []
    today = datetime.now(CN).date()
    for row in records:
        stamp = (row.get("NOTICE_DATE") or "")[:10]
        # This table includes legacy policy instruments discontinued years ago.
        # US rates and dates are drawn from the separate FOMC release feeds.
        if not stamp or row.get("COUNTRY") == "美国":
            continue
        if not 0 <= (today-datetime.fromisoformat(stamp).date()).days <= 95:
            continue
        val, prev = _num(row["CURRENT_VALUE_MAX"]), _num(row["PRE_VALUE_MAX"])
        if val is None or prev is None:
            continue
        action = "维持" if prev == val else "上调" if val > prev else "下调"
        name = row["IR_NAME"]
        if not name.startswith((row["COUNTRY"], "澳洲")):
            name = row["COUNTRY"]+name
        title = f"{name} · {action}  {_show(val)}"
        summary = f"前次 {_show(prev)}"
        if val != prev:
            summary += f" · 变动 {(val-prev)*100:+g} 个基点"
        items.append(_item("rate-"+row["INDICATOR_IR"]+"-"+stamp, title, summary, stamp,
                           "全球央行", "东方财富", EM_LINK+"globalRate.html", val != prev,
                           value=val, prev=prev, unit="%"))
    return items


def macro():
    jobs = {
        "美联储": _job("fed", 300, _fed),
        "美国经济": _job("us", 300, _us),
        "中国政府网": _job("policies", 300, _policies),
        "国际清算银行": _job("bis", 1800, _bis),
        "央行利率决议": _job("decisions", 600, _decisions),
        **{title: _job(key, 1800, _bea, key) for key, (title, _) in _BEA.items()},
    }
    result = _collect(jobs)
    result["items"].sort(key=lambda x: (x["time"], x["important"]), reverse=True)
    return result
