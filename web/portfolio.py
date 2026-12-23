"""Account-scoped manual A-share ledgers. Money and prices are integer fen."""
import json
import re
import secrets
import threading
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


def timeline(db, trades, selected):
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
    i, base = 0, 0
    for day in sorted(days):
        if day == selected:
            for minute in sorted(ticks):
                while i < len(trades) and trades[i]["day"] == day and trades[i]["minute"] <= minute:
                    apply(positions, trades[i])
                    i += 1
                value = pnl(positions, ticks[minute])
                if positions:
                    intraday.append([minute, delta(value, base)])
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
            holdings, series, ticks, names = timeline(db, trades, day)
            return dict(book, today=today, start=market.START, holdings=holdings, series=series,
                        ticks=ticks, names=names, day=day)
        if data.get("revision") != book["revision"]:
            return {"error": "持仓已在其他窗口更新，请刷新后重试", "conflict": True}, 409
        if op in ("preview", "trade"):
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
    if op != "note":
        market.wake.set()
        market.refresh_history.set()
    return dict(ok=True, revision=revision+1)
