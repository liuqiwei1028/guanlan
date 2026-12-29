"""沪深京 A 股盘后复盘。盘中数据不作收盘快照。

CSV 以 UTF-8 编码，日期 YYYY-MM-DD，每个交易日一行
data/recap.csv
date,up,down,flat,upAmount,downAmount,upVolume,downVolume,limitUp,limitDown,sh,shChange,cyb,cybChange
data/recap_boards.csv
date,name,change,flow
data/recap_stocks.csv
date,code,name,change,flow

成交额与净流入单位为亿元，涨跌幅用百分数，成交量采用一致单位。
个股净流入 https://finance.sina.com.cn/temp/guest4377.shtml
TRIN https://www.mcoscillator.com/learning_center/weekly_chart/what_really_drives_the_arms_index/
MCL https://chartschool.stockcharts.com/table-of-contents/market-indicators/mcclellan-oscillator
"""
import csv
import hashlib
import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as JobTimeout
from datetime import date as Date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

DATA = Path(__file__).resolve().parent / 'data'
CACHE = DATA / 'cache'
TZ = timezone(timedelta(hours=8))
BASE = 'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
RANKS = ('strong', 'weak', 'inflow', 'outflow')
STOCK_RANKS = ('stockInflow', 'stockOutflow')
STOCK_SOURCE = '新浪财经 · 个股资金流向'
STOCK_DESCRIPTION = ('个股按新浪资金榜所覆盖的 A 股当日流入额减流出额排序，单位亿元。'
                     '剔除 ETF、债券等非股票标的，采用全单净额，与主力净流入的口径不同。')
COUNTS = ('up', 'down', 'flat', 'limitUp', 'limitDown')
VALUES = (*COUNTS, 'upAmount', 'downAmount', 'upVolume', 'downVolume')
DESCRIPTION = ('TRIN＝涨跌家数比÷涨跌成交量比。MCL 采用麦克莱伦振荡指标，'
               '取 (上涨−下跌)÷(上涨＋下跌)×1000 的 19 日与 39 日指数均线差。')
_log = logging.getLogger(__name__)
_local = threading.local()
_lock = threading.Lock()
_jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix='recap')
_pending, _next_refresh = None, 0.0


def _now():
    return datetime.now(TZ)


def _date(value):
    return Date.fromisoformat(value).isoformat()


def _trin(record):
    up, down, uv, dv = (record.get(k) for k in ('up', 'down', 'upVolume', 'downVolume'))
    if all(v is not None and v > 0 for v in (up, down, uv, dv)):
        return round((up / down) / (uv / dv), 3)
    return None


def _mcl(history, day):
    ratios = []
    for d in sorted(k for k in history if k <= day):
        up, down = history[d]['up'], history[d]['down']
        if up + down:
            ratios.append(1000 * (up - down) / (up + down))
    if len(ratios) < 39:
        return None

    def ema(period):
        value = sum(ratios[:period]) / period
        for ratio in ratios[period:]:
            value += (ratio - value) * 2 / (period + 1)
        return value

    return round(ema(19) - ema(39), 2)


def _leaders(boards):
    # 上下榜按相对强弱，流向榜只包含方向一致的净额。
    boards = list(boards)

    def rank(i, reverse, side=0):
        rows = [r for r in boards if r[i] is not None and (not side or r[i] * side > 0)]
        rows.sort(key=lambda r: r[i], reverse=reverse)
        return [{'name': r[0], 'value': round(r[i], 2)} for r in rows[:10]]

    return dict(strong=rank(1, True), weak=rank(1, False),
                inflow=rank(2, True, 1), outflow=rank(2, False, -1))


def _number(raw, integer=False):
    if raw is None or not str(raw).strip():
        return None
    value = int(raw) if integer else float(raw)
    if not math.isfinite(value):
        raise ValueError('非有限数')
    return value


def _stock_code(raw):
    """股票排行混有货币、债券等 ETF，采用 A 股代码段白名单。"""
    code = raw.strip().lower()
    if re.fullmatch(r'\d{6}', code):
        code = ('sh' if code.startswith('6') else 'sz' if code.startswith(('0', '3')) else 'bj') + code
    if re.fullmatch(r'sh(?:60[0135]|68[89])\d{3}|sz(?:00[0123]|30[01])\d{3}|bj(?:[48]\d|92)\d{4}', code):
        return code
    return None


