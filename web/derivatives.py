"""End-of-day CFFEX equity index futures and options. Run only in the snapshot worker."""
from collections import defaultdict
from datetime import date, datetime, timedelta
import math
import re
import time
import xml.etree.ElementTree as ET

import requests

import feeds
import vip_tracking as cache

# No bond futures, ETF options or synthetic IC option.
INDICES = {
    "IF": ("沪深300", "sh000300", "IO"),
    "IH": ("上证50", "sh000016", "HO"),
    "IC": ("中证500", "sh000905", None),
    "IM": ("中证1000", "sh000852", "MO"),
}
FUTURE = re.compile(r"(?:IF|IH|IC|IM)\d{4}")
OPTION = re.compile(r"(IO|HO|MO)(\d{4})-([CP])-(\d+(?:\.\d+)?)")


def xml(path, root):
    # The exchange publishes these files over HTTP. Never process arbitrary XML
    # declarations or follow external redirects and validate symbols/dates below.
    url = "http://www.cffex.com.cn/sj/" + path
    with requests.get(url, timeout=(4, 10), allow_redirects=False, stream=True) as response:
        response.raise_for_status()
        raw = bytearray()
        for block in response.iter_content(65536):
            raw.extend(block)
            if len(raw) > 5_000_000:
                raise ValueError("oversized CFFEX file")
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw or b"\0" in raw:
        raise ValueError("unsupported CFFEX document")
    node = ET.fromstring(raw)
    if node.tag != root:
        raise ValueError("not CFFEX data")
    return node


def calendar(month):
    """Use exchange last-trading-day announcements, including holiday adjustments."""
    records = xml(f"jyrl/20{month}/index_6782.xml", "docs")
    days = {}
    for node in records.findall("doc"):
        m = re.search(r"((?:IF|IH|IC|IM|IO|HO|MO)(\d{4}))(?:月份合约)?最后交易日", node.findtext("title") or "")
        if m:
            d = date.fromisoformat(node.findtext("pubdate"))
            if d.strftime("%y%m") == m[2]:
                days[m[1]] = d.isoformat()
    return days


def num(node, key):
    value = feeds._num(node.findtext(key))
    return value if value is not None and value > 0 else None


def count(node, key):
    value = int(node.findtext(key))
    if value < 0:
        raise ValueError("negative volume")
    return value


def daily(day):
    stamp = day.replace("-", "")
    root = xml(f"hqsj/rtj/{stamp[:6]}/{stamp[6:]}/index.xml", "dailydatas")
    rows = {}
    for node in root.findall("dailydata"):
        code = (node.findtext("instrumentid") or "").strip()
        if not (FUTURE.fullmatch(code) or OPTION.fullmatch(code)):
            continue
        if node.findtext("tradingday") != stamp or code in rows or node.findtext("productid") != code[:2]:
            raise ValueError("inconsistent CFFEX contract data")
        oi = count(node, "openinterest")
        rows[code] = dict(oi=oi, oiChange=oi-count(node, "preopeninterest"),
                          volume=count(node, "volume"), close=num(node, "closeprice"),
                          price=num(node, "settlementprice"))
    if {c[:2] for c in rows} != set(INDICES) | {"IO", "HO", "MO"}:
        raise ValueError("incomplete CFFEX daily data")
    return rows


def positions(day, family):
    stamp = day.replace("-", "")
    root = xml(f"ccpm/{stamp[:6]}/{stamp[6:]}/{family}.xml", "positionRank")
    by_contract = defaultdict(dict)
    for node in root.findall("data"):
        code = node.findtext("instrumentid") or ""
        if not FUTURE.fullmatch(code) or not code.startswith(family) or node.findtext("tradingday") != stamp:
            raise ValueError("wrong CFFEX rank or trading day")
        # CFFEX ccpm.js: 0 = turnover, 1 = buy position, 2 = sell position.
        side = node.findtext("datatypeid")
        rank = int(node.findtext("rank"))
        if side in ("1", "2") and 1 <= rank <= 20:
            key = (side, rank)
            if key in by_contract[code]:
                raise ValueError("duplicate CFFEX rank")
            by_contract[code][key] = count(node, "volume")
    result = {}
    for code, values in by_contract.items():
        if len(values) == 40:
            long, short = [sum(n for (s, _), n in values.items() if s == side) for side in ("1", "2")]
            result[code] = dict(long=long, short=short, net=short-long)
    return result


