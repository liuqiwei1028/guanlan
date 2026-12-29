"""Account-scoped manual A-share ledgers. Money and prices are integer fen."""
import json
import re
import secrets
import threading
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

import requests

import portfolio_market as market

SCHEMA = market.SCHEMA + """
CREATE TABLE IF NOT EXISTS portfolios(
 uid TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, revision INTEGER NOT NULL, payload BLOB NOT NULL);
"""
DEFAULT = dict(rate="2.5", minimum="5", mode="all")


def load(db, cipher, uid):
    row = db.execute("SELECT revision,payload FROM portfolios WHERE uid=?", (uid,)).fetchone()
    if not row:
        return dict(revision=0, trades=[], notes={}, settings=DEFAULT)
    return dict(json.loads(cipher.decrypt(row[1])), revision=row[0])


def start(database, cipher):
    def periods(db):
        spans = {}
        for row in db.execute("SELECT payload FROM portfolios"):
            book = json.loads(cipher.decrypt(row[0]))
            positions = replay(book["trades"])
            for code, p in positions.items():
                first, last = spans.get(code, (p["first"], p["last"]))
                end = max(last, p["last"]) if last and not p["qty"] else None
                spans[code] = min(first, p["first"]), end
        return spans
    threading.Thread(target=market.collect, args=(database, periods), daemon=True).start()


def number(value, maximum, places=2, zero=True):
    if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,"+str(places)+r"})?", str(value)):
        raise ValueError("请检查价格或费率的格式和小数位数")
    val = Decimal(str(value))
    if val > maximum or (not zero and not val):
        raise ValueError("请检查价格或费率的范围")
    return val


def settings(data):
    mode = data.get("mode")
    if mode not in ("all", "net"):
        raise ValueError("请选择佣金口径")
    return dict(mode=mode, rate=str(number(data.get("rate"), 30, 4)),
                minimum=str(number(data.get("minimum"), 999)))


def fees(amount, sell, cfg):
    def charge(rate):
        return int((amount * Decimal(rate)).to_integral_value(rounding=ROUND_HALF_UP))

    return dict(commission=max(charge(Decimal(cfg["rate"])/10000), int(Decimal(cfg["minimum"])*100)),
                tax=charge("0.0005") if sell else 0, transfer=charge("0.00001"),
                handling=charge("0.0000341") if cfg["mode"] == "net" else 0,
                supervision=charge("0.00002") if cfg["mode"] == "net" else 0)


def order(data, cfg):
    code = str(data.get("code", "")).strip()
    if not re.fullmatch(r"(?:60[0135]|688|00[0123]|30[01])\d{3}", code):
        raise ValueError("请输入沪深 A 股的六位代码")
    code = ("sh" if code.startswith("6") else "sz") + code
    side = data.get("side")
    if side not in ("buy", "sell") or not re.fullmatch(r"[1-9]\d{0,7}", str(data.get("qty"))):
        raise ValueError("请选择买卖方向，股数须为正整数")
    qty = int(data["qty"])
    price = int(number(data.get("price"), 99999, zero=False)*100)
    amount = price * qty
    costs = fees(amount, side == "sell", cfg)
    cash = (amount if side == "sell" else -amount) - sum(costs.values())
    return dict(code=code, price=price, qty=qty, side=side, fees=costs, cash=cash, settings=cfg)


def apply(positions, t, trial=False):
    code, day, qty = t["code"], t["day"], t["qty"]
    p = positions.setdefault(code, dict(code=code, qty=0, basis=0, realized=0, first=day, last=day, bought=0))
    if p["last"] != day:
        p.update(last=day, bought=0)
    if t["side"] == "buy":
        p["qty"] += qty
        p["bought"] += qty
    else:
        if qty > p["qty"] or (not trial and qty > p["qty"] - p["bought"]):
            raise ValueError(day+" 可卖股数不足，请检查此前交易及 T+1 限制")
        p["qty"] -= qty
    # Diluted break-even basis carries net sales until this position closes.
    p["basis"] -= t["cash"]
    if not p["qty"]:
        p["realized"] -= p["basis"]
        p["basis"] = 0
    return p