def _stock_leaders(rows):
    """按未舍入的带符号净额分别排名，零净额不入榜。"""
    rows = list(rows)
    def ranking(side):
        eligible = [x for x in rows if x['value'] * side > 0]
        eligible.sort(key=lambda x: (-side * x['value'], x['code']))
        return [dict(x, value=round(x['value'], 4)) for x in eligible[:10]]
    return dict(stockInflow=ranking(1), stockOutflow=ranking(-1))


def _csv_data(now):
    records, boards, stocks, issues = {}, {}, {}, []
    for filename in ('recap.csv', 'recap_boards.csv', 'recap_stocks.csv'):
        path = DATA / filename
        if not path.is_file():
            continue
        try:
            with path.open(encoding='utf-8-sig', newline='') as fh:
                for n, row in enumerate(csv.DictReader(fh), start=2):
                    try:
                        d = _date(row['date'].strip())
                        if Date.fromisoformat(d).weekday() > 4 or d > str(now.date()) or (d == str(now.date()) and now.hour < 15):
                            raise ValueError('尚未收盘')
                        if filename == 'recap_boards.csv':
                            name = row['name'].strip()
                            change, flow = _number(row['change']), _number(row['flow'])
                            if not name or (change is None and flow is None):
                                raise ValueError('缺少板块数据')
                            boards.setdefault(d, {})[name] = (name, change, flow)
                            continue
                        if filename == 'recap_stocks.csv':
                            code, name = _stock_code(row['code']), row['name'].strip()
                            change, flow = _number(row.get('change')), _number(row['flow'])
                            entries = stocks.setdefault(d, {})
                            if not code or not name or flow is None or code in entries:
                                raise ValueError('个股代码、名称或净额缺失，或同日代码重复')
                            entries[code] = dict(code=code, name=name, value=flow, change=change)
                            continue
                        rec = {k: _number(row.get(k), k in COUNTS) for k in VALUES}
                        if any(v is not None and v < 0 for v in rec.values()):
                            raise ValueError('统计值不能为负')
                        if rec['up'] is None or rec['down'] is None or not rec['up'] + rec['down']:
                            raise ValueError('缺少涨跌家数')
                        if (rec['limitUp'] or 0) > rec['up'] or (rec['limitDown'] or 0) > rec['down']:
                            raise ValueError('涨跌停家数错误')
                        if d in records:
                            raise ValueError('重复日期')
                        idx = []
                        for key, name, code in [('sh', '上证指数', 'sh000001'), ('cyb', '创业板指', 'sz399006')]:
                            if row.get(key):
                                idx.append(dict(name=name, code=code, price=_number(row[key]),
                                                change=_number(row.get(key + 'Change'))))
                        records[d] = dict(rec, source='本地 CSV', indices=idx, description='用户导入的收盘统计。')
                    except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
                        if len(issues) < 3:
                            issues.append(f'{filename} 第 {n} 行未导入，请检查日期与字段。')
        except (OSError, UnicodeError, csv.Error):
            issues.append(f'无法读取 {filename}，请检查权限与 UTF-8 编码。')
    for d, rec in records.items():
        rec.update(_leaders(boards.get(d, {}).values()))
        if d in stocks:
            rec.update(_stock_leaders(stocks[d].values()), stockSource='本地 recap_stocks.csv',
                       stockDescription='个股仅按该交易日已导入的样本净额排名，资金单位亿元。')
    return records, issues


