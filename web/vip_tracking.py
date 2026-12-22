"""Build read-only A-share reports off the HTTP request path, in China time."""
import json
import math
import os
import re
import random
import statistics
import time
from threading import Lock
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import requests

import feeds
import research
import theme_cycle

ROOT = Path(os.getenv("GUANLAN_TRACKING_DIR", "/var/lib/guanlan-track"))
SECTORS = {
    "512480": ("半导体", "半导体|晶圆|芯片|光刻|存储器|DRAM"),
    "512880": ("证券", "券商|证券公司|证券业|投资银行"),
    "512800": ("银行", "商业银行|银行业|银行股|净息差|银行板块|银行贷款"),
    "512660": ("军工", "军工|国防|航空航天|航发|军贸"),
    "512010": ("医药", "制药|医药|创新药|药企|仿制药|新药"),
    "512170": ("医疗", "医疗|医保|医院|器械|诊疗"),
    "512690": ("酒类", "白酒|啤酒|酒业|酒企|茅台|五粮液"),
    "515030": ("新能源车", "新能源车|电动汽车|新能源汽车|充电桩|动力电池|比亚迪"),
    "515790": ("光伏", "光伏|硅料|硅片|太阳能|多晶硅"),
    "515880": ("通信", "光通信|光模块|通信设备|6G|5G|光纤|光缆"),
    "515070": ("人工智能", r"人工智能|大模型|算力|智能体|生成式AI|AI芯片|AI应用"),
    "512980": ("传媒", "游戏|影视|票房|短剧|传媒|动漫"),
    "512400": ("有色金属", "有色|铜价|铝价|电解铝|铜矿|金属期货|锂价|碳酸锂"),
    "515220": ("煤炭", "煤炭|动力煤|焦煤|煤矿|煤价"),
    "512200": ("房地产", "房地产|房贷|房企|楼市|商品房|房价|二手房"),
    "516160": ("新能源", "储能|风电|新能源|锂电|固态电池"),
    "562500": ("机器人", "机器人|具身智能|灵巧手|减速器|机械臂"),
    "516510": ("云计算", "云计算|云服务|服务器|数据中心|智算中心"),
    "516970": ("基建", "基建|基础设施|铁路建设|交通建设|水利工程"),
    "516780": ("稀土", "稀土|永磁|磁材"),
    "515230": ("软件", "软件|操作系统|网络安全|信创|数据库"),
}


def read(name):
    try:
        return json.loads((ROOT/(name+".json")).read_text("utf8"))
    except (OSError, ValueError):
        return {}


