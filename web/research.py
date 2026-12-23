"""Weekly indicators and ETF shares. Run python research.py --backfill for older ETF data."""
from __future__ import annotations

import csv
import io
import json
import math
import os
import random
import re
import statistics
import threading
import time
import zipfile
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
import bond_import
import bond_site


DATA = Path(__file__).resolve().parent / "data"
CST = timezone(timedelta(hours=8))
TOP = {"510300": "华泰柏瑞", "510310": "易方达", "159919": "嘉实", "510330": "华夏"}
GROUPS = {"000300": "沪深300", "000016": "上证50", "000852": "中证1000",
          "000688": "科创50", "399006": "创业板指"}
SSE = "https://query.sse.com.cn/commonQuery.do"
_fund_lock = threading.Lock()
_week_lock = threading.Lock()


def _today():
    return datetime.now(CST).date()


def _iso(ymd):
    return datetime.strptime(ymd, "%Y%m%d").date().isoformat()


def _number(value, positive=False):
    number = float(value)
    if not math.isfinite(number) or (positive and number <= 0):
        raise ValueError("请检查数值及单位")
    return number


def _read(key):
    try:
        path = DATA / "cache" / f"research-{key}.json"
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _save(key, data):
    path = DATA / "cache" / f"research-{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")), "utf-8")
    os.replace(tmp, path)


_margin_lock = threading.Lock()
_em_lock = threading.Lock()
_em_session = requests.Session()
_em_last = 0.0


def em_get(url, **kwargs):
    """Keep Eastmoney requests serial across research feeds."""
    global _em_last
    with _em_lock:
        wait = 1.5 - (time.monotonic() - _em_last)
        if wait > 0:
            time.sleep(wait + random.uniform(.1, .5))
        try:
            return _em_session.get(url, **kwargs)
        finally:
            _em_last = time.monotonic()


def _margin_page(page):
    raw = _fetch("https://datacenter-web.eastmoney.com/api/data/v1/get",
                 "https://data.eastmoney.com/rzrq/zhtjday.html",
                 reportName="RPTA_WEB_MARGIN_DAILYTRADE", pageNumber=page, pageSize=500,
                 columns="STATISTICS_DATE,FIN_BALANCE,LOAN_BALANCE,AVG_GUARANTEE_RATIO",
                 sortColumns="STATISTICS_DATE", sortTypes="-1", source="WEB", client="WEB").json()
    result = raw["result"]
    rows = {}
    for item in result["data"]:
        day = date.fromisoformat(item["STATISTICS_DATE"][:10]).isoformat()
        if day > _today().isoformat():
            continue
        values = []
        for key in ("FIN_BALANCE", "LOAN_BALANCE", "AVG_GUARANTEE_RATIO"):
            try:
                value = _number(item.get(key))
                values.append(value if value >= 0 else None)
            except (ValueError, TypeError):
                values.append(None)
        if any(v is not None for v in values):
            rows[day] = values
    if not rows:
        raise ValueError("Empty margin report")
    return rows, int(result["pages"])


def margin(older=False):
    # Serve the recent 500 sessions first. Keep every successfully verified page.
    with _margin_lock:
        cache = _read("margin")
        points = cache.setdefault("points", {})
        warning = ""
        try:
            if time.time() - cache.get("updated", 0) > 1800:
                incoming, pages = _margin_page(1)
                if points and min(incoming) > max(points):
                    cache["next"] = 2
                if not cache.get("complete"):
                    cache.update(pages=pages, complete=pages == 1)
                points.update(incoming)
                cache["updated"] = time.time()
                _save("margin", cache)
            if older and not cache.get("complete"):
                for page in range(cache.get("next", 2), min(25, cache["pages"]+1)):
                    incoming, pages = _margin_page(page)
                    points.update(incoming)
                    cache.update(next=page+1, pages=pages, complete=page >= pages)
                    _save("margin", cache)
                    if cache["complete"]:
                        break
        except (requests.RequestException, ValueError, TypeError, KeyError, OSError):
            warning = "两融数据更新失败，显示最近保存的记录。" if points else "暂未取得两融数据，请稍后刷新。"
        return dict(points=[dict(date=d, finance=v[0], lending=v[1], guarantee=v[2])
                            for d, v in sorted(points.items())],
                    errors=[warning] if warning else [], more=not warning and not cache.get("complete"))