def implied_vol(strike, call, put, days):
    """Annualized ATM proxy in percent. Zero discount factor rate, ACT/365."""
    if not call or not put or min(call, put, strike, days) <= 0:
        return None
    forward = strike + call - put
    if forward <= call or strike <= put:
        return None
    # Black-76. Parity ensures that the put gives the same volatility.
    def price(vol):
        v = vol * math.sqrt(days/365)
        d1 = math.log(forward/strike)/v + v/2
        return (forward * math.erfc(-d1/math.sqrt(2)) - strike * math.erfc((v-d1)/math.sqrt(2)))/2
    lo, hi = 0., 5.
    if price(hi) < call:
        return None
    for _ in range(48):
        mid = (lo+hi)/2
        if price(mid) < call:
            lo = mid
        else:
            hi = mid
    return (lo+hi)*50


def option_totals(rows):
    if not rows:
        return None
    out = {k:sum(row[k] for row in rows)
           for k in ("callVolume", "putVolume", "callOI", "putOI", "oiChange")}
    out.update(oi=out["callOI"]+out["putOI"],
               volumePCR=out["putVolume"]/out["callVolume"] if out["callVolume"] else None,
               oiPCR=out["putOI"]/out["callOI"] if out["callOI"] else None)
    return out


def chain(code, pairs, expiry, day):
    if not all(set(pair) == {"C", "P"} for pair in pairs.values()):
        raise ValueError("incomplete option pairs")
    totals = option_totals([dict(callVolume=p["C"]["volume"], putVolume=p["P"]["volume"],
                                 callOI=p["C"]["oi"], putOI=p["P"]["oi"],
                                 oiChange=p["C"]["oiChange"]+p["P"]["oiChange"])
                            for p in pairs.values()])
    candidates = [(k, v["C"]["price"], v["P"]["price"]) for k,v in pairs.items()
                  if v["C"]["price"] and v["P"]["price"]]
    iv = strike = None
    if expiry and candidates:
        k, call, put = min(candidates, key=lambda p:abs(p[1]-p[2]))
        if abs(call-put) <= k*.05:
            strike = k
            iv = implied_vol(k, call, put, (date.fromisoformat(expiry)-date.fromisoformat(day)).days)
    return dict(code=code, expiry=expiry, strike=strike, iv=iv, ivChange=None, **totals)


def summarize(day, rows, expiries, ranks, spots):
    """Calculate each contract first, then aggregate published top-20 sides."""
    results = {}
    options = defaultdict(lambda: defaultdict(dict))
    for symbol, row in rows.items():
        match = OPTION.fullmatch(symbol)
        if match:
            options[symbol[:6]][float(match[4])][match[3]] = row
    for product, (name, index, option) in INDICES.items():
        spot = spots.get(product)
        futures, chains = [], []
        for code in sorted(rows):
            if not code.startswith(product):
                continue
            expiry = expiries.get(code)
            row = rows[code]
            if (expiry and expiry <= day) or (not expiry and not row["oi"]):
                continue
            close = row["close"]
            basis = close - spot if close and spot else None
            rank = ranks.get(code, {})
            if rank and max(rank["long"], rank["short"]) > row["oi"]:
                raise ValueError("reported position exceeds open interest")
            futures.append(dict(code=code, expiry=expiry, close=close, oi=row["oi"], oiChange=row["oiChange"],
                                basis=basis, basisPct=basis/spot*100 if basis is not None else None,
                                long=rank.get("long"), short=rank.get("short"), net=rank.get("net"), netChange=None))
        if option:
            for code, pairs in sorted(options.items()):
                if not code.startswith(option):
                    continue
                expiry = expiries.get(code)
                if (expiry and expiry <= day) or (not expiry and not any(x["oi"] for pair in pairs.values() for x in pair.values())):
                    continue
                chains.append(chain(code, pairs, expiry, day))
        if not futures or (option and not chains):
            raise ValueError("no active equity derivatives")
        ranked = [f for f in futures if f["net"] is not None]
        totals = {k:sum(f[k] for f in ranked) if ranked else None for k in ("long","short","net")}
        results[product] = dict(name=name, code=product, index=index, spot=spot, option=option,
                                futures=futures, options=chains, ranked=len(ranked), **totals,
                                totals=option_totals(chains), netChange=None)
    return results


