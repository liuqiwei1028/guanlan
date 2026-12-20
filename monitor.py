"""Quote-time windows. Repeated snapshots never count as new trades."""
import math
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

import requests

CN = timezone(timedelta(hours=8))
pool = ThreadPoolExecutor(6, thread_name_prefix="watch")
lock = threading.RLock()
streams = {}
headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}


def now():
    return datetime.now(CN)


def search(query):
    query = query.lower().removeprefix("us.").removesuffix(".us").replace("-", ".")
    r = requests.get("https://smartbox.gtimg.cn/s3/", params={"q": query, "t": "all"},
                     headers=headers, timeout=3)
    result = []
    for record in r.content.decode("gbk", "ignore").split('"')[1].split("^"):
        values = record.split("~")
        if len(values) < 4:
            continue
        code = values[0]+values[1]
        if values[0] == "us":
            ticker, _, market = values[1].lower().rpartition(".")
            if not re.fullmatch(r"[a-z]{1,6}(?:\.[a-z])?", ticker) or not market:
                continue
            code = "us."+ticker.replace(".", "-")
        elif not re.fullmatch(r"(sh|sz|bj)\d{6}", code):
            continue
        name = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), values[2])
        result.append({"code": code, "name": name[:80]})
    return result


def fetch(code, row=None):
    if code == "kospi":
        resp = requests.get("https://polling.finance.naver.com/api/realtime/domestic/index/KOSPI",
                            headers=headers, timeout=3).json()
        item = resp["datas"][0]
        price = float(item["closePriceRaw"])
        prev = price - float(item["compareToPreviousClosePriceRaw"])
        dt = datetime.fromisoformat(item["localTradedAt"]).astimezone(CN)
        name, source = "韩国 KOSPI", "Naver 证券"
        closed = item["marketStatus"] != "OPEN"
        interval = max(1, float(resp.get("pollingInterval", 1000))/1000)
        vol = float(item["accumulatedTradingVolumeRaw"])
    elif code == "nq":
        data = requests.get("https://hq.sinajs.cn/list=hf_NQ", headers=headers,
                            timeout=3).content.decode("gbk", "ignore").split('"')[1].split(",")
        dt = datetime.fromisoformat(data[12]+"T"+data[6]).replace(tzinfo=CN)
        price, prev = float(data[0]), float(data[7])
        vol, name, source = None, "纳指期货 CFD", "新浪财经 · NQ"
        closed, interval = False, 1
    else:
        if row is None:
            row = requests.get("https://qt.gtimg.cn/q="+code, headers=headers,
                               timeout=3).content.decode("gbk", "ignore").split('"')[1]
        data = row.split("~")
        if len(data) < 31 or data[2] != code[2:]:
            raise ValueError("missing snapshot")
        dt = datetime.strptime(data[30], "%Y%m%d%H%M%S").replace(tzinfo=CN)
        price, prev, vol = float(data[3]), float(data[4]), float(data[6])
        name, source = data[1], "腾讯证券"
        hhmm = now().strftime("%H%M")
        closed = now().weekday() > 4 or not ("0925" <= hhmm <= "1130" or "1300" <= hhmm <= "1500")
        interval = 60 if closed else 1
    if price <= 0 or prev <= 0 or not math.isfinite(price+prev):
        raise ValueError("invalid quote")
    return {"code": code, "name": name, "source": source, "price": price,
            "pct": (price/prev-1)*100, "time": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "ts": int(dt.timestamp()), "vol": vol, "closed": closed, "interval": interval}


def record(state, data):
    points = state["points"]
    tick = (data["ts"], data["price"], data["vol"])
    if points and tick[0] < points[-1][0]:
        return
    if points and tick[0] == points[-1][0]:
        points.pop()
    points.append(tick)
    while points and tick[0]-points[0][0] > 600:
        points.popleft()
    state.update(data=data, error=None)


def analyze(points, seconds):
    """Use only contiguous observations, and measure signed volume by tick rule."""
    if len(points) < 2:
        return {}
    cutoff = points[-1][0]-seconds
    window = [p for p in points if p[0] >= cutoff-5]
    while len(window) > 1 and window[1][0] <= cutoff:
        window.pop(0)
    if window[0][0] > cutoff or any(b[0]-a[0] > 10 for a, b in zip(window, window[1:])):
        return {}
    move = (window[-1][1]/window[0][1]-1)*100
    result = {"move": move, "elapsed": window[-1][0]-window[0][0]}
    if any(p[2] is None for p in window):
        return result
    buy = sell = total = 0
    for a,b in zip(window, window[1:]):
        amount = b[2]-a[2]
        if amount < 0:
            return result
        total += amount
        if b[1] > a[1]:
            buy += amount
        elif b[1] < a[1]:
            sell += amount
    if total:
        bias = (buy-sell)/total
        result.update(volume=total, bias=bias, signal="疑似吸筹" if bias > 0.25 and move >= 0
                      else "疑似出货" if bias < -0.25 and move <= 0 else "方向不明")
    return result


def _update(code, state, row=None):
    try:
        data = fetch(code) if row is None else fetch(code,row)
        with lock:
            record(state, data)
            state["next"] = max(state["next"], state["start"]+data["interval"])
    except Exception:
        with lock:
            state.update(error="暂未获取新报价", next=time.monotonic()+4)
    finally:
        with lock:
            state["pending"] = False


def _update_quotes(pending):
    rows = {}
    try:
        response = requests.get("https://qt.gtimg.cn/q="+",".join(pending), headers=headers, timeout=3)
        rows = dict(re.findall(r'v_((?:sh|sz|bj)\d{6})="([^"]+)"', response.content.decode("gbk","ignore")))
    finally:
        # One invalid or halted security must not interrupt the other panes.
        for code,state in pending.items():
            _update(code, state, rows.get(code,""))


def watch_many(codes, seconds):
    pending, results = {}, []
    with lock:
        for code in codes:
            if code in ("nq", "kospi"):
                results.append(watch(code, seconds))
            elif re.fullmatch(r"(?:sh|sz|bj)\d{6}", code):
                results.append(watch(code, seconds, pending))
        if pending:
            pool.submit(_update_quotes, pending)
    return results


def watch(code, seconds, pending=None):
    with lock:
        t = time.monotonic()
        if len(streams) >= 32 and code not in streams:
            streams.pop(min(streams, key=lambda k: streams[k]['seen']))
        state = streams.setdefault(code, {"points": deque(maxlen=601), "next": 0})
        state["seen"] = t
        if not state.get("pending") and t >= state["next"]:
            state.update(start=t, next=t+0.94, pending=True)
            if pending is None:
                pool.submit(_update, code, state)
            else:
                pending[code] = state
        data = state.get("data", {})
        pts = list(state["points"])
        fresh = not data.get("closed") and -3 <= now().timestamp()-data.get("ts", 0) < 12
        return {**data, "code": code, "error": state.get("error"), "fresh": fresh,
                "points": pts[-180:] if pending is None else [], **(analyze(pts, seconds) if fresh else {})}