def _fetch(url, referer=None, **params):
    get = em_get if ".eastmoney.com/" in url else requests.get
    headers = {"User-Agent": "Mozilla/5.0", "Referer": referer or url}
    try:
        response = get(url, headers=headers, params=params, timeout=(3, 5))
    except (requests.Timeout, requests.ConnectionError):
        response = get(url, headers=headers, params=params, timeout=(3, 5))
    response.raise_for_status()
    return response


def _jobs(entries, timeout=8, workers=10):
    pool = ThreadPoolExecutor(max_workers=workers)
    jobs = {name: pool.submit(fn, *args) for name, (fn, *args) in entries.items()}
    wait(jobs.values(), timeout=timeout)
    pool.shutdown(wait=False, cancel_futures=True)
    return {name: job.result() for name, job in jobs.items()
            if job.done() and not job.cancelled() and not job.exception() and job.result()}


def _load_csv(file, allowed, convert, errors):
    """All-or-nothing parsing. A series from a file replaces that entire public series."""
    path = DATA / file
    if not path.exists():
        return {}
    rows = defaultdict(dict)
    line = 1
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            for line, row in enumerate(csv.DictReader(f), 2):
                key = "ratio" if file == "ratio.csv" else row["id"].strip()
                day = date.fromisoformat(row["date"]).isoformat()
                if key not in allowed or day in rows[key]:
                    raise ValueError("未知指标或日期重复")
                rows[key][day] = convert(day, row)
        if not rows:
            raise ValueError("无记录")
        return {k: [v[d] for d in sorted(v)] for k, v in rows.items()}
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, OSError, csv.Error):
        errors.append(f"{file} 第 {line} 行格式错误，已忽略整份文件")
        return {}


def _tencent(code, period="day", count=90):
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    data = _fetch(url, param=f"{code},{period},,,{count},").json()["data"][code]
    return {row[0]: _number(row[2], True) for row in data[period]}