def replay(trades):
    positions = {}
    for t in trades:
        apply(positions, t)
    return positions


def pnl(positions, prices):
    total = 0
    for code, p in positions.items():
        if p["qty"] and code not in prices:
            return None
        total += p["realized"] + p["qty"]*prices.get(code, 0) - p["basis"]
    return total


def delta(value, base):
    return None if value is None or base is None else value - base


def replay_minutes(positions, orders, ticks, previous, base, estimates):
    """Value the actual inventory minute by minute, without looking ahead to a later price."""
    if base is None:
        return []
    symbols = {s for s, p in positions.items() if p["qty"]} | {t["code"] for t in orders}
    observed = {m: prices for m, prices in ticks.items() if symbols.intersection(prices)}
    if not observed or min(observed) == "15:00":
        return []  # A daily close alone is not an intraday history.
    end = max(max(observed), orders[-1]["minute"] if orders else "09:30")
    prices = previous.copy()
    result = []
    i = 0
    for minute in market.MINUTES:
        if minute > end:
            break
        while i < len(orders) and orders[i]["minute"] <= minute:
            t = orders[i]
            apply(positions, t)
            prices[t["code"]] = t["price"]
            i += 1
        quotes = observed.get(minute, {})
        prices.update(quotes)
        value = pnl(positions, prices)
        if value is None:
            continue
        if any(p["qty"] and s not in quotes for s, p in positions.items()):
            estimates.append(minute)
        result.append([minute, value-base])
    return result


def timeline(db, trades, selected, estimates=None):
    if not trades:
        return [], [], [], {}
    start = trades[0]["day"]
    symbols = {t["code"] for t in trades}
    days = {t["day"] for t in trades}
    days.update(row[0] for row in db.execute(
        "SELECT DISTINCT day FROM pf_marks WHERE symbol=? AND day>=?", (market.INDEX, start)))
    closes, ticks, latest = {}, {}, {}
    names = {}
    for code in symbols:
        row = db.execute("SELECT name FROM pf_names WHERE symbol=?", (code,)).fetchone()
        names[code] = row[0] if row else code[2:]
        for day, price in db.execute("SELECT day,price FROM pf_marks WHERE symbol=? AND day>=? AND minute='15:00'",
                                     (code, start)):
            closes.setdefault(day, {})[code] = price
            days.add(day)
        last = db.execute("SELECT day,minute,price FROM pf_marks WHERE symbol=? ORDER BY day DESC,minute DESC LIMIT 1",
                          (code,)).fetchone()
        if last and last[0] >= start:
            days.add(last[0])
            closes.setdefault(last[0], {})[code] = last[2]
            latest[code] = last[0]+" "+last[1]
        for minute, price in db.execute("SELECT minute,price FROM pf_marks WHERE symbol=? AND day=?", (code, selected)):
            ticks.setdefault(minute, {})[code] = price

    positions, series, intraday = {}, [], []
    i, base, prices = 0, 0, {}
    for day in sorted(days):
        if day == selected:
            orders = [t for t in trades[i:] if t["day"] == day]
            snapshot = {code: pos.copy() for code, pos in positions.items() if pos["qty"] or pos["realized"]}
            intraday = replay_minutes(snapshot, orders, ticks, prices, base,
                                      estimates if estimates is not None else [])
        while i < len(trades) and trades[i]["day"] == day:
            apply(positions, trades[i])
            i += 1
        prices = closes.get(day, {})
        value = pnl(positions, prices)
        series.append([day, delta(value, base), value])
        base = value
    holdings = []
    for code, p in positions.items():
        if p["qty"]:
            price = prices.get(code)
            profit = price*p["qty"]-p["basis"] if price else None
            holdings.append(dict(p, price=price, profit=profit, asof=latest.get(code)))
    return holdings, series, intraday, names


