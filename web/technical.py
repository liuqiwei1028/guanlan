"""Financial indicators calculated on completed or latest snapshot bars."""
from datetime import date
from statistics import fmean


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


def enrich(result, period):
    if period == "minute":
        return result
    data = result.get("bars", [])
    bars, info = compute(data,period)
    return {**result,"period":period,"bars":bars,"analysis":info,
            "week":compute(data,"week")[1] if period != "week" else info}