def _etf_list():
    # Two dated NAV columns. Restrict to plain domestic trackers, excluding enhanced/thematic funds.
    html = _fetch("https://fund.eastmoney.com/ETFN_jzzzl.html").content.decode("gbk", "replace")
    days = re.findall(r"<nobr>(\d{4}-\d\d-\d\d)</nobr>", html)[:2]
    if len(days) != 2:
        raise ValueError("缺少净值日期")
    groups = {key: [] for key in GROUPS}
    nav = {day: {} for day in days}
    for code, html_row in re.findall(r'id="tr(\d{6})">(.*?)</tr>', html, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", html_row, re.S)
        if len(cells) < 8:
            continue
        name = re.sub("<[^>]+>", "", cells[4])
        for key, label in GROUPS.items():
            if not re.match(label.replace("创业板指", "创业板指?") + "ETF", name):
                continue
            groups[key].append(code)
            for day, idx in zip(days, (5, 7)):
                value = re.sub("<[^>]+>", "", cells[idx]).strip()
                if re.fullmatch(r"\d+\.?\d*", value) and float(value) > 0:
                    nav[day][code] = float(value)
    if not all(groups.values()) or not TOP.keys() <= set(groups["000300"]):
        raise ValueError("基金清单不完整")
    return {k: sorted(set(v)) for k, v in groups.items()}, nav


def _nav_history(code):
    url = "https://fund.eastmoney.com/F10/F10DataApi.aspx"
    text = _fetch(url, type="lsjz", code=code, page=1, per=49).content.decode("utf-8")
    return {d: _number(v, True) for d, v in re.findall(
        r"<tr><td>(\d{4}-\d\d-\d\d)</td><td[^>]*>([\d.]+)</td>", text)}


def _sh_shares(day):
    def request():
        return _fetch(SSE, "https://www.sse.com.cn/", sqlId="COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
                      isPagination="false", STAT_DATE=day).json()["result"]
    try:
        rows = request()
    except (ValueError, KeyError):
        rows = request()
    # SSE reports ten thousand units.
    return {r["SEC_CODE"]: _number(r["TOT_VOL"]) / 1e4 for r in rows if r["STAT_DATE"] == day}


def _sz_shares(start, end):
    body = _fetch("https://www.szse.cn/api/report/ShowReport", "https://www.szse.cn/",
                  SHOWTYPE="xlsx", CATALOGID="scsj_fund_jjgm", tab1PAGENO=1,
                  jjlb="ETF", txtStart=start, txtEnd=end).content
    # SZSE XLSX uses individual units, unlike its web table, and stores text inline.
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    if "基金规模(份)" not in xml[:1500]:
        raise ValueError("深交所份额单位有变化")
    output = defaultdict(dict)
    for row in re.findall(r"<row\b[^>]*>(.*?)</row>", xml, re.S)[1:]:
        day, code, _, value = re.findall(r"<t\b[^>]*>([^<]*)</t>", row)
        output[day][code.strip()] = _number(value.replace(",", "")) / 1e8
    return dict(output)


def _cap_latest():
    fields = _fetch("https://qt.gtimg.cn/q=sh000300").content.decode("gbk", "replace").split("~")
    if fields[2] != "000300" or fields[30][8:14] < "150000":
        return {}
    return {_iso(fields[30][:8]): _number(fields[44], True)}


def _cap_month(month):
    rows = _fetch(SSE, "https://www.sse.com.cn/", sqlId="COMMON_SSE_ZQZS_M_CSI300_INDEX_C",
                  isPagination="false", MDATE=month).json()["result"]
    return {_iso(r["MDATE"]): _number(r["CPT_NGT"], True) for r in rows if r["MDATE"].startswith(month)}


def _ratio(day, cap, amounts):
    etfs = [dict(code=code, name=name, aum=round(_number(amounts[code], True), 4))
            for code, name in TOP.items()]
    cap = _number(cap, True)
    return dict(date=day, cap=cap, etfs=etfs, value=round(100 * sum(e["aum"] for e in etfs) / cap, 6))


FUND_START = "2010-01-01"
# A reused ticker must not be counted against the new benchmark before conversion.
_TRACKER_START = {"510190": "2023-02-23", "159908": "2018-12-10", "510680": "2015-12-15"}


def _fund_calendar(prior, incoming):
    return sorted(d for d in set(prior).union(incoming) if d >= FUND_START)


def _archive_baskets(raw, through):
    """Reconstruct a historical cohort once, without dropping names on missing-data days."""
    first = {}
    for day in sorted(raw["shares"]):
        for code, value in raw["shares"][day].items():
            if value and day >= _TRACKER_START.get(code, FUND_START):
                first.setdefault(code, day)
    snapshots = {}
    for day in sorted(set(first.values())):
        if day <= through:
            snapshots[day] = {k: [c for c in codes if first.get(c, "9999-12-31") <= day]
                              for k, codes in raw["groups"].items()}
    snapshots.update({d: g for d, g in raw.get("baskets", {}).items() if d > through})
    raw["baskets"] = snapshots


def _aggregate(raw):
    """Do not interpolate missing days, or charge several trading days of flows to one day."""
    shares, nav, caps = raw["shares"], raw["nav"], raw["caps"]
    days = _fund_calendar(raw["calendar"], ())
    result = {k: [] for k in GROUPS}
    ratios = []
    # Keep past series available when the tracker list gains a newly listed fund.
    snapshots = raw.get("baskets", {})
    changes = sorted(snapshots)
    for i, day in enumerate(days):
        s = shares.get(day, {})
        v = nav.get(day, {})
        if day in caps and all(s.get(c) and v.get(c) for c in TOP):
            ratios.append(_ratio(day, caps[day], {c: s[c] * v[c] for c in TOP}))
        if not i or (date.fromisoformat(day) - date.fromisoformat(days[i - 1])).days > 14:
            continue
        prev = shares.get(days[i - 1], {})
        pos = bisect_right(changes, day)
        groups = snapshots[changes[pos - 1]] if pos else ({} if changes else raw["groups"])
        for key, codes in groups.items():
            if not codes or any(c not in s or c not in prev for c in codes):
                continue
            changed = [c for c in codes if s[c] != prev[c]]
            if any(not v.get(c) for c in changed):
                continue
            flow = sum((s[c] - prev[c]) * v[c] for c in changed)
            row = dict(date=day, shares=round(sum(s[c] for c in codes), 6),
                       flow=round(flow, 6), count=len(codes))
            if any(start <= day <= finish for start, finish in raw.get("partial", {}).get(key, [])):
                row["partial"] = True
            result[key].append(row)
    return result, ratios


def _fund_raw(errors, backfill=False):
    with _fund_lock:
        raw = _read("funds")
        if not backfill and time.time() - raw.get("fetched", 0) < 900:
            errors.extend(raw.get("errors", []))
            return raw
        now = _today()
        start = now - timedelta(days=15)
        # Keep a short overlap with the local archive. Large XLSX responses
        # frequently time out even when only one new day is needed.
        if not backfill:
            known = next((d for d in reversed(raw.get("calendar", [])[-12:])
                          if raw.get("shares", {}).get(d, {}).get("159919")), None)
            if known:
                start = max(start, min(now - timedelta(days=4), date.fromisoformat(known)))
        dates = [(now - timedelta(days=i)) for i in range(10)]
        recent = [d.isoformat() for d in dates if d.weekday() < 5][:3]
        recent = sorted(set(recent).union(raw.get("calendar", [])[-3:]))[-5:]
        jobs = {"清单": (_etf_list,), "交易日": (_tencent, "sh000300"), "市值": (_cap_latest,),
                "深市": (_sz_shares, start.isoformat(), now.isoformat())}
        jobs.update({day: (_sh_shares, day) for day in recent})
        data = _jobs(jobs)
        warnings = []
        if not raw:
            raw = dict(shares={}, nav={}, caps={}, groups={}, calendar=[])
        if "清单" in data:
            groups, latest = data["清单"]
            if raw["groups"] and raw["groups"] != groups:
                snapshots = raw.setdefault("baskets", {})
                snapshots.setdefault("0001-01-01", raw["groups"])
                snapshots[max(latest)] = groups
            raw["groups"] = groups
            for day, nav in latest.items():
                raw["nav"].setdefault(day, {}).update(nav)
        if not raw["groups"]:
            warnings.append("暂无 ETF 净值清单")
        if "交易日" in data:
            raw["calendar"] = _fund_calendar(raw["calendar"], data["交易日"])
        calendar = raw["calendar"]
        raw["caps"].update(data.get("市值", {}))
        if backfill:
            dates = calendar[-49:]
            current = now.strftime("%Y%m")
            months = {d[:7].replace("-", "") for d in dates} - {current}
            older = {d: (_sh_shares, d) for d in dates if d not in data and
                     not raw["shares"].get(d, {}).get("510300")}
            older.update({m: (_cap_month, m) for m in months})
            for month in {d[:7] for d in dates}:
                period = [d for d in dates if d.startswith(month)]
                if any(not raw["shares"].get(d, {}).get("159919") for d in period):
                    older["sz" + month] = (_sz_shares, min(period), max(period))
            codes = {c for codes in raw["groups"].values() for c in codes}
            older.update({c: (_nav_history, c) for c in codes if any(
                c not in raw["nav"].get(d, {}) for d in dates[1:])})
            history = _jobs(older, timeout=240, workers=3)
            for code, series in history.items():
                if code.startswith("sz"):
                    data.setdefault("深市", {}).update(series)
                elif code in codes:
                    for day, value in series.items():
                        raw["nav"].setdefault(day, {})[code] = value
                elif code in months:
                    raw["caps"].update(series)
                else:
                    data[code] = series
        codes = set().union(*raw["groups"].values())
        for day in calendar:
            combined = {**data.get(day, {}), **data.get("深市", {}).get(day, {})}
            if combined:
                raw["shares"].setdefault(day, {}).update({k: v for k, v in combined.items() if k in codes})
        missing = [k for k in ("清单", "交易日", "深市") if k not in data]
        if calendar and "深市" in data and not raw["shares"].get(calendar[-1],{}).get("159919"):
            missing.append("深市")
        if not any(day in data for day in recent):
            missing.append("沪市")
        if calendar and not raw["caps"].get(calendar[-1]) and datetime.now(CST).hour >= 16:
            missing.append("流通市值")
        if missing:
            warnings.append("、".join(missing) + "暂未更新，请核对数据日期")
        raw["fetched"] = time.time() - (840 if missing else 0)
        raw["errors"] = warnings
        errors.extend(warnings)
        _save("funds", raw)
        return raw


def funds():
    errors = []
    source = "沪深交易所 · 天天基金 · 腾讯行情"
    desc = ("以天天基金简称筛选普通 ETF，剔除增强及主题产品。净流入按各只份额日增量乘当日净值估算，"
            "未调整拆分。四只规模按份额乘净值计算，分母为沪深300同日流通市值。缺失日期跳过。")
    def fund_row(day, r):
        return dict(date=day, shares=_number(r["shares"], True), flow=_number(r["flow"]))

    imports = _load_csv("funds.csv", GROUPS, fund_row, errors)
    local = _load_csv("ratio.csv", {"ratio"}, lambda d, r: _ratio(d, r["cap"], r), errors)
    raw = None if len(imports) == len(GROUPS) and local else _fund_raw(errors)
    points, ratio = _aggregate(raw) if raw else ({}, [])
    if raw and raw.get("archive"):
        source = "沪深交易所 · 上交所月报 · 天天基金 · 腾讯行情"
        desc += ("查询起点为 2010 年。公开份额最早可核验至 2012 年，四只同日流通市值序列从 2022 年起。"
                 "按在册跟踪基金回溯，可能遗漏已清盘产品。2021 年前部分组仅覆盖可得样本，不能视为全市场。")
    points.update(imports)
    if local:
        ratio = local["ratio"]
        source = "本地 ratio.csv"
    if imports or local:
        desc = "导入项按 CSV 原值，公开来源按下列口径。" + desc
    if not ratio:
        errors.append("未取得四只基金规模与流通市值的同日数据，可用 ratio.csv 补充")
    missing = [v for k, v in GROUPS.items() if not points[k]]
    if missing:
        errors.append("、".join(missing) + "缺少连续交易日的完整份额或净值")
    items = [dict(id=k, name=v, points=points[k],
                  source="本地 funds.csv" if k in imports else
                  ("沪深交易所 · 天天基金 · 红利谷与 ETF Share Tracker 历史归档"
                   if raw and raw.get("archive") else "沪深交易所 · 天天基金"))
             for k, v in GROUPS.items()]
    return dict(demo=False, items=items, ratio=ratio, source=source, description=desc, errors=errors)


WEEKLY = {
    "buffett": dict(name="巴菲特指标", unit="%", label="A股总市值 / GDP", source="中国统计年鉴 · KZZ Data",
                    description="A 股总市值除以上年度全年名义 GDP。2000 至 2004 年仅有年末观测，"
                                "按《中国统计年鉴 2006》表 20-19 和表 3-1 计算，未补造中间周值。"
                                "2005-04-08 起按周取 KZZ Data 最后一条观测。"),
    "bond": dict(name="沪深300全收益 − 二级债基指数", unit="个百分点", label="同基累计收益差",
                 source="沪深300全收益 vs 二级债基指数",
                 description="取每周最后一个共同交易日。原始点差为 H00300 减二级债基点位，同基收益差按首个共同交易日计算。"),
    "dividend": dict(name="创业板指 / 中证红利", unit="倍", label="指数比值", source="腾讯行情 · 中证指数",
                     description="创业板指收盘点位除以同日中证红利指数收盘点位。创业板指自 2010 年 6 月发布。"),
    "fed": dict(name="美联储利率与创业板指", unit="%", label="联邦基金目标上限", unit2="点",
                label2="创业板指", source="纽约联储 · 腾讯行情",
                description="以创业板每周最后交易日为准，配对截至当日已生效且数据源已公布的最近联邦基金目标利率上限。创业板指自 2010 年 6 月发布。"),
    "spread": dict(name="股债利差", unit="个百分点", label="股债利差", source="中证指数 · 东方财富 · KZZ Data",
                   description="沪深300盈利收益率（100 ÷ 市盈率）减同日中国10年期国债收益率。"
                               "2011-06-28 起使用中证市盈率和东方财富收益率，此前采用 KZZ Data 公布的沪深300股债利差。"),
}
_FIRST_DATE = "2000-01-01"
_TR_START = "2004-12-31"

# 2006 China Statistical Yearbook. Annual A-share market capitalization (not A+B)
# and PREVIOUS calendar year's nominal GDP, both in RMB 100 million.
# https://www.stats.gov.cn/sj/ndsj/2006/html/T2019C.HTM
# https://www.stats.gov.cn/sj/ndsj/2006/html/C0301C.HTM
_ANNUAL_BASIS = {
    "2000-12-31": (47456, 89677.1),
    "2001-12-31": (42246, 99214.6),
    "2002-12-31": (37527, 109655.2),
    "2003-12-31": (41520, 120332.7),
    "2004-12-31": (36309, 135822.8),
}


def _weekly_rows(points):
    latest = {}
    for p in sorted(points, key=lambda item: item["date"]):
        if p["date"] >= _FIRST_DATE:
            week = date.fromisoformat(p["date"]).isocalendar()[:2]
            latest[week] = p
    return list(latest.values())


def _market_gdp():
    series = _fetch("https://kzzdata.com/api/market-valuation").json()["series"]
    buffett = {r["date"]: 100 * _number(r["marketCap"], True) / _number(r["gdp"], True)
               for r in series["buffett"]["points"] if r["marketCap"] and r["gdp"]}
    # Same earnings-yield definition. Do not mix the two sources on a single date.
    spread = {r["date"]: _number(r["value"]) for r in series.get("spread", {}).get("points", [])
              if r.get("value") is not None and "2005-04-08" <= r["date"] < "2011-06-28"}
    return {"buffett": buffett, "earlySpread": spread}


def _csi(code):
    # This API echoes the requested start date with the next available quote if the
    # first date is not a session. Request a known holiday then discard that sentinel.
    raw = _fetch("https://www.csindex.com.cn/csindex-home/perf/index-perf", indexCode=code,
                 startDate="20000101", endDate=_today().strftime("%Y%m%d")).json()["data"]
    return {_iso(r["tradeDate"]): [_number(r["close"], True), float(r.get("peg") or 0)]
            for r in raw if r.get("close") and r["indexCode"] == code
            and r["tradeDate"] >= "20041231"}


def _treasury(page):
    rows = _fetch("https://datacenter-web.eastmoney.com/api/data/v1/get",
                  reportName="RPTA_WEB_TREASURYYIELD", columns="SOLAR_DATE,EMM00166469",
                  pageNumber=page, pageSize=500, sortColumns="SOLAR_DATE",
                  sortTypes=-1).json()["result"]["data"]
    return {r["SOLAR_DATE"][:10]: _number(r["EMM00166469"])
            for r in rows if r["EMM00166469"] is not None}


def _fed():
    rows = _fetch("https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json",
                  startDate=_FIRST_DATE, endDate=_today().isoformat()).json()["refRates"]
    return {r["effectiveDate"]: _number(r["targetRateTo"]) for r in rows if r.get("targetRateTo") is not None}


def _load_bond(errors):
    """Only pair actual Wind levels with CSI total return levels, never a synthetic proxy."""
    path = DATA / "bond.csv"
    if not path.is_file():
        return {}, {}
    debt, equity = {}, {}
    line = 1
    today = _today().isoformat()
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            csvrows = csv.DictReader(f)
            fields = csvrows.fieldnames or []
            code = "885007.WI" if "885007.WI" in fields else "885007"
            if fields not in (["date", code], ["date", code, "H00300"]):
                raise ValueError("无效的列名")
            for line, row in enumerate(csvrows, 2):
                day = date.fromisoformat(row["date"].strip()).isoformat()
                if (not _TR_START <= day <= today or date.fromisoformat(day).weekday() >= 5
                        or day in debt or None in row):
                    raise ValueError("日期越界、重复或列数不符")
                debt[day] = _number(row[code], True)
                if "H00300" in fields:
                    equity[day] = [_number(row["H00300"], True), 0]
        if not debt:
            raise ValueError("没有观测值")
        return debt, equity
    except (ValueError, KeyError, TypeError, AttributeError, OSError, csv.Error):
        errors.append(f"bond.csv 第 {line} 行无效，已忽略整份文件。使用 date,885007 或 date,885007,H00300，日期不早于 2004-12-31。")
        return {}, {}


def _bond_points(equity, debt):
    common = sorted(set(equity).intersection(debt))
    if not common:
        return []
    base = common[0]
    rows = []
    for day in common:
        total = equity[day][0]
        bond = debt[day]
        t = total / equity[base][0]
        b = bond / debt[base]
        rows.append(dict(date=day, total=total, debt=bond, gap=round(total - bond, 6),
                         totalBase=round(t*1000, 6), debtBase=round(b*1000, 6),
                         value=round(100*(t - b), 6)))
    return _weekly_rows(rows)


def _week_points(data):
    result = {k: [] for k in WEEKLY}
    result["buffett"] = [dict(date=d, value=round(v, 4)) for d, v in data.get("buffett", {}).items()]
    if data.get("annual"):
        result["buffett"].extend(dict(date=d, value=round(cap / gdp * 100, 4), frequency="year")
                                for d, (cap, gdp) in _ANNUAL_BASIS.items())
    result["bond"] = _bond_points(data.get("H00300", {}), data.get("debtLevels", data.get("885007", {})))
    csi = data.get("000300", {})
    div = data.get("000922", {})
    rate = data.get("fed", {})
    dates = sorted(rate)
    for d, value in data.get("cyb", {}).items():
        if d in div:
            result["dividend"].append(dict(date=d, value=round(value / div[d][0], 6)))
        pos = bisect_right(dates, d)
        if pos and (date.fromisoformat(d) - date.fromisoformat(dates[pos - 1])).days <= 5:
            result["fed"].append(dict(date=d, value=rate[dates[pos - 1]], value2=value))
    spreads = dict(data.get("earlySpread", {}))
    for key, values in data.items():
        if key.startswith("yield"):
            for d, yld in values.items():
                if d in csi and csi[d][1] > 0:
                    spreads[d] = 100 / csi[d][1] - yld
    result["spread"] = [dict(date=d, value=round(v, 4)) for d, v in spreads.items()]
    return {k: _weekly_rows(rows) for k, rows in result.items()}


def _fetch_bond_site():
    response = _fetch(bond_site.DATA_URL, bond_site.URL)
    return bond_site.validate(response.json(), _today())


def _live_weekly(errors, want):
    """Archive history on the first refresh. Later refreshes need only recent yield data."""
    sources = {"valuations": (_market_gdp,), "000300": (_csi, "000300"), "000922": (_csi, "000922"),
               "H00300": (_csi, "H00300"), "cyb": (_tencent, "sz399006", "week", 2000), "fed": (_fed,)}
    sources["bondSite"] = (_fetch_bond_site,)
    required = {"buffett": ("valuations",), "bond": ("H00300",), "bondSite": ("bondSite",),
                "dividend": ("cyb", "000922"), "fed": ("cyb", "fed"), "spread": ("000300", "valuations")}
    with _week_lock:
        cache = _read("weekly")
        # Discard the legacy three-fund series. Leave valid market data available if a fetch fails.
        cache = {k: v for k, v in cache.items() if k in sources or k in ("buffett", "yieldArchive")}
        if "bondSite" in cache:
            try:
                cache["bondSite"]["values"] = bond_site.validate(cache["bondSite"]["values"], _today())
            except (KeyError, TypeError, ValueError, OverflowError):
                del cache["bondSite"]
        now = time.time()
        needed = set().union(*(required[k] for k in want))
        if "spread" in want:
            for n in range(1, 10):
                key = f"yieldPage{n}"
                sources[key] = (_treasury, n)
                needed.add(key)
        completed = cache.get("yieldArchive", {}).get("completed", {})
        def expired(k):
            if k.startswith("yieldPage") and k != "yieldPage1":
                return not completed.get(k)
            entry = completed[k] if k.startswith("yieldPage") and k in completed else cache.get(k, {})
            ttl = 900 if k == "bondSite" else 3600
            return not entry.get("long") or now - entry.get("fetched", 0) > ttl
        fetch = {k: sources[k] for k in needed
                 if expired(k) and now - cache.get(k, {}).get("attempted", 0) > 60}
        if fetch:
            results = _jobs(fetch, timeout=9, workers=9)
            for k,v in results.items():
                if k == "bondSite":
                    # The provider can revise historical points. Never append
                    # new rows to an older calibration or splice two sources.
                    prior = cache.get(k,{}).get("values")
                    if bond_site.supersedes(v, prior):
                        cache[k] = {"long": True, "fetched": now, "values": v}
                    else:
                        cache[k]["attempted"] = now
                elif k.startswith("yieldPage"):
                    yields = cache.setdefault("yieldArchive", {"values": {}, "completed": {}})
                    yields["values"].update({d: value for d, value in v.items() if d >= "2011-06-28"})
                    yields["completed"][k] = {"long": True, "fetched": now}
                else:
                    if k != "valuations":
                        v = {**cache.get(k, {}).get("values", {}), **v}
                    cache[k] = {"long": True, "fetched": now, "values": v}
            for k in fetch.keys() - results.keys():
                if not k.startswith("yieldPage"):
                    cache.setdefault(k, {"values": {}})["attempted"] = now
            _save("weekly", cache)
        completed = cache.get("yieldArchive", {}).get("completed", {})
        if any(expired(k) for k in needed if k != "bondSite"):
            errors.append("部分来源更新失败，已保留可用历史记录，请核对日期")
        if "bondSite" in needed and expired("bondSite"):
            if cache.get("bondSite",{}).get("values"):
                errors.append("二级债基网站更新失败，已保留上次校验通过的完整数据。")
            else:
                errors.append("暂未取得二级债基网站数据，请稍后刷新或导入本地 CSV。")
        data = {k: v["values"] for k, v in cache.items()}
        # Annual observations supplement the KZZ public series only.
        data["annual"] = bool(data.get("valuations", {}).get("buffett"))
        data.update(data.pop("valuations", {}))
        return data


def weekly():
    errors = []
    snapshot = {}
    def row(day, r):
        result = dict(date=day, value=_number(r["value"]))
        if r["id"].strip() == "fed":
            result["value2"] = _number(r["value2"], True)
        if not _FIRST_DATE <= day <= _today().isoformat():
            raise ValueError("观测日期越界")
        return result

    imports = _load_csv("weekly.csv", WEEKLY, row, errors)
    if imports.pop("bond", None):
        errors.append("已忽略 weekly.csv 中旧版 bond 列表。请改用 bond.csv 导入 885007.WI 原始点位。")
    with bond_import.guard:
        mode = bond_import.read_mode(DATA)
        has_csv = (DATA/"bond.csv").is_file()
        debt, equity = _load_bond(errors) if mode == "csv" else ({},{})
    want = set(WEEKLY) - imports.keys()
    if mode in bond_site.LABELS:
        want.add("bondSite")
        want.discard("bond")
    elif equity:
        want.discard("bond")
    data = _live_weekly(errors, want) if want else {}
    if mode in bond_site.LABELS:
        snapshot = data.pop("bondSite", {})
        if snapshot:
            equity, debt = bond_site.levels(snapshot, mode)
    elif not has_csv:
        errors.append("未找到本地 bond.csv，请重新导入或切换到网站数据。")
    if equity:
        data["H00300"] = equity
    data["debtLevels"] = debt
    points = _week_points(data)
    points.update({k: _weekly_rows(v) for k, v in imports.items()})
    items = []
    for key, info in WEEKLY.items():
        item = dict(id=key, points=points[key], **info)
        if key in imports:
            item.update(source="本地 weekly.csv", description="按导入值展示，每个自然周取最后一条记录。")
        if key == "bond":
            levels = data.get("H00300", {})
            same = set(levels).intersection(data.get("debtLevels",data.get("885007",{})))
            item.update(mode=mode, hasCsv=has_csv, siteUrl=bond_site.URL,
                        generatedAt=snapshot.get("meta",{}).get("generated_at",""))
            item["baseDate"] = min(same) if same else None
            item["totalHistory"] = _weekly_rows([dict(date=d, value=v[0]) for d,v in levels.items()])
            if mode in bond_site.LABELS:
                item["source"] = "中证 H00300 · " + bond_site.LABELS[mode]
                label = ("采用网站按 Wind 885007 标定的重建序列。" if mode=="cal"
                         else "采用网站的原始重建序列，未做 Wind 标定。")
                item["description"] = (label+"二级债基由天天基金公开净值重建，非万得官方点位。"
                                       "两条序列均来自同一份网站数据。"+info["description"])
                if snapshot:
                    item["dailyCount"] = len(snapshot["dates"])
            elif mode == "csv":
                item["source"] = ("本地 bond.csv · H00300 与 885007.WI" if equity else
                                  "中证指数 H00300 · 本地 bond.csv 885007.WI" if debt else info["source"])
                if not debt:
                    item["description"] += " 暂未导入 885007.WI，请载入 bond.csv 的 date,885007 两列，或附加 H00300 列。"
                elif not same:
                    errors.append("bond.csv 与沪深300全收益指数无有效共同日期，请核对日期。")
                elif len(debt) > len(same):
                    item["description"] += f" 已略过 {len(debt)-len(same)} 个无同日全收益指数的日期。"
        elif not points[key]:
            errors.append(WEEKLY[key]["name"] + "暂无可用数据")
        items.append(item)
    return dict(demo=False, items=items, errors=errors)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true", help="补充近 49 个交易日的份额、净值及已发布月报的流通市值")
    if parser.parse_args().backfill:
        data = _fund_raw([], backfill=True)
        grouped, ratios = _aggregate(data)
        print({key: len(series) for key, series in grouped.items()}, len(ratios), data["errors"])