def capital_at(book, day):
    amounts = book.get("capitals", {})
    effective = max((d for d in amounts if d <= day), default=None)
    return {"date": effective, "amount": amounts.get(effective)}


def context(db, book, day):
    """Build a point-in-time snapshot without notes, account identity or future trades."""
    market.validate(db, day)
    history = [t for t in book["trades"] if t["day"] <= day]
    trades = [t for t in history if t["day"] == day]
    positions = replay(history)
    held = {c: p for c, p in positions.items() if p["qty"]}
    if not trades and not held:
        raise ValueError("当日没有成交和持仓，暂时无法回看")
    names = {}
    for code in held.keys() | {t["code"] for t in trades}:
        row = db.execute("SELECT name FROM pf_names WHERE symbol=?", (code,)).fetchone()
        names[code] = (row[0] if row else "") + "（" + code[2:] + "）"

    def yuan(fen):
        return f"{fen/100:.2f}元"

    cash = sum(t["cash"] for t in trades)
    costs = sum(sum(t["fees"].values()) for t in trades)
    totals, lines, quantities = [], [], {}
    for side, label in (("buy", "买入"), ("sell", "卖出")):
        group = [t for t in trades if t["side"] == side]
        totals.append(f"{label}{len(group)}笔，成交{yuan(sum(t['price']*t['qty'] for t in group))}")
    for t in trades:
        direction = "买入" if t["side"] == "buy" else "卖出"
        key = direction + names[t["code"]]
        quantities[key] = quantities.get(key, 0) + t["qty"]
        lines.append(f"{t['minute']} {direction}{names[t['code']]} {t['qty']}股，"
                     f"成交价{yuan(t['price'])}，费用{yuan(sum(t['fees'].values()))}。")
    recap = "，".join(totals) + f"，费用合计{yuan(costs)}，资金净变动{yuan(cash)}。" if trades else "当日没有录入买卖成交。"
    if quantities:
        recap += "、".join(f"{key}{qty}股" for key, qty in quantities.items())+"。"
    assets = capital_at(book, day)
    capital, value, stocks = assets["amount"], 0, []
    for code, p in held.items():
        quote = db.execute("SELECT minute,price FROM pf_marks WHERE symbol=? AND day=? ORDER BY minute DESC LIMIT 1",
                           (code, day)).fetchone()
        price = quote[1] if quote else None
        worth = price*p["qty"] if price else None
        value = value + worth if worth is not None and value is not None else None
        recent = list(db.execute("SELECT day,price FROM pf_marks WHERE symbol=? AND day<? AND minute='15:00' "
                                 "ORDER BY day DESC LIMIT 20", (code, day)))
        levels = {}
        if price:
            for n in (5, 20):
                if len(recent) >= n:
                    prices = [r[1] for r in recent[:n]]
                    levels.update({f"前{n}日收盘低点": min(prices)/100, f"前{n}日收盘高点": max(prices)/100,
                                   f"前{n}日均线": round(sum(prices)/n/100, 2)})
        stocks.append({"代码": code[2:], "名称": names[code], "股数": p["qty"],
                       "摊薄成本": round(p["basis"]/p["qty"]/100, 3),
                       "持仓盈亏": (worth-p["basis"])/100 if worth else None,
                       "价格时间": quote[0] if quote else None, "价格": price/100 if price else None,
                       "持仓占比": f"{worth/capital:.2%}" if capital and worth else None,
                       "参考位": levels, "此前收盘价": [[r[0], r[1]/100] for r in reversed(recent)]})
    weight = f"{value/capital:.2%}" if capital and value is not None else None
    reason = "未设置当日总仓位" if not capital else "当日行情不完整"
    exposure = "已清仓" if not held else ("股票仓位"+weight if weight else "仓位未知（"+reason+"）")
    return {"交易日": day, "操作汇总": recap, "成交明细": lines, "持仓概况": exposure,
            "总资产": yuan(capital) if capital else None, "资产基准日": assets["date"],
            "股票市值": yuan(value) if value is not None else None, "持仓": stocks}


