"""Short-term theme review. Only the VIP worker contacts the public data sources."""
from collections import defaultdict
from datetime import datetime
import html
import json
import math
import re
import statistics
import time

import requests


def memberships(http, code):
    number = code[2:]
    res = http.get(f"https://basic.10jqka.com.cn/{number}/concept.html", timeout=(3, 6))
    res.raise_for_status()
    page = res.content.decode("gb18030", "ignore")
    if not re.search(r"<title>[^<]*"+number, page):
        raise ValueError("unexpected F10 page")
    tags = {}
    for cid, label in re.findall(r'<td\s+class="gnName"[^>]*\bclid="(\d{6})"[^>]*>\s*([^<]{1,100})</td>',page):
        label = html.unescape(label).strip()
        if 1 < len(label) <= 24 and not re.search(r"融资融券|[沪深]股通|转融|标普|富时|MSCI|同花顺|纳入|指数成份|专精特新|预增|扭亏|回购|增持|次新股|高股息|破净|摘帽|送转|重仓|股权转让|国企改革|央企改革|^中字头",label):
            tags[cid] = label
    return tags


def daily_reasons(http, day):
    url = f"https://zx.10jqka.com.cn/event/api/getharden/date/{day}/orderby/date/orderway/desc/charset/GBK/"
    res = http.get(url, timeout=(3, 6))
    res.raise_for_status()
    return {str(row["code"]):row["reason"][:160] for row in res.json()["data"]
            if row.get("date")==day and isinstance(row.get("reason"), str) and row["reason"]}


def index_bars(http, cid, day):
    url = f"https://d.10jqka.com.cn/v4/line/bk_{cid}/01/last.js"
    res = http.get(url, headers={"Referer":"https://q.10jqka.com.cn/"}, timeout=(3, 6))
    res.raise_for_status()
    text = res.content.decode("gb18030", "ignore")
    if not text.startswith("quotebridge_v4_line_bk_"+cid+"_01_last("):
        raise ValueError("unexpected series")
    raw = json.loads(text[text.index("(")+1:text.rindex(")")])
    rows = {}
    for part in raw["data"].strip(";").split(";"):
        values = part.split(",")
        date = datetime.strptime(values[0], "%Y%m%d").date().isoformat()
        close, volume = float(values[4]), float(values[5])
        if not (math.isfinite(close) and math.isfinite(volume) and close>0 and volume>=0):
            raise ValueError("bad quote")
        if date<=day:
            rows[date] = (close, volume)
    return [[d,*rows[d]] for d in sorted(rows)[-140:]]


def update_sources(items, days, read, write, final):
    day = days[-1]
    cache = read("theme-tags")
    reasons = {d:r for d,r in read("theme-reasons").items() if d in days[-5:]}
    with requests.Session() as http:
        http.headers["User-Agent"] = "Mozilla/5.0"
        for d in days[-5:]:
            if d in reasons and (d!=day or reasons[d].get("final")):
                continue
            try:
                rows = daily_reasons(http, d)
                if rows:
                    reasons[d] = dict(rows=rows, final=d<day or final)
            except (KeyError, TypeError, AttributeError, ValueError, requests.RequestException):
                pass
            time.sleep(.45)
        write("theme-reasons", reasons)
        failures = 0
        for i,x in enumerate(items):
            code = x["code"]
            prev = cache.get(code,{})
            if prev.get("date") in days[-5:] and prev.get("name")==x["name"]:
                continue
            try:
                tags = memberships(http, code)
                if tags:
                    cache[code] = dict(date=day, name=x["name"], tags=tags)
                    failures = 0
                else:
                    failures += 1
            except (ValueError, requests.RequestException):
                failures += 1
            if failures>=5:
                break
            if i%20==19:
                write("theme-tags", cache)
            time.sleep(.55)
    cache = {c:v for c,v in cache.items() if v["date"] in days[-20:]}
    write("theme-tags", cache)
    return cache, reasons


def pct(new, old):
    return 100*(new/old-1)


def quantile(values, q):
    values = sorted(values)
    x = q*(len(values)-1)
    i = int(x)
    return values[i]+(x-i)*(values[math.ceil(x)]-values[i])


