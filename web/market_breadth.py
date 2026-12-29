"""Server-side A-share turnover and breadth. Never write intraday data to the close archive."""
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import urlsplit

import requests
import recap

CACHE = 'market_breadth.json'
BATCH = 400
QUOTES = 'https://hq.sinajs.cn/list='
_log = logging.getLogger(__name__)


def _quotes(codes):
    text = recap._get(QUOTES + ','.join(codes)).content.decode('gb18030', 'replace')
    data = {code: raw.split(',') for code, raw in re.findall(r'hq_str_([a-z]{2}\d{6})="([^"]*)"', text)}
    if set(data) != set(codes) or any(len(v) < 32 for v in data.values()):
        raise ValueError('分批行情存在缺项')
    return data


def _retry(fn, *args):
    try:
        return fn(*args)
    except (requests.RequestException, ValueError):
        time.sleep(.6)
        return fn(*args)


def _universe():
    symbols = [r['symbol'] for r in recap._market_rows()]
    if not all(re.fullmatch(r'(?:sh|sz|bj)\d{6}', s) for s in symbols) or {s[:2] for s in symbols} != {'sh','sz','bj'}:
        raise ValueError('全 A 股票范围异常')
    return symbols


def _batch(codes, day):
    rows = []
    for v in _retry(_quotes, codes).values():
        volume = int(v[8])
        if not volume:
            continue
        prev, price, amount = float(v[2]), float(v[3]), float(v[9])
        if (v[30] != day or volume < 0 or
                not all(math.isfinite(x) and x > 0 for x in (prev, price, amount))):
            raise ValueError('个股交易日期或行情异常')
        rows.append(dict(pricechange=price-prev, volume=volume, amount=amount, ticktime=v[31]))
    return rows


def _metrics(day, clock, values):
    history = recap._read('recap_breadth.json')
    for d, row in recap._read('recap.json').items():
        if row.get('up') is not None and row.get('down') is not None:
            history[d] = row
    # Substitute today's cumulative counts once, irrespective of the number of polls.
    history[day] = values
    return dict(date=day, time=clock, source='新浪财经', trin=recap._trin(values),
                mcl=recap._mcl(history, day), **{k:values[k] for k in
                ('up','down','flat','upAmount','downAmount','flatAmount','totalAmount')})


def _sample(pool, codes, day, stamp):
    jobs = [pool.submit(_batch, codes[i:i+BATCH], day) for i in range(0, len(codes), BATCH)]
    rows = []
    for job in jobs:
        batch = job.result()
        if not batch:
            raise ValueError('部分行情尚未开盘')
        latest = datetime.fromisoformat(day+' '+max(r['ticktime'] for r in batch))
        if latest.strftime('%H:%M') < '09:30' or abs((latest-stamp).total_seconds()) > 120:
            raise ValueError('分批行情时间异常')
        rows.extend(batch)
    if len(rows) < len(codes)*.8:
        raise ValueError('有效成交股票过少')
    clock = sorted(r['ticktime'] for r in rows)[len(rows)//2]
    observed = datetime.fromisoformat(day+' '+clock)
    if abs((observed-stamp).total_seconds()) > 120:
        raise ValueError('批量行情与指数时间不一致')
    return _metrics(day, clock, recap._breadth(rows))


def _trading(now):
    hm = now.strftime('%H:%M')
    return now.weekday() < 5 and ('09:30' <= hm < '11:30' or '13:00' <= hm < '15:00')


def collect():
    """One sampler shared by all web and phone clients, including during lunch and restarts."""
    symbols, session = [], None
    with ThreadPoolExecutor(5, thread_name_prefix='breadth') as pool:
        while True:
            start = time.monotonic()
            now = recap._now()
            hm = now.strftime('%H:%M')
            active = _trading(now)
            boundary = now.weekday() < 5 and hm in ('11:30','11:31','15:00','15:01','15:41')
            delay = 30 if active or boundary else 60
            try:
                last = recap._read(CACHE)
                if active or boundary or not last or (now.weekday() < 5 and hm > '09:30' and
                        (last['date'] < str(now.date()) or hm >= '15:00' and last['time'] < '15:00:00')):
                    fields = _retry(_quotes, ['sh000001'])['sh000001']
                    day = recap._date(fields[30])
                    stamp = datetime.fromisoformat(day+' '+fields[31])
                    if (fields[31] >= '09:30:00' and day <= str(now.date()) and
                            (day == str(now.date()) or fields[31] >= '15:00:00' and not last)):
                        if day != session:
                            symbols = _retry(_universe)
                            session = day
                        record = _sample(pool, symbols, day, stamp)
                        if (day,record['time']) >= (last.get('date',''),last.get('time','')):
                            recap._write(CACHE, record)
            except Exception as exc:
                _log.warning("Market breadth refresh failed (%s)", type(exc).__name__)
            time.sleep(max(3, delay-(time.monotonic()-start)))


def current():
    now = recap._now()
    data = recap._read(CACHE)
    archive = recap._read('recap.json')
    day = max(archive, default='')
    if day and day >= data.get('date',''):
        close = archive[day]
        if close.get('totalAmount') is not None and (close.get('final') or data.get('time','') < '15:00:00'):
            data = _metrics(day, '15:00:00', close)
    if not data:
        return dict(status='waiting')
    stamp = datetime.fromisoformat(data['date']+' '+data['time']).replace(tzinfo=recap.TZ)
    if stamp.strftime('%H:%M') >= '15:00':
        status = 'closed'
    elif stamp.date() != now.date():
        status = 'delayed'
    elif _trading(now):
        status = 'live' if -10 <= (now-stamp).total_seconds() <= 90 else 'delayed'
    elif '11:30' <= now.strftime('%H:%M') < '13:00' and data['time'] >= '11:29:00':
        status = 'lunch'
    else:
        status = 'delayed'
    return dict(data, status=status)


def mobile(server):
    url = urlsplit(server)
    if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
        return {'error':'请设置有效的 HTTPS 服务地址'}, 400
    try:
        response = requests.get(server.rstrip('/')+'/api/breadth', timeout=(4,8), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data,dict) or data.get('status') not in ('live','closed','delayed','lunch','waiting'):
            raise ValueError()
        return data
    except (requests.RequestException, ValueError):
        return {'error':'全市场行情暂时无法同步'}, 503