def _get(url, **options):
    if not hasattr(_local, 'session'):
        _local.session = requests.Session()
        _local.session.headers.update({'Referer': 'https://finance.sina.com.cn/',
                                       'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
    response = _local.session.get(url, timeout=(3.5, 5), **options)
    response.raise_for_status()
    return response


def _indices(now):
    """新浪股票列表只有时分秒，另用同源指数校验行情所属日期。"""
    raw = _get('https://hq.sinajs.cn/list=sh000001,sz399006').content.decode('gb18030')
    idx, dates = [], set()
    for code in ('sh000001', 'sz399006'):
        vals = raw.split('hq_str_' + code + '="', 1)[1].split('"', 1)[0].split(',')
        dates.add(_date(vals[30]))
        if vals[31] < '15:00:00':
            return None, []
        idx.append(dict(name=vals[0], code=code, price=round(float(vals[3]), 2),
                        change=round(100 * (float(vals[3]) / float(vals[2]) - 1), 2)))
    if len(dates) != 1 or max(dates) > str(now.date()):
        raise ValueError('行情日期不一致')
    if max(dates) == str(now.date()) and now.hour < 15:
        return None, []
    return dates.pop(), idx


def _boards():
    rows = _get(BASE + 'MoneyFlow.ssl_bkzj_bk?num=500&sort=netamount&asc=0&page=1&fenlei=1').json()
    if not rows or len(rows) >= 500 or any(r['cate_type'] != '1' for r in rows):
        raise ValueError('概念板块快照不完整')
    return _leaders([(r['name'], float(r['avg_changeratio']) * 100, float(r['netamount']) / 1e8)
                     for r in rows])


def _money_flow_page(side):
    """新浪个股榜按净流入额正、倒排序，过滤非 A 股后各取十名。"""
    result = []
    for page in (1, 2):
        records = _get(BASE + 'MoneyFlow.ssl_bkzj_ssggzj?num=60&sort=netamount'
                       f'&asc={int(side < 0)}&page={page}').json()
        if not isinstance(records, list):
            raise ValueError('个股资金榜不可用')
        for row in records:
            code = _stock_code(row['symbol'])
            if not code:
                continue
            net = _number(row['netamount'])
            if net is None or net * side <= 0 or not row['name'].strip():
                raise ValueError('资金榜排序或名称异常')
            if result and side * net > side * result[-1]['net']:
                raise ValueError('资金榜未按净额排序')
            result.append(dict(code=code, name=row['name'].strip(), net=net))
            if len(result) == 10:
                return result
        if len(records) < 60:
            break
    raise ValueError('不足十只有效 A 股')


def _verified_flow(entry, day):
    # 排行接口本身没有日期。每只股票均须与按日资金流的交易日、净流额一致。
    code = entry['code']
    rows = _get(BASE + f'MoneyFlow.ssl_qsfx_zjlrqs?daima={code}&page=1&num=1&sort=opendate&asc=0').json()
    if not rows or rows[0]['opendate'] != day or _number(rows[0]['netamount']) != entry['net']:
        raise ValueError('个股资金净额与对应交易日的汇总记录不一致')
    change = _number(rows[0]['changeratio'])
    return dict(code=code, name=entry['name'], value=entry['net'] / 1e8,
                change=round(change * 100, 2) if change is not None else None)


def _stock_flows(day):
    with ThreadPoolExecutor(max_workers=5) as pool:
        incoming, outgoing = pool.map(_money_flow_page, (1, -1))
        candidates = incoming + outgoing
        if len({r['code'] for r in candidates}) != 20:
            raise ValueError('个股榜单重复或缺项')
        verified = pool.map(lambda r: _verified_flow(r, day), candidates)
        return dict(_stock_leaders(verified), stockSource=STOCK_SOURCE,
                    stockDescription=STOCK_DESCRIPTION)


def _stock_page(page):
    return _get(BASE + 'Market_Center.getHQNodeData?'
                f'page={page}&num=100&sort=symbol&asc=1&node=hs_a&symbol=&_s_r_a=init').json()


def _market_rows():
    count = int(_get(BASE + 'Market_Center.getHQNodeStockCount?node=hs_a').json())
    if not 3000 < count < 15000:
        raise ValueError('全 A 数量异常')
    rows = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for part in pool.map(_stock_page, range(1, math.ceil(count / 100) + 1)):
            rows.extend(part)
    if len(rows) != count or len({r['symbol'] for r in rows}) != count:
        raise ValueError('全 A 列表缺页或重复')
    return rows


def _all_stocks():
    rows = _market_rows()
    active = [r for r in rows if float(r['volume'] or 0) > 0]
    if len(active) < 0.8 * len(rows) or any(r['ticktime'] < '15:00:00' for r in active):
        raise ValueError('部分页面尚未收盘')
    return active


def _breadth(rows):
    result = dict(flat=0, up=0, down=0, flatAmount=0, upAmount=0, downAmount=0, upVolume=0, downVolume=0)
    for row in rows:
        move = float(row['pricechange'])
        side = 'up' if move > 0 else 'down' if move < 0 else 'flat'
        result[side] += 1
        result[side + 'Amount'] += float(row['amount'])
        if move:
            result[side + 'Volume'] += int(row['volume'])
    result['totalAmount'] = result['upAmount'] + result['flatAmount'] + result['downAmount']
    for key in ('upAmount', 'downAmount', 'flatAmount', 'totalAmount'):
        result[key] = round(result[key] / 1e8, 2)
    return result


def _limits(rows, day):
    # 仅用价差筛出候选，再与腾讯当日实际涨停价、跌停价逐只核对。
    symbols = []
    for row in rows:
        prev = float(row['settlement'])
        if any(abs(abs(float(row['pricechange'])) - prev * rate) <= 0.01001
               for rate in (0.05, 0.10, 0.20, 0.30)):
            symbols.append(row['symbol'])
    seen, up, down = set(), 0, 0
    for idx in range(0, len(symbols), 90):
        raw = _get('https://qt.gtimg.cn/q=' + ','.join(symbols[idx:idx+90])).content.decode('gb18030')
        for symbol, quote in re.findall(r'v_([a-z]{2}\d{6})="([^"]+)"', raw):
            vals = quote.split('~')
            if vals[30][:8] != day.replace('-', '') or vals[30][8:12] < '1500':
                raise ValueError('涨跌停价日期不一致')
            seen.add(symbol)
            up += float(vals[3]) == float(vals[47])
            down += float(vals[3]) == float(vals[48])
    if seen != set(symbols):
        raise ValueError('涨跌停价缺失')
    return dict(limitUp=up, limitDown=down)


def _history():
    """仅保留公开历史全 A 涨跌家数，为 MCL 提供预热区间。"""
    with _get('https://edson.hk/', stream=True, headers={'Referer': None}) as feed:
        data = bytearray()
        for chunk in feed.iter_content(65536):
            data.extend(chunk)
            if len(data) > 2_500_000:
                break
            if b'</script>' not in data[-len(chunk)-10:]:
                continue
            block = re.search(rb'<script id="DATA" type="application/json">([^<]+)</script>', data)
            if block:
                points = json.loads(block[1])['market']
                result = {}
                for key, amount, volume, down, up, flat, count in points[-220:]:
                    if min(down, up, flat) < 0 or count < up + down:
                        continue
                    day = _date(f'{key[:4]}-{key[4:6]}-{key[6:]}')
                    result[day] = dict(up=up, down=down, flat=flat)
                if result:
                    return result
    raise ValueError('历史涨跌家数暂不可用')


def _read(name):
    try:
        with (CACHE / name).open(encoding='utf-8') as fh:
            data = json.load(fh)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def _write(name, data):
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / name
    temp = target.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    temp.replace(target)


def _fetch_history(now):
    history = _history()
    cutoff = str(now.date() if now.hour >= 15 else now.date() - timedelta(days=1))
    history = {d: row for d, row in history.items() if d <= cutoff}
    if history:
        _write('recap_breadth.json', history)


def _final_time(now, day):
    # 等待盘后固定价格交易完成，再归档一次最终成交量。
    return day < str(now.date()) or (now.hour, now.minute) >= (15, 40)


def _ready(record, now, day):
    return record.get('complete') and (record.get('final', True) or not _final_time(now, day))


def _stocks_ready(record, now, day):
    return (all(len(record.get(key, [])) == 10 for key in STOCK_RANKS)
            and (record.get('stockFinal', False) or not _final_time(now, day)))


def _refresh(now):
    with ThreadPoolExecutor(max_workers=4) as pool:
        history = pool.submit(_fetch_history, now)
        day, idx = _indices(now)
        if not day:
            return
        snapshots = _read('recap.json')
        prev = snapshots.get(day, {})
        # 分开更新个股榜和旧版收盘快照，避免一项缺失时反复下载全部个股行情。
        needs_market = not _ready(prev, now, day)
        stock_job = None if _stocks_ready(prev, now, day) else pool.submit(_stock_flows, day)
        rec = dict(prev, indices=idx)
        if needs_market:
            boards = pool.submit(_boards)
            all_stocks = pool.submit(_all_stocks)
            errors = []
            try:
                rec.update(boards.result())
            except Exception:
                _log.warning('概念板块加载失败', exc_info=True)
                errors.append('概念榜保留盘后初值。' if rec.get('strong') else '概念板块行情暂不可用。')
            if not prev:
                # 首次下载数十页行情时先保留当日指数及概念排行。
                snapshots[day] = rec
                _write('recap.json', snapshots)
            try:
                rows = all_stocks.result()
                rec.update(_breadth(rows))
            except Exception:
                _log.warning('全市场行情加载失败', exc_info=True)
                errors.append('逐股汇总保留盘后初值。' if 'up' in rec else
                              '逐股快照不完整，暂缺分组成交额、TRIN 和涨跌停统计。')
            else:
                try:
                    rec.update(_limits(rows, day))
                except Exception:
                    _log.warning('涨跌停统计加载失败', exc_info=True)
                    errors.append('涨跌停价未能完整核验。')
            rec.update(complete=not errors, final=_final_time(now, day), errors=errors)
        if stock_job is not None:
            try:
                rec.update(stock_job.result(), stockFinal=_final_time(now, day))
                rec.pop('stockError', None)
            except Exception:
                _log.warning('个股资金榜加载失败', exc_info=True)
                rec['stockError'] = ('个股资金榜保留盘后初值。' if rec.get('stockInflow') else
                                     '个股资金榜尚未完成同日核验，暂不展示。')
        if (needs_market or stock_job is not None) and day == _indices(_now())[0]:
            snapshots[day] = rec
            _write('recap.json', snapshots)
        history.result()


def _ensure_cache(now):
    global _pending, _next_refresh
    with _lock:
        if not _pending or (_pending.done() and time.monotonic() >= _next_refresh):
            _pending = _jobs.submit(_refresh, now)
            _next_refresh = time.monotonic() + 180
        job = _pending
    try:
        job.result(timeout=8.8)
    except JobTimeout:
        return ['正在同步最新收盘快照，请稍后刷新。']
    except Exception:
        return ['部分行情源未响应，已读取本地收盘记录。']
    return []


_shared_lock = threading.Lock()


def _shared_snapshot(server, day):
    url = urlsplit(server)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("无效的复盘服务地址")
    # Only the public trading date goes to the server. No login or model credentials.
    response = requests.get(server + "/api/review", params={"date": day or ""},
                            timeout=(4, 14), allow_redirects=False)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or data.get("demo") or data.get("error"):
        raise ValueError("无效的收盘快照")
    stamp = _date(data["date"])
    now = _now()
    if ((day and stamp != day) or stamp > str(now.date()) or
            (stamp == str(now.date()) and now.hour < 15 and (data.get("up") is not None or data.get("indices")))):
        raise ValueError("收盘日期不匹配")
    for key in (*RANKS, *STOCK_RANKS, "indices"):
        if not isinstance(data[key], list) or len(data[key]) > 10:
            raise ValueError("无效的行情列表")
        for row in data[key]:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                raise ValueError("无效的行情记录")
            if not math.isfinite(row["price" if key == "indices" else "value"]):
                raise ValueError("无效的行情数值")
            if key in STOCK_RANKS and (not isinstance(row["code"], str) or not _stock_code(row["code"])):
                raise ValueError("无效股票代码")
    for key in (*VALUES, "trin", "mcl"):
        if data.get(key) is not None and not math.isfinite(data[key]):
            raise ValueError("无效的复盘统计")
    if not isinstance(data["errors"], list) or not all(isinstance(e, str) for e in data["errors"]):
        raise ValueError("无效的同步状态")
    data["dates"] = [d for d in map(_date, data["dates"]) if d <= str(now.date())]
    data.pop("focus", None)  # Recomputed locally just like the web response.
    return data


_STATS = (*VALUES, "mcl", "trin")
_LISTS = {"indices": 2, **{k: 10 for k in (*RANKS, *STOCK_RANKS)}}


def _coverage(row):
    # Give partial lists less weight than a full ranking for the same session.
    return (sum(row.get(k) is not None for k in _STATS) +
            sum(min(len(row[k])/size, 1) for k, size in _LISTS.items()))


def mobile_review(server, day=None):
    """Read the hosted archive, keeping the best same-day record for offline replay."""
    server = server.rstrip("/")
    filename = "recap_shared_" + hashlib.sha256(server.encode()).hexdigest()[:16] + ".json"
    try:
        remote = _shared_snapshot(server, day)
    except (requests.RequestException, OSError, ValueError, TypeError, KeyError, OverflowError):
        remote = None
    with _shared_lock:
        saved = _read(filename)
        target = remote["date"] if remote else day or max(saved, default=None)
        cached = saved.get(target)
        if remote and _coverage(remote) and (not cached or _coverage(remote) >= _coverage(cached)):
            saved[target] = remote
            try:
                _write(filename, {k: saved[k] for k in sorted(saved)[-60:]})
            except OSError:
                _log.warning("无法保存手机复盘缓存")
    if remote and _coverage(remote) == len(_STATS)+len(_LISTS):
        return remote
    # Older devices may already have a richer local snapshot. Never fill one day's
    # record with another day's indices, ranks, or flow totals.
    local = review(day if not remote else target, refresh=not (cached or remote))
    choices = [r for r in (remote, cached, local) if r]
    result = max(choices, key=lambda r: (r["date"], _coverage(r)))
    dates = sorted(set(saved).union(*(r["dates"] for r in choices)), reverse=True)
    errors = list(result["errors"])
    if result is not remote:
        errors = [e for e in errors if "正在同步" not in e]
        errors.insert(0, "复盘服务暂时不可用，显示本机记录。" if not remote else "服务器快照尚未齐全，显示同日本机记录。")
    return dict(result, dates=dates, errors=errors)


def review(date=None, *, refresh=True):
    """按指定日期或最近一个收盘日返回实际复盘数据。"""
    now = _now()
    date = _date(date) if date else None
    imported, issues = _csv_data(now)
    snapshots, history = _read('recap.json'), _read('recap_breadth.json')
    today = str(now.date())
    known = set(imported) | set(snapshots) | set(history)
    latest = date is None or date == today or not known or date == max(known)
    current = snapshots.get(today, {})
    complete = (_ready(current, now, today) and len(history) >= 39 and
                (not current.get('indices') or _stocks_ready(current, now, today)))
    if (refresh and latest and (date or today) not in imported and
            not complete):
        issues.extend(_ensure_cache(now))
        snapshots, history = _read('recap.json'), _read('recap_breadth.json')
    has_history = bool(history)
    for d, r in snapshots.items():
        if r.get('up') is not None:
            history[d] = r
    dates = sorted(set(imported) | set(snapshots) | set(sorted(history)[-30:]), reverse=True)
    day = date or (dates[0] if dates else today)
    if day in imported:
        history, row = imported, imported[day]
        source, notes = row['source'], row['description']
    else:
        row = {**history.get(day, {}), **snapshots.get(day, {})}
        if day in snapshots:
            source = '新浪财经'
            if row.get('limitUp') is not None:
                source += ' · 腾讯证券'
            if row.get('up') is not None and row.get('upVolume') is None:
                source += ' · EdsonStock'
            notes = '沪深京 A 股，剔除无成交股票。概念榜按新浪板块平均涨跌幅和资金净额排名，成分可能重叠。'
            if snapshots[day].get('final') is False:
                notes += '盘后交易数据尚未完成最终核验。'
        else:
            source, notes = 'EdsonStock', '公开历史仅提供全 A 涨跌家数。完整复盘需对应日期的本地快照或 CSV。'
        if row and has_history:
            notes += '历史广度由 EdsonStock 汇总。'
    rec = {k: row.get(k) for k in VALUES}
    rec.update({k: row.get(k, []) for k in (*RANKS, *STOCK_RANKS, 'indices')})
    rec.update(stockSource=row.get('stockSource', ''), stockDescription=row.get('stockDescription', ''))
    if row.get('stockError'):
        issues.append(row['stockError'])
    elif row and not rec['stockSource']:
        rec['stockDescription'] = '该交易日暂无个股资金归档，可用 recap_stocks.csv 配合收盘统计导入。'
    mcl = _mcl(history, day) if row.get('up') is not None else None
    if not row:
        source = '暂无数据'
        issues.append('该日没有已收盘记录。')
    elif mcl is None:
        issues.append('MCL 需要至少 39 个有效交易日的涨跌家数。')
    if row and day not in dates:
        dates.append(day)
    return dict(rec, date=day, dates=dates, source=source, description=notes + DESCRIPTION,
                trin=_trin(row), mcl=mcl, errors=issues + row.get('errors', []))
