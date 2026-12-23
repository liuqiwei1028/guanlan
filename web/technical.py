"""Financial indicators calculated on completed or latest snapshot bars."""
import re
from datetime import date, datetime, timedelta, timezone
from math import log1p
from statistics import fmean, median


def aggregate(daily, period):
    if period in ("day", "minute"):
        return [dict(p) for p in daily]
    bars = []
    prev = None
    for b in daily:
        d = date.fromisoformat(b["time"][:10])
        key = d.isocalendar()[:2] if period == "week" else (d.year, d.month)
        if key != prev:
            bars.append(dict(b))
            prev = key
        else:
            r = bars[-1]
            r.update(high=max(r["high"], b["high"]), low=min(r["low"], b["low"]),
                     close=b["close"], time=b["time"])
            for col in ("volume","amount"):
                r[col] = (r.get(col) or 0)+(b.get(col) or 0)
    return bars


def ema(last, x, n):
    return last+(x-last)*2/(n+1)


def compute(daily, period="day"):
    bars = aggregate(daily, period)
    if not bars:
        return [], {}
    prices = [p["close"] for p in bars]
    fast = slow = prices[0]
    k = d = 50
    dea = gain = loss = 0
    for i,b in enumerate(bars):
        for n in (5,10,20,60):
            b["ma"+str(n)] = round(fmean(prices[i+1-n:i+1]), 4) if i+1 >= n else None
        price = prices[i]
        fast, slow = ema(fast, price, 12), ema(slow, price, 26)
        dif = fast-slow
        dea = ema(dea, dif, 9)
        nine = bars[max(0,i-8):i+1]
        low = min(x["low"] for x in nine)
        high = max(x["high"] for x in nine)
        rsv = 100*(price-low)/(high-low) if high > low else 50
        k = (2*k+rsv)/3
        d = (2*d+k)/3
        delta = price-prices[max(i-1,0)]
        if i <= 14:
            gain += max(delta,0)/14
            loss += max(-delta,0)/14
        else:
            gain = (13*gain+max(delta,0))/14
            loss = (13*loss+max(-delta,0))/14
        rsi = 100*gain/(gain+loss) if gain+loss else 50
        b.update(k=round(k,2), d=round(d,2), j=round(3*k-2*d,2), rsi=round(rsi,2) if i>=14 else None,
                 dif=round(dif,5), dea=round(dea,5), macd=round(2*(dif-dea),5))
    latest = bars[-1]
    info = {**latest, "pct": 100*(prices[-1]/prices[-2]-1) if len(bars)>1 and prices[-2] else None,
            "trend": "样本不足", "momentum": "样本不足", "kdj": "样本不足"}
    if len(bars) >= 9:
        info["kdj"] = "超卖区" if max(k,d)<20 else "超买区" if min(k,d)>80 else "中性区间"
    if len(bars) >= 21:
        ma = latest["ma20"]
        info["trend"] = ("上升" if price > ma > bars[-2]["ma20"] else
                         "下跌" if price < ma < bars[-2]["ma20"] else "震荡")
        bounds = [x for x in (latest["ma5"],latest["ma10"],ma,latest["ma60"],
                              min(p["low"] for p in bars[-21:-1]),
                              max(p["high"] for p in bars[-21:-1])) if x is not None]
        info["support"] = max((v for v in bounds if v < price),default=None)
        info["resistance"] = min((v for v in bounds if v > price),default=None)
    if len(bars) >= 35 and price:
        recent = max(abs(x["macd"]) for x in bars[-3:])
        info["momentum"] = ("趋于平稳" if recent / price < 0.002 else
                            "动能收敛" if abs(latest["macd"]) < abs(bars[-2]["macd"]) else "动能扩张")
    return bars, info


def minute_flow(bars, is_us=False, now=None):
    """Rank unusual minute volume and directional moves using prior bars only."""
    volumes, changes, hits = [], [], []
    previous = None
    for i, bar in enumerate(bars):
        stamp = bar["time"][:16]
        clock = stamp[11:]
        if now and stamp >= now and clock not in (("16:00",) if is_us else ("11:30", "15:00")):
            continue
        price, volume = bar.get("close"), bar.get("volume")
        if not price or price <= 0 or not volume or volume <= 0:
            previous = None
            continue
        minute = int(clock[:2])*60 + int(clock[3:])
        if previous and minute == previous[0]+1:
            move = (price / previous[1] - 1) * 100
            if len(changes) >= 5:
                ratio = volume / median(volumes[-20:])
                volatility = max(.05, median(changes[-20:]))
                strength = abs(move) / volatility
                if ratio >= 1.8 and strength >= 1.6:
                    # Cap outliers so one extreme factor cannot dominate both.
                    score = log1p(min(20, ratio)) * log1p(min(12, strength))
                    hits.append((score, dict(index=i, time=stamp, price=price, volume=volume,
                                             move=round(move, 4), multiple=round(ratio, 2),
                                             side="in" if move > 0 else "out")))
            volumes.append(volume)
            changes.append(abs(move))
        previous = minute, price
    strongest = sorted(hits, key=lambda pair: (pair[0], pair[1]["time"]), reverse=True)[:5]
    return [hit for _, hit in sorted(strongest, key=lambda pair: pair[1]["time"], reverse=True)]


def intraday(result):
    code = result.get("code", "")
    us = code.startswith("us.")
    if not us and not re.fullmatch(r"sh(?:60|68)\d{4}|sz(?:00|30)\d{4}|bj\d{6}", code):
        return result
    # Keep indices, funds, and sector series out of the stock signal feed.
    offset = result.get("utcOffset")
    zone = timezone(timedelta(seconds=offset)) if us and offset is not None else timezone(timedelta(hours=8))
    now = datetime.now(zone).strftime("%Y-%m-%d %H:%M") if not us or offset is not None else None
    samples = {}
    for bar in result.get("bars", []):
        stamp = bar["time"][:16]
        clock = stamp[11:]
        regular = ("09:30" <= clock <= "16:00") if us else (
            "09:30" <= clock <= "11:30" or "13:00" <= clock <= "15:00")
        if regular and (not now or stamp <= now):
            samples[stamp] = bar
    day = max(samples, default="")[:10]
    bars = [samples[k] for k in sorted(samples) if k.startswith(day)]
    return dict(result, bars=bars, minuteFlow=minute_flow(bars, us, now))


def enrich(result, period):
    if period == "minute":
        return intraday(result)
    data = result.get("bars", [])
    bars, info = compute(data,period)
    return {**result,"period":period,"bars":bars,"analysis":info,
            "week":compute(data,"week")[1] if period != "week" else info}