def handle(db, cipher, uid, data):
    op = data.get("op", "read")
    book = load(db, cipher, uid)
    today = str(market.now().date())
    day = data.get("day") or today
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return {"error": "日期格式有误"}, 400
    trades = book["trades"]
    try:
        if op == "read":
            estimates = []
            holdings, series, ticks, names = timeline(db, trades, day, estimates)
            return dict(book, today=today, start=market.START, holdings=holdings, series=series,
                        ticks=ticks, estimated=estimates, names=names, day=day, capital=capital_at(book, today),
                        selectedCapital=capital_at(book, day))
        if data.get("revision") != book["revision"]:
            return {"error": "持仓已在其他窗口更新，请刷新后重试", "conflict": True}, 409
        if op == "context":
            return context(db, book, day)
        if op == "capital":
            if not market.START <= date.fromisoformat(day).isoformat() <= today:
                raise ValueError("请选择有效的资产基准日")
            book.setdefault("capitals", {})[day] = int(number(data.get("amount"), 999999999, zero=False)*100)
        elif op in ("preview", "trade"):
            cfg = settings(data)
            trade = order(data, cfg)
            if op == "preview":
                positions = replay(trades)
                before = positions.get(trade["code"], {}).copy()
                after = apply(positions, dict(trade, day=today), trial=True)
                return dict(before=before, after=after, trade=trade)
            minute = data.get("minute")
            if not isinstance(minute, str) or not re.fullmatch(r"(?:(?:09|10|11|13|14):[0-5]\d|15:00)", minute):
                raise ValueError("请检查成交时间")
            if not ("09:25" <= minute <= "11:30" or "13:00" <= minute <= "15:00"):
                raise ValueError("请输入沪深交易时段内的成交时间")
            if day == today and minute > market.now().strftime("%H:%M"):
                raise ValueError("不能录入未来成交")
            market.validate(db, day, trade["code"])
            trades.append(dict(trade, day=day, minute=minute, id=secrets.token_hex(12)))
            trades.sort(key=lambda t: (t["day"], t["minute"]))
            replay(trades)
            book["settings"] = cfg
        elif op == "remove":
            book["trades"] = [t for t in trades if t["id"] != data.get("id")]
            if len(book["trades"]) == len(trades):
                raise ValueError("未找到该笔交易")
            replay(book["trades"])
        elif op == "note":
            entry = {key: data.get(key) for key in ("summary", "plan")}
            if any(not isinstance(v, str) or len(v) > 4000 for v in entry.values()):
                raise ValueError("每栏最多填写 4000 字")
            market.validate(db, day)
            if any(v.strip() for v in entry.values()):
                if data.get("generated") is True:
                    book.setdefault("reviews", {})[day] = entry
                book["notes"][day] = entry
            else:
                book["notes"].pop(day, None)
        else:
            raise ValueError("未知持仓操作")
    except requests.RequestException:
        return {"error": "行情暂不可用，未写入，请稍后重试"}, 503
    except ValueError as exc:
        return {"error": str(exc)}, 400
    except (KeyError, TypeError, IndexError):
        return {"error": "行情暂不可用，未写入，请稍后重试"}, 503
    revision = book.pop("revision")
    payload = cipher.encrypt(json.dumps(book, ensure_ascii=False).encode())
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT revision FROM portfolios WHERE uid=?", (uid,)).fetchone()
    if (row[0] if row else 0) != revision:
        return {"error": "持仓已更新，请刷新核对，避免重复录入", "conflict": True}, 409
    db.execute("INSERT OR REPLACE INTO portfolios VALUES(?,?,?)", (uid, revision+1, payload))
    db.commit()
    if op in ("trade", "remove"):
        market.wake.set()
        market.refresh_history.set()
        market.refresh_minutes.set()
    return dict(ok=True, revision=revision+1)