def phase(rows):
    """Index only. Every observation, including historical labels, uses its own past."""
    p = [r[1] for r in rows]
    vol = [r[2] for r in rows]
    def draw(i):
        return 100*(1-p[i]/max(p[i-9:i+1]))
    # Compare a rolling ten-close drawdown with prior observations only.
    history = [draw(i) for i in range(max(9,len(p)-121),len(p)-1)]
    shallow, deep = (quantile(history,q) for q in (.85,.95))
    top = max(p[-10:])
    band = [round(top*(1-v/100),2) for v in (deep,shallow)] if deep>shallow>0 else None
    def heat(i):
        change = pct(p[i],p[i-1])
        gain = pct(p[i],p[i-5])
        v = vol[i]/(statistics.mean(vol[i-5:i]) or 1)
        level = (p[i]-min(p[i-19:i+1]))/(max(p[i-19:i+1])-min(p[i-19:i+1]) or 1)
        clamp = lambda x:max(0,min(1,x))
        return round(35*level+30*clamp(.5+gain/12)+20*clamp(.5+change/5)
                     +15*clamp(.5+(v-1)*(1 if change>0 else -1)))
    h = [heat(i) for i in range(len(p)-6,len(p))]
    now, prev, peak = h[-1],h[-2],max(h[:-1])
    move, gain, dd = pct(p[-1],p[-2]),pct(p[-1],p[-6]),draw(len(p)-1)
    if band and dd>=shallow and now<=25 and move<=0:
        stage,why = '情绪冰点','回撤达到历史深跌区，热度不高于 25，抛压尚未消退'
    elif peak>=68 and now<=peak-18 and move>0 and now>=prev+8:
        stage,why = '分歧修复','高热回落后指数转涨，热度较前日回升至少 8 分'
    elif peak>=70 and now>=45 and (move<0 or now<=peak-12):
        stage,why = '高位分歧','近五日曾达 70 分，现处高位回落或涨势分化'
    elif now<45 and gain<0 and move<=0 and (dd>=shallow*.6 or peak>=60):
        stage,why = '退潮扩散','指数近五日走弱且当日未收复，热度低于 45'
    elif min(h[:-1])<=25 and move>0 and now>=prev+8 and now<65:
        stage,why = '混沌试错','低热度后初步反弹，持续性还需验证'
    elif now>=85 and move>0 and prev>=68:
        stage,why = '高潮一致','连续处于强势区，当日热度达到 85 分以上'
    elif now>=72 and now>=prev+6 and move>0:
        stage,why = '加速','指数上涨，热度达到 72 且较前日增加至少 6 分'
    elif now>=52 and prev<52 and move>0:
        stage,why = '启动','当日上涨，热度从 52 分下方向上突破'
    elif now>=52 and gain>0:
        stage,why = '持续发酵','五日涨幅为正，热度保持在 52 分以上'
    elif 30<=now<52 and abs(gain)<2 and now>=prev:
        stage,why = '潜伏酝酿','五日窄幅震荡，热度走平或回升'
    else:
        stage,why = '混沌试错','趋势和热度没有形成同向确认'
    return dict(stage=stage,why=why,heat=now,close=p[-1],move=round(move,2),gain=round(gain,2),
                dd=round(dd,2),top=top,n=len(history),band=band)


def analyze_index(rows, days, breadth, leader_ok, confirmed):
    if len(rows)<73 or [r[0] for r in rows[-20:]]!=days[-20:]:
        return None
    states = [phase(rows[:len(rows)-i]) for i in range(4,-1,-1)]
    curr = states[-1]
    curr['history'] = [[d,x['stage'],x['heat']] for d,x in zip(days[-5:],states)]
    curr['line'] = [x[1] for x in rows[-20:]]
    # Freeze the most recent stress day's thresholds through a potential reversal.
    touch = next((i for i in (3,2,1) if states[i]['stage']=='情绪冰点'),None)
    ref = states[touch] if touch is not None else curr
    band = ref['band']
    if not band:
        return curr
    low,high = band
    price = curr['close']
    invalid = price<low or (touch is not None and any(s['close']<low for s in states[touch:]))
    checks = [touch is not None,touch is not None and price>high and curr['move']>0,breadth>50,leader_ok]
    status = ('跌破下沿，情景失效' if invalid else
              '盘中或覆盖不足，待确认' if not confirmed else
              '修复确认 · 轻仓试错观察' if all(checks) else
              '冰点后等待修复' if touch is not None else
              '进入观察区，等待止跌' if price<=high else '未到观察区')
    curr['ice'] = dict(band=band,anchor=ref['top'],samples=ref['n'],date=days[-5:][touch] if touch is not None else days[-1],
                       distance=round(max(0,-pct(high,price)),2),checks=checks,status=status,
                       ready=all(checks) and confirmed and not invalid,invalid=invalid)
    return curr


def leader_scenario(stock, cycle, days):
    """Conditional change using a common 20-session window, never a target order."""
    ice = cycle.get("ice")
    bars = stock["series"]
    if (not ice or ice["invalid"] or ice["checks"][0] or not ice["distance"]
            or [b["time"] for b in bars]!=days[-20:]):
        return None
    def returns(p):
        return [pct(b,a) for a,b in zip(p,p[1:])]
    market = returns(cycle["line"])
    stock_returns = returns([b["close"] for b in bars])
    if min(statistics.stdev(market),statistics.stdev(stock_returns))<.1:
        return None
    corr = statistics.correlation(market,stock_returns)
    beta = statistics.covariance(market,stock_returns)/statistics.variance(market)
    if corr<.5 or not .2<=beta<=3:
        return None
    prices = [round(stock["price"]*(1+beta*(v/cycle["close"]-1)),2) for v in ice["band"]]
    if prices[0]<=0 or prices[0]>=prices[1]:
        return None
    return dict(zone=prices,beta=round(beta,2),correlation=round(corr,2))


def matches(name, reason):
    key = re.split(r"[（(]",name)[0].removesuffix("概念")
    if key=="海南自贸区":
        return "海南自贸" in reason
    return len(key)>=2 and key.lower() in reason.lower()