def changes(item, previous):
    """Like-for-like changes even on expiry: no roll from one contract to another."""
    for collection, field in (("futures", "net"), ("options", "iv")):
        earlier = {r["code"]:r[field] for r in previous.get(collection, [])}
        for row in item[collection]:
            a, b = earlier.get(row["code"]), row[field]
            row[field+"Change"] = b-a if a is not None and b is not None else None
    comparable = [r["netChange"] for r in item["futures"] if r["net"] is not None]
    item["netChange"] = sum(comparable) if comparable and None not in comparable else None


def trend(day, item):
    far = item["futures"][-1] if item else {}
    near = item["options"][0] if item and item["options"] else {}
    return dict(time=day, net=item.get("net"), oiPCR=(item.get("totals") or {}).get("oiPCR"),
                iv=near.get("iv"), ivCode=near.get("code"), basisPct=far.get("basisPct"), basisCode=far.get("code"))


def complete(items):
    return len(items) == 4 and all(
        item["spot"] and item["ranked"] and all(
            f["expiry"] and f["close"] and (f["oi"]<10000 or f["net"] is not None)
            for f in item["futures"]
        ) and all(o["expiry"] for o in item["options"])
        for item in items.values()
    )


def collect(days, quotes):
    # Store compact daily aggregates in the worker directory, never in static assets.
    history = {d:v for d,v in cache.read("derivative-days").items() if d in days}
    missing = [d for d in reversed(days) if not complete(history.get(d, {}))]
    markets = cache.batch({d:(daily, d) for d in missing}, 3)
    if not markets:
        return history
    needed = {code[:6] for rows in markets.values() for code in rows}
    expiries = {}
    for mapping in cache.batch({c[2:]:(calendar,c[2:]) for c in needed}, 3).values():
        expiries.update(mapping)
    ranks = cache.batch({(d,p):(positions,d,p) for d in markets for p in INDICES}, 3)
    for d, rows in markets.items():
        try:
            report = summarize(d, rows, expiries,
                               {c:v for p in INDICES for c,v in ranks.get((d,p),{}).items()},
                               {p:q[d] for p,q in quotes.items() if d in q})
        except ValueError as error:
            print("incomplete CFFEX day", d, error, flush=True)
            continue
        if d not in history or complete(report):
            history[d] = report
        else:
            for p, item in report.items():
                prev = history[d][p]
                if item["ranked"] >= prev["ranked"] and item["spot"] and all(
                    x["expiry"] for x in item["futures"]+item["options"]
                ):
                    history[d][p] = item
    cache.write("derivative-days", history)
    return history


def refresh():
    cache.ROOT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(feeds.CN)
    old = cache.read("derivatives")
    data = cache.batch({p:(cache.history, v[1]) for p,v in INDICES.items()})
    quotes = {p:{b["time"]:b["close"] for b in q["bars"] if b["time"] < str(now.date()) or
                 (b["time"] == str(now.date()) and now.hour >= 16)} for p,q in data.items()}
    days = sorted({d for values in quotes.values() for d in values})[-11:]
    if len(days) < 11 or (now.date()-date.fromisoformat(days[-1])).days>15:
        raise ValueError("missing trading calendar")
    history = collect(days, quotes)
    # Wait for publication of the top-20 rankings. Do not overwrite a verified
    # date with a partial intraday result, or mark an earlier date as refreshed.
    valid = [d for d in days if d in history and all(i["ranked"] and i["spot"] for i in history[d].values())]
    if not valid or valid[-1] < old.get("asof",""):
        raise ValueError("no new CFFEX snapshot")
    asof = valid[-1]
    pos = days.index(asof)
    previous = days[pos-1] if pos else None
    items = list(history[asof].values())
    for item in items:
        code = item["code"]
        changes(item, history.get(previous, {}).get(code, {}))
        item["history"] = [trend(d, history.get(d, {}).get(code, {})) for d in days[max(0,pos-9):pos+1]]
    stamp = time.time()
    if old.get("items") == items and old.get("asof") == asof:
        report = old
    else:
        report = dict(items=items, asof=asof, previous=previous, ts=stamp, updated=now.strftime(feeds.TIME), final=True)
    if asof == days[-1]:
        report["verified"] = stamp
    cache.write("derivatives", report)
    print("derivatives", asof, len(items), "days", len(history), flush=True)
    return report


if __name__ == "__main__":
    refresh()