def write(name, value):
    tmp = ROOT/(name+".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",",":")), "utf8")
    tmp.replace(ROOT/(name+".json"))


def batch(jobs, workers=4):
    def get(k):
        try:
            f, *args = jobs[k]
            return k, f(*args)
        except Exception as e:
            print("unavailable",k,type(e).__name__,flush=True)
            return k,None
    with ThreadPoolExecutor(workers) as pool:
        return {k:v for k,v in pool.map(get,jobs) if v}


# Serialize the Eastmoney fallback even when batch() runs several workers.
_em_lock = Lock()
_em_session = requests.Session()
_em_session.headers.update({"User-Agent":"Mozilla/5.0"})
_em_last = 0.0


def em_get(url):
    global _em_last
    with _em_lock:
        wait = 1.5 - (time.monotonic()-_em_last)
        if wait>0:
            time.sleep(wait+random.uniform(.1,.5))
        try:
            return _em_session.get(url,timeout=(4,8))
        finally:
            _em_last = time.monotonic()


def get_json(url):
    response = (em_get(url) if ".eastmoney.com/" in url else
                requests.get(url,timeout=(4,8),headers={"User-Agent":"Mozilla/5.0"}))
    response.raise_for_status()
    return response.json()


def names(codes):
    raw=feeds._get("https://qt.gtimg.cn/q="+",".join(codes),8).decode("gb18030","replace")
    return dict(re.findall(r'v_([a-z]{2}\d{6})="[^~"]+~([^~"]+)~',raw))


def history(code, name=""):
    try:
        url=("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             f"CN_MarketData.getKLineData?symbol={code}&scale=240&ma=no&datalen=85")
        rows=([r[key] for key in ("day","open","close","high","low","volume")] for r in get_json(url))
        return dict(name=name,bars=feeds._bars(rows,hands=False),source="新浪 · 不复权")
    except (requests.RequestException,ValueError,KeyError,TypeError):
        url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param="+code+",day,,,85,qfq"
        d = get_json(url)["data"][code]
        rows = feeds._bars(d.get("qfqday") or d["day"])
        return dict(name=d["qt"][code][1],bars=rows,source="腾讯 · 前复权" if d.get("qfqday") else "腾讯 · 不复权")


def news_page(page):
    d = get_json("https://zhibo.sina.com.cn/api/zhibo/feed?zhibo_id=152&page_size=100&tag_id=9&page="+str(page))
    items = {}
    for row in d["result"]["data"]["feed"]["list"]:
        title = feeds._clean(row.get("rich_text"))
        if not title or str(row.get("is_delete"))=="1":
            continue
        match = re.match(r"【([^】]+)】",title)
        url = row.get("docurl") or ""
        if not re.match(r"^https://finance\.sina\.(?:com\.cn|cn)/",url):
            url = "https://finance.sina.com.cn/7x24/"
        items[str(row["id"])] = dict(time=row["create_time"],title=(match[1] if match else title)[:72],url=url)
    return items


def news_since(start, now):
    old = read("focus")
    items = {k:v for k,v in old.items() if v["time"][:10]>=start}
    prior = max((v["time"] for v in items.values()),default=start)
    # Backfill on first run and retry if coverage is incomplete.
    if len({v["time"][:10] for v in items.values()}) < 29:
        prior = start
    for page in range(1,76,3):
        group = batch({i:(news_page,i) for i in range(page,page+3)},2)
        for part in group.values():
            items.update(part)
        if not group or any(x["time"]<prior for part in group.values() for x in part.values()):
            break
    items = {k:v for k,v in items.items() if start<=v["time"][:10] and v["time"]<=now}
    write("focus",items)
    unique = {v["title"]:v for v in sorted(items.values(),key=lambda x:x["time"])}
    return sorted(unique.values(),key=lambda x:x["time"],reverse=True)


def sector(code, bars, calendar, shares, news, week):
    name,keywords = SECTORS[code]
    byday = {b["time"]:b for b in bars}
    if len(calendar)<12 or not all(d in byday for d in calendar):
        return None
    prices = [byday[d]["close"] for d in calendar]
    volumes = [byday[d]["volume"] for d in calendar]
    flows = []
    for a,b in zip(calendar,calendar[1:]):
        x,y = shares.get(a,{}).get(code),shares.get(b,{}).get(code)
        # Do not fill gaps or count likely unit splits as subscriptions.
        flows.append((y-x)*byday[b]["close"] if x and y and .55<y/x<1.8 else None)
    complete = [v for v in flows if v is not None]
    net = sum(complete) if complete else None
    recent = sum(flows[-5:]) if None not in flows[-5:] else None
    inflow = sum(1 for v in flows[-5:] if v is not None and v>0)
    ret = 100*(prices[-1]/prices[0]-1)
    short = 100*(prices[-1]/prices[-6]-1)
    gap = 100*(max(prices[1:])/prices[-1]-1)
    avg = statistics.mean(volumes[-15:-5])
    volume = statistics.mean(volumes[-5:])/avg if avg else None
    hits = [v for v in news if re.search(keywords,v["title"],re.I)]
    mentions = sum(v["time"][:10]>=week for v in hits)
    checks = [
        ("窗口内净申购",net is not None and net>0 and len(complete)>=len(flows)*.8),
        ("近5日净流入且至少3日增份",recent is not None and recent>0 and inflow>=3),
        ("近5日温和放量",volume is not None and 1.05<=volume<=2),
        ("距区间高点不超6%且未急涨",gap<=6 and -2<=short<=6),
        ("近7天消息升温",mentions>=2 and mentions/7>(len(hits)-mentions)/23)
    ]
    score = sum(ok for _,ok in checks)
    ready = checks[0][1] and checks[1][1] and checks[3][1] and mentions>0 and score>=4
    state = ("数据不足" if recent is None or len(complete)<len(flows)*.8 else
             "蓄势观察" if ready else "涨速偏快" if short>6 else
             "资金转弱" if recent<=0 else "等待确认")
    return dict(code="sh"+code,name=name,net=net,recent=recent,positive=inflow,coverage=len(complete),
                change=ret,short=short,volume=volume,score=score,checks=checks,state=state,
                count=len(hits),mentions=mentions,news=hits[:5],close=prices[-1],high=max(prices[1:]),
                series=[dict(time=d,close=p,flow=f) for d,p,f in zip(calendar[1:],prices[1:],flows)])


def build_sectors(now, sessions):
    first = (now.date()-timedelta(days=29)).isoformat()
    week = (now.date()-timedelta(days=6)).isoformat()
    # Share data are published after clearing. Only use completed sessions.
    days=[d for d in sessions if d<now.date().isoformat() or now.hour>=16]
    calendar=[max(d for d in days if d<first)]+[d for d in days if d>=first]
    shares={d:v for d,v in read("shares").items() if d in calendar}
    fresh=batch({d:(research._sh_shares,d) for d in calendar if d not in shares},3)
    shares.update({d:{c:v[c] for c in SECTORS if c in v} for d,v in fresh.items() if len(set(SECTORS)&v.keys())>=15})
    write("shares",shares)
    while calendar and calendar[-1] not in shares:
        calendar.pop()
    if len(calendar)<12:
        raise ValueError("Missing ETF shares")
    news=news_since(first,now.strftime(feeds.TIME))
    data=batch({c:(history,"sh"+c) for c in SECTORS})
    items=[sector(c,d["bars"],calendar,shares,news,week) for c,d in data.items()]
    items=sorted(filter(None,items),key=lambda x:(x["state"]=="蓄势观察",x["score"],x["recent"] or 0),reverse=True)
    if not items or not news:
        raise ValueError("Incomplete sector sources")
    return dict(items=items,asof=calendar[-1],start=first,days=len(calendar)-1,total=len(SECTORS),
                newsDays=len({n["time"][:10] for n in news}),newsCount=len(news))


def em_limits(day):
    date=day.replace("-","")
    data=get_json("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
                  "&dpt=wz.ztzt&Pageindex=0&pagesize=200&sort=fbt:asc&date="+date)["data"]
    if str(data["qdate"])!=date:
        raise ValueError("Limit date mismatch")
    return {feeds._symbol(x["c"]):dict(day=day,boards=int(x["lbc"]),industry=x.get("hybk",""))
            for x in data["pool"] if x.get("lbc",0)>=2 and not re.search(r"ST|退",x["n"],re.I)}


def limits(day):
    try:
        return em_limits(day)
    except (requests.RequestException, KeyError, ValueError, TypeError):
        date=day.replace("-","")
        url=("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool?page=1&limit=100"
             "&field=code,name,high_days,last_time,first_time,limit_up_type,reason_type,order_volume,limit_up_days"
             "&filter=HS,GEM2STAR&date="+date)
        data=get_json(url)["data"]
        if str(data["date"]).replace("-","")!=date:
            raise ValueError("Limit date mismatch")
        found={}
        for row in data["info"]:
            match=re.fullmatch(r"(\d+)天(\d+)板",row.get("high_days") or "")
            if match and match[1]==match[2] and int(match[1])>=2 and not re.search(r"ST|退",row["name"],re.I):
                found[feeds._symbol(row["code"])]=dict(day=day,boards=int(match[1]),industry="")
        return found


def rising(day):
    r=requests.get("https://data.10jqka.com.cn/rank/lxsz/",headers={"User-Agent":"Mozilla/5.0"},timeout=(4,8))
    html=r.content.decode("gbk","ignore")
    if day not in html:
        return {}
    return {feeds._symbol(c):{} for c in re.findall(r'code="hs_(\d{6})"',html)[:50]}


def movers():
    url=("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
         "Market_Center.getHQNodeData?page=1&num=100&sort=changepercent&asc=0&node=hs_a&symbol=&_s_r_a=init")
    return {x["symbol"]:{} for x in get_json(url) if re.fullmatch(r"(sh|sz)\d{6}",x["symbol"])
            and not re.search("ST|退",x["name"],re.I)}


def main_flow(code):
    # Use Sina's R0 order bucket as a large-trade proxy, never the all-order netamount.
    url=("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
         f"MoneyFlow.ssl_qsfx_zjlrqs?daima={code}&page=1&num=20&sort=opendate&asc=0")
    try:
        rows=get_json(url)
        flow={r["opendate"]:float(r["r0_net"]) for r in rows if feeds._num(r.get("r0_net")) is not None}
        if len(flow)>=10:
            return dict(flow,source="新浪 R0")
    except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError):
        pass
    return em_flow(code)


def em_flow(code):
    market="1" if code.startswith("sh") else "0"
    d=get_json("https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=30&klt=101&secid="+market+"."+code[2:]+
               "&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63")["data"]
    if d["code"]!=code[2:]:
        return {}
    values=[line.split(",") for line in d["klines"]]
    return dict({x[0]:float(x[1]) for x in values if math.isfinite(float(x[1]))},source="东方财富")


def run_length(bars,calendar):
    run=0
    for a,b,d1,d2 in zip(reversed(bars[:-1]),reversed(bars),reversed(calendar[:-1]),reversed(calendar)):
        if a["time"]!=d1 or b["time"]!=d2 or b["close"]<=a["close"]:
            break
        run+=1
    return run


def weighted(bars, weights):
    total=sum(weights)
    return sum((b["high"]+b["low"]+b["close"])/3*w for b,w in zip(bars,weights))/total if total else None


def analyze(bars,flow):
    tail=bars[-10:]
    typical=weighted(tail,[b["volume"] for b in tail])
    weights=[max(0,flow.get(b["time"],0)) for b in tail]
    n=sum(w>0 for w in weights)
    available=sum(b["time"] in flow for b in tail)
    cost=weighted(tail,weights) if n>=2 and available==10 else None
    # When capital-flow coverage is insufficient show a separate volume proxy.
    excess=[]
    for i in range(len(bars)-10,len(bars)):
        b=bars[i]
        avg=statistics.mean(d["volume"] for d in bars[i-5:i])
        excess.append(max(0,b["volume"]-avg) if b["close"]>max(b["open"],bars[i-1]["close"]) else 0)
    expanded=sum(v>0 for v in excess)
    proxy=weighted(tail,excess) if expanded>=2 else None
    atr=statistics.mean(max(b["high"],a["close"])-min(b["low"],a["close"]) for a,b in zip(bars[-15:-1],bars[-14:]))
    last=bars[-1]
    price=last["close"]
    prior=max(b["high"] for b in bars[-21:-1])
    ma5=statistics.mean(b["close"] for b in bars[-5:])
    breakout=price>prior
    anchor=prior if breakout else ma5
    low=max(.01,anchor-.25*atr)
    high=min(price,anchor+.25*atr)
    invalid=max(.01,anchor-atr)
    stop=last["high"]==last["low"] or price<anchor or atr<=0 or low>=high or price<=0
    return dict(proxy=proxy,expanded=expanded,cost=cost,flowDays=n,available=available,typical=typical,atr=atr,
                entry=None if stop else [low,high],invalid=invalid,anchor=anchor,
                basis="前20日高点" if breakout else "5日均线",
                target=[price+atr,price+2*atr] if atr>0 else None,prior=prior,
                risk="一字行情，等待换手" if last["high"]==last["low"] else
                     "未站稳支撑，暂不触发" if stop else
                     "偏离均线，谨防急跌" if price>ma5*1.1 else "等待缩量回踩并企稳")


def build_hot(now,sessions):
    day=sessions[-1]
    dates=sessions[-5:]
    pools={d:v for d,v in read("pools").items() if d in dates}
    pools.update(batch({d:(limits,d) for d in dates if d not in pools or d==day},2))
    write("pools",pools)
    board={}
    for d in sorted(pools):
        board.update(pools[d])
    ranked=batch({"rising":(rising,day),"movers":(movers,)})
    # Retain triggered stocks for five exchange sessions even after a reversal.
    prior=read("hot")
    trail={k:v for k,v in read("signals").items() if v["signal"] in dates}
    for x in prior.get("items",[]):
        if x["signal"] in dates:
            trail[x["code"]]=dict(signal=x["signal"],name=x["name"])
    codes=list(dict.fromkeys([*board,*trail,*ranked.get("rising",{}),*ranked.get("movers",{})]))
    labels={k:v["name"] for k,v in trail.items()}
    for part in batch({i:(names,codes[i:i+50]) for i in range(0,len(codes),50)},2).values():
        labels.update(part)
    quotes=batch({c:(history,c,labels.get(c,"")) for c in codes},3)
    items=[]
    for code,d in quotes.items():
        bars=d["bars"]
        if not d["name"] or len(bars)<21 or bars[-1]["time"]!=day or re.search(r"ST|退",d["name"],re.I):
            continue
        run=run_length(bars,sessions)
        event=board.get(code,{})
        previous=trail.get(code,{})
        if run<3 and not event and not previous:
            continue
        price=bars[-1]["close"]
        signal=max(event.get("day",""),previous.get("signal",""),day if run>=3 else "")
        items.append(dict(code=code,name=d["name"],source=d["source"],signal=signal,run=run,
                          boards=event.get("boards",0),boardDay=event.get("day"),
                          industry=event.get("industry",""),price=price,
                          change=100*(price/bars[-2]["close"]-1),
                          gain=100*(price/bars[-6]["close"]-1),series=bars[-20:]))
    if not any(d["name"] for d in quotes.values()) or (not items and not ranked and not pools):
        raise ValueError("Missing market candidates")
    items.sort(key=lambda x:(x["signal"]==day,x["boardDay"]==day,x["boards"] if x["boardDay"]==day else x["run"],x["gain"]),reverse=True)
    for x in items:
        trail[x["code"]]=dict(signal=x["signal"],name=x["name"])
    write("signals",trail)
    flows=read("large") if prior.get("final") else {}
    missing=[x["code"] for x in items if day not in flows.get(x["code"],{}) or day==now.date().isoformat() and now.hour<16]
    # Limit burst traffic and keep the volume-based comparison separate.
    for i in range(0,len(missing),4):
        part=batch({c:(main_flow,c) for c in missing[i:i+4]},2)
        if not part:
            break
        flows.update(part)
        time.sleep(.4)
    write("large",{x["code"]:flows[x["code"]] for x in items if x["code"] in flows})
    for x in items:
        flow=flows.get(x["code"],{})
        x.update(analyze(quotes[x["code"]]["bars"],flow))
        if x["cost"] is not None:
            x["source"]+=" · 资金代理 "+flow["source"]
    return dict(asof=day,items=items,checked=len(quotes),candidates=len(codes),
                poolDays=len(pools),boardToday=day in pools,ranked=list(ranked))


def refresh():
    ROOT.mkdir(parents=True,exist_ok=True)
    now=datetime.now(feeds.CN)
    sessions=[b["time"] for b in history("sh000300")["bars"] if b["time"]<=now.date().isoformat()]
    if len(sessions)<35 or (now.date()-datetime.fromisoformat(sessions[-1]).date()).days>15:
        raise ValueError("Market dates unavailable")
    for name,func in (("sectors",build_sectors),("hot",build_hot)):
        try:
            old=read(name)
            if name=="sectors" and time.time()-old.get("ts",0)<3000 and old.get("start")==str(now.date()-timedelta(days=29)):
                continue
            if (name=="hot" and old.get("asof")==sessions[-1] and old.get("final")
                    and old.get("poolDays")==5 and all(x.get("available")==10 for x in old["items"])
                    and len(old.get("ranked",[]))==2 and old.get("checked")==old.get("candidates")):
                if not old.get("themes",{}).get("coverage") or old["themes"]["indexed"]<len(old["themes"]["groups"]):
                    theme_cycle.enrich(old,sessions,read,write)
                    old['ts']=time.time()
                old["verified"]=time.time()
                write(name,old)
                continue
            d=func(now,sessions)
            if name=="hot" and old.get("asof")==d["asof"] and d["checked"]<d["candidates"]*.6:
                raise ValueError("Insufficient quote coverage")
            if d["asof"]<old.get("asof",""):
                continue
            d.update(ts=time.time(),updated=now.strftime(feeds.TIME),
                     final=d["asof"]<now.date().isoformat() or now.hour>=16,
                     verified=time.time())
            if name=="hot":
                try:
                    theme_cycle.enrich(d,sessions,read,write)
                except Exception as exc:
                    print("theme data unavailable",type(exc).__name__,flush=True)
                if old.get("asof")==d["asof"] and old.get("final") and old.get("themes",{}).get("coverage") and not d.get("themes",{}).get("coverage"):
                    raise ValueError("Incomplete concept coverage")
            write(name,d)
            print(name,d["asof"],len(d["items"]),flush=True)
        except Exception as err:
            print("retaining previous snapshot",name,type(err).__name__,str(err)[:100],flush=True)


if __name__=="__main__":
    refresh()