def candidates(items, days, cache, reasons):
    day = days[-1]
    groups = {}
    for x in items:
        code = x["code"]
        record = cache.get(code,{})
        tags = record.get("tags",{}) if record.get("name")==x["name"] and record.get("date") in days[-20:] else {}
        x["concepts"] = list(tags.values())
        seen = [(d,reasons[d]['rows'][code[2:]]) for d in reversed(days[-5:])
                if code[2:] in reasons.get(d,{}).get('rows',{})]
        x["triggerReason"] = list(seen[0]) if seen else None
        for cid,name in tags.items():
            g = groups.setdefault(cid,dict(id=cid,name=name,members=[],related=[],hits=0))
            if any(matches(name,r) for _,r in seen):
                g['related'].append(code)
            if seen and seen[0][0]==day and matches(name,seen[0][1]):
                g['hits']+=1
            g["members"].append(x)
    for g in groups.values():
        members = g["members"]
        g["active"] = sum(x["signal"]==day for x in members)
        g["boards"] = sum(x["boardDay"]==day for x in members)
        g["breadth"] = 100*sum(x["change"]>0 for x in members)/len(members)
        g["base"] = (min(20,g["active"]*3)+min(15,g["boards"]*5)
                     +min(25,7*g['hits']+3*len(g["related"]))+.1*g["breadth"])
    return sorted((g for g in groups.values() if len(g["members"])>=2),
                  key=lambda g:(-g["base"],-len(g["members"]),g["id"]))


def enrich(data, days, read, write):
    items,day = data['items'],data['asof']
    if not items or not days or days[-1]!=day:
        return
    cache,reasons = update_sources(items,days,read,write,data['final'])
    groups = candidates(items,days,cache,reasons)
    quotes = {k:v for k,v in read("theme-indices").items() if v.get("day")==day}
    with requests.Session() as http:
        http.headers["User-Agent"] = "Mozilla/5.0"
        # Refresh the strongest concepts first. Bound additional network work per run.
        deadline = time.monotonic() + (180 if data["final"] else 55)
        failed = 0
        for g in groups:
            if failed>=5 or time.monotonic()>deadline:
                break
            cid = g["id"]
            if quotes.get(cid,{}).get('final'):
                continue
            try:
                rows = index_bars(http,cid,day)
                if rows and rows[-1][0]==day:
                    quotes[cid] = dict(day=day,rows=rows,final=data['final'])
                    failed = 0
            except (ValueError, KeyError, TypeError, IndexError, requests.RequestException):
                failed += 1
            time.sleep(.55)
    write('theme-indices',quotes)
    mapped = sum(bool(x["concepts"]) for x in items)
    coverage = (mapped>=.7*len(items) and data['checked']>=.7*data['candidates'] and data['boardToday']
                and day in reasons and len(reasons)>=3)
    for g in groups:
        def strength(x):
            return (min(30,x['boards']*10) if x['boardDay']==day else 0) + (
                20*(x['code'] in g['related'])+min(20,x['run']*4)
                +max(0,min(20,x['gain']))+max(0,min(10,x['change'])))
        members = sorted(g.pop('members'),key=lambda x:(-strength(x),x["code"]))
        g['codes'] = [x["code"] for x in members]
        # A past high-flyer which is falling today cannot confirm a recovery.
        leaders = [x for x in members if x['signal']==day and x['change']>0 and x['gain']>0
                   and (x['code'] in g['related'] or x['run']>=3 or x['boardDay']==day)][:2]
        g['leaders'] = [x["code"] for x in leaders]
        leader_ok = any(x['entry'] and x['price']>=x['anchor'] and x['series'][-1]['high']>x['series'][-1]['low'] for x in leaders)
        quote = quotes.get(g['id'],{})
        cycle = analyze_index(quote.get("rows",[]),days,g['breadth'],leader_ok,
                              coverage and len(members)>=3 and data['final']) if quote.get('final')==data['final'] else None
        g["cycle"] = cycle
        if cycle and coverage and data["final"] and len(members)>=3:
            g["scenarios"] = {x["code"]:leader_scenario(x,cycle,days) for x in leaders}
        base = g.pop("base")
        g["score"] = round(base+.3*cycle["heat"]) if cycle else None
        g['breadth'] = round(g['breadth'],1)
    groups.sort(key=lambda g:-(g['score'] if g['score'] is not None else -1))
    main = []
    for g in groups:
        if (coverage and g["cycle"] and g['score']>=55 and g['active']>=3 and g["leaders"]
                and (g['hits']>=1 or len(g['related'])>=2)
                and g['cycle']['stage'] not in ('退潮扩散','情绪冰点','潜伏酝酿','混沌试错')):
            if all(len(set(g['codes'])&set(m['codes']))<.75*min(len(g['codes']),len(m['codes'])) for m in main):
                main.append(g)
                if len(main)==3:
                    break
    data['themes'] = dict(groups=groups,main=[g['id'] for g in main],mapped=mapped,days=len(reasons),
                          coverage=coverage,indexed=sum(bool(g['cycle']) for g in groups))
