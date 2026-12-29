"""观澜投研 · local dashboard with optional shared accounts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import urlsplit
import json
import logging
import os
import re
import time
import shutil
import csv
import bond_import
import reporting
import news_archive

import requests
from flask import Flask, request, jsonify, send_from_directory

import feeds
import monitor
import recap
import market_breadth
import research
import technical
import account_client

SOURCE = Path(__file__).resolve().parent
PUBLIC_HOST = os.getenv("GUANLAN_PUBLIC_HOST")
# Keep existing local imports when opening an older development workspace.
legacy = SOURCE.parent / "观澜投研 2.0.2"
if PUBLIC_HOST:
    ROOT = Path(os.environ["GUANLAN_WEB_DIR"])
elif os.getenv("GUANLAN_ANDROID_HOME"):
    ROOT = Path(os.environ["GUANLAN_ANDROID_HOME"])
else:
    ROOT = legacy if (legacy / "data").is_dir() else SOURCE
DATA = ROOT / "data"
research.DATA = recap.DATA = DATA
recap.CACHE = DATA / "cache"
recap.CACHE.mkdir(parents=True, exist_ok=True)
for name in ("research-weekly.json", "research-funds.json", "recap.json", "recap_breadth.json"):
    src, dst = SOURCE / "seeds" / name, recap.CACHE / name
    if src.is_file() and not dst.exists():
        shutil.copyfile(src, dst)
app = Flask(__name__,static_folder=str(SOURCE/"static"))
app.register_blueprint(account_client.accounts)
last_visit = time.monotonic()
app.config["MAX_CONTENT_LENGTH"] = 1024*1024
app.json.ensure_ascii = False
log = logging.getLogger("werkzeug")
log.setLevel(logging.WARNING)
jobs = ThreadPoolExecutor(8,thread_name_prefix="dashboard")
report_lock = Lock()
DEFAULT_URL = "https://api.openai.com/v1"
config = {"url": os.getenv("MARKET_AI_URL", DEFAULT_URL),
          "model": os.getenv("MARKET_AI_MODEL", "gpt-4.1-mini"),
          "key": os.getenv("MARKET_AI_KEY", "")}
CODES = re.compile(r"(?:(?:sh|sz|bj)?[0-9]{6}|bk[0-9]{4,5}|us\.[a-z]{1,6}(?:-[a-z])?|gold|btc)")


@app.before_request
def local_only():
    global last_visit
    if PUBLIC_HOST:
        if request.host != PUBLIC_HOST:
            return {"error":"无效域名"},403
        if request.method == "POST":
            if not request.is_json or request.headers.get("Origin") != "https://"+PUBLIC_HOST:
                return {"error":"请求来源不匹配"},403
            if request.path in ("/api/bond-source", "/api/bond-import"):
                return {"error":"请在安卓或本机版操作本地数据"},403
            if request.path in ("/api/ai", "/api/report") and not account_client.session()["token"]:
                return {"error":"请先登录账号"},401
    elif request.host.split(":")[0] not in ("localhost","127.0.0.1"):
        return {"error":"仅限本机访问"},403
    if not PUBLIC_HOST and request.method == "POST" and (not request.is_json or
            request.headers.get("Origin",request.host_url.rstrip("/")) != request.host_url.rstrip("/")):
        return {"error":"请求来源不匹配"},403
    if request.method == "POST" and not isinstance(request.get_json(silent=True), dict):
        return {"error":"请求内容格式错误"},400
    last_visit = time.monotonic()


@app.after_request
def headers(res):
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "DENY"
    res.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                              "img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'")
    if request.path.startswith("/api/"):
        res.headers["Cache-Control"] = "no-store"
    return res


@app.errorhandler(500)
def error(_):
    return {"error":"读取失败，请稍后重试或检查本机数据文件。"},500


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/admin")
def admin_page():
    if not PUBLIC_HOST:
        return {"error":"管理后台仅限网站访问"},404
    result = send_from_directory(app.static_folder, "admin.html")
    result.headers["Cache-Control"] = "no-store"
    return result


@app.post("/api/admin")
def admin_api():
    if not PUBLIC_HOST:
        return {"error":"管理后台仅限网站访问"},404
    return account_client.private("admin",request.get_json())


@app.post("/api/bond-source")
def choose_bond():
    try:
        return bond_import.select_mode(DATA, request.get_json().get("mode"))
    except ValueError as exc:
        return {"error":str(exc)},400
    except OSError:
        return {"error":"无法保存数据口径，请检查目录写入权限"},409


@app.post("/api/bond-import")
def upload_bond():
    try:
        return bond_import.import_series(request.get_json(), DATA, monitor.now().date())
    except (ValueError,csv.Error) as exc:
        return {"error":str(exc)},400
    except OSError:
        return {"error":"文件写入失败，请检查目录权限，或关闭正在编辑的文件。"},409


ARCHIVE = DATA / "news.sqlite3"


@app.post("/api/archive")
def archive():
    data = request.get_json()
    if os.getenv("GUANLAN_ANDROID_HOME"):
        # The server archives continuously, including when the phone is offline.
        server = account_client.session()["server"].rstrip("/")
        if urlsplit(server).scheme != "https":
            return {"error":"请使用 HTTPS 服务地址"}, 400
        try:
            response = requests.post(server+"/api/archive", json=data, headers={"Origin": server},
                                     timeout=(5, 20), allow_redirects=False)
            body = response.json()
            if not isinstance(body, dict) or not (body.get("error") or isinstance(body.get("items"), list)):
                raise ValueError()
            return body, response.status_code
        except (ValueError, requests.RequestException):
            return {"error":"历史快讯暂时无法连接，请稍后重试"}, 503
    try:
        if not ARCHIVE.exists():
            news_archive.initialize(ARCHIVE)
        return news_archive.search(ARCHIVE, data)
    except ValueError as exc:
        return {"error":str(exc)}, 400


def review_snapshot(day):
    if os.getenv("GUANLAN_ANDROID_HOME"):
        return recap.mobile_review(account_client.session()["server"], day)
    return recap.review(day)


@app.get("/api/<endpoint>")
def resource(endpoint):
    if endpoint == "health":
        return {"app":"guanlan","version":"2.4.2"}
    if endpoint == "breadth":
        if os.getenv("GUANLAN_ANDROID_HOME"):
            return market_breadth.mobile(account_client.session()["server"])
        return market_breadth.current()
    if endpoint == "quotes":
        return feeds.quotes()
    if endpoint == "news":
        return feeds.news()
    if endpoint == "macro":
        return feeds.macro()
    if endpoint == "weekly":
        return research.weekly()
    if endpoint == "margin":
        return research.margin(request.args.get("older") == "1")
    if endpoint == "funds":
        return research.funds()
    if endpoint == "review":
        day = request.args.get("date") or None
        if day and not valid_date(day):
            return {"error":"无效日期"},400
        r=review_snapshot(day)
        return {**r,"focus":reporting.focus(r)}
    if endpoint == "search":
        q = request.args.get("q","").strip()[:32]
        if re.fullmatch(r"[\w.-]+",q):
            try:
                return {"items":monitor.search(q)[:14]}
            except Exception:
                pass
        return {"items":[]}
    if endpoint == "world-history":
        import world_market
        code = request.args.get("code","")
        period = request.args.get("period","minute")
        if code not in ("nq","kospi") or period not in ("minute","day","week"):
            return {"error":"无效的外围市场或周期"},400
        try:
            return world_market.history(code,period)
        except (requests.RequestException, ValueError, KeyError, TypeError, RuntimeError, IndexError, OSError):
            return {"error":"该周期行情源暂不可用，请稍后重试"},503
    if endpoint == "history":
        code = request.args.get("code","").lower()
        period = request.args.get("period","day")
        if not CODES.fullmatch(code) or period not in ("day","week","month","minute"):
            return {"error":"请使用证券代码和有效周期"},400
        raw = feeds.history(code, "minute" if period=="minute" else "day")
        if code in feeds.GLOBAL and period == "day":
            return raw
        if request.args.get("compact")=="1" and period in ("day","week"):
            result = technical.enrich(raw,period)
            return {**result, "bars":result["bars"][-128:]}
        return technical.enrich(raw, period)
    if endpoint == "watch":
        win = request.args.get("seconds",type=int)
        codes = list(dict.fromkeys(request.args.get("codes","nq,kospi").lower().split(",")))[:9]
        return {"items":monitor.watch_many(codes, win if win in (10,30,60,120) else 60)}
    return {"error":"未知接口"},404


def valid_date(s):
    try:
        return len(s)==10 and date.fromisoformat(s).isoformat()==s
    except (TypeError, ValueError):
        return False


@app.route("/api/ai",methods=["GET","POST"])
def configure():
    global config
    inp = request.get_json() if request.method == "POST" else request.args
    if PUBLIC_HOST and not account_client.session()["token"]:
        return dict(url=DEFAULT_URL, model="gpt-4.1-mini", ready=False)
    if account_client.session()["token"] or inp.get("uid"):
        if request.method == "POST":
            return account_client.private("save", inp)
        return account_client.private("model", dict(uid=inp.get("uid")))
    if request.method == "POST":
        inp = request.get_json()
        if inp.get("clear"):
            config = {"key":"","url":DEFAULT_URL,"model":"gpt-4.1-mini"}
        else:
            data = {k:str(inp.get(k,"")).strip() for k in ("key","model","url")}
            parsed = urlsplit(data["url"])
            if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or
                not (parsed.scheme == "https" or (parsed.scheme=="http" and parsed.hostname in ("localhost","127.0.0.1")))
                    or not data["model"] or not data["key"]):
                return {"error":"请填写 HTTPS 接口地址、模型和 API Key"},400
            config = data
    return {"url":config["url"],"model":config["model"],"ready":bool(config["key"])}


def index_stats(code, day):
    bars = [x for x in feeds.history(code,"day").get("bars",[]) if x["time"][:10] <= day]
    if not bars or bars[-1]["time"][:10] != day:
        return None
    info = technical.compute(bars)[1]
    info["weekTrend"] = technical.compute(bars,"week")[1].get("trend")
    return reporting.enrich_index(info,bars)


def research_context(day):
    items = {}
    tasks = {k:jobs.submit(f) for k,f in (("周频指标",research.weekly),("ETF",research.funds))}
    for k,future in tasks.items():
        try:
            data = future.result(timeout=18)
            if data.get("demo"):
                continue
            group = {i["name"]: [p for p in i["points"] if p["date"] <= day][-2:] for i in data["items"]}
            if k=="ETF":
                group["四只ETF占比"] = [p for p in data.get("ratio",[]) if p["date"] <= day][-1:]
            elif k=="周频指标":
                bond = next((i for i in data["items"] if i.get("id")=="bond"),None)
                if bond:
                    items["二级债基口径"] = {"mode":bond.get("mode"),"source":bond["source"]}
            items[k] = group
        except Exception:
            items[k] = "无可用数据"
    return items


def ask_ai(ctx, cfg, instruction=reporting.PROMPT):
    url = cfg["url"].rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    if PUBLIC_HOST:
        from hosted import completion
        return completion(url, cfg, ctx, instruction)
    resp = requests.post(url,headers={"Authorization":"Bearer "+cfg["key"]},
                         json={"model":cfg["model"],"messages":[{"role":"system","content":instruction},
                               {"role":"user","content":json.dumps(ctx,ensure_ascii=False)}]},
                         timeout=(8,210),allow_redirects=False)
    resp.raise_for_status()
    choice = resp.json()["choices"][0]
    content = choice["message"]["content"]
    if choice.get("finish_reason")=="length" and isinstance(content,str):
        content+="\n\n【模型输出达到长度上限，报告未完整生成。】"
    if not isinstance(content,str) or not content.strip():
        raise ValueError("empty")
    return content.strip()


def portfolio_report(inp, day):
    import portfolio_review
    uid, revision = inp.get("uid"), inp.get("revision")
    cfg = account_client.private("credential", dict(uid=uid))
    if not cfg.get("key") or not cfg.get("url", "").startswith("https://"):
        return {"error": "请先在系统设置中配置 HTTPS 模型接口及密钥"}, 400
    params = dict(uid=uid, revision=revision, day=day)
    ctx = account_client.private("portfolio", dict(params, op="context"))
    try:
        answer = ask_ai(ctx, cfg, portfolio_review.PROMPT)
    except Exception:
        return {"error": "模型请求失败，请核对网络和模型设置。原笔记已保留。"}, 502
    try:
        entry = portfolio_review.journal(ctx, answer)
    except (ValueError, TypeError, KeyError, RecursionError):
        return {"error": "模型回复不完整或与持仓、参考价不符，未改动原笔记。请重试。"}, 502
    # The account service rechecks the session and the original ledger revision.
    return account_client.private("portfolio", dict(params, op="note", generated=True, **entry))


@app.post("/api/report")
def report():
    inp = request.get_json()
    if inp.get("demo"):
        return {"error":"复盘仅支持实际交易数据"},400
    ai,day=bool(inp.get("ai")),inp.get("date")
    if not valid_date(day):
        return {"error":"请先选择交易日"},400
    if inp.get("kind") == "portfolio":
        return portfolio_report(inp, day)
    if PUBLIC_HOST and not ai:
        account_client.private("profile", {})
    cfg = config.copy()
    uid=inp.get("uid")
    signed_in=ai and bool(account_client.session()["token"] or uid)
    if signed_in:
        cfg = account_client.private("credential", dict(uid=uid))
        if cfg.get("key") and not cfg.get("url", "").startswith("https://"):
            return {"error":"请使用 HTTPS 模型接口"},400
    if ai and not cfg["key"]:
        return {"error":"请配置模型并使用真实数据"},400
    if not report_lock.acquire(blocking=False):
        return {"error":"已有报告正在生成"},409
    try:
        r = review_snapshot(day)
        if r.get("date") != day or (r.get("up") is None and not r.get("indices")):
            return {"error":"暂无该交易日快照"},400
        ctx = {"市场":{k:v for k,v in r.items() if k not in ("errors","dates")}}
        for code,name in (("sh000001","上证指数"),("sz399006","创业板指")):
            ctx[name] = index_stats(code,day)
        ctx["双榜候选"] = reporting.focus(r)
        if ai or r.get("indices"):
            ctx.update(research_context(day))
        if ai:
            try:
                content = ask_ai(ctx,cfg)
            except Exception as e:
                status = getattr(getattr(e,"response",None),"status_code","")
                return {"error":f"模型请求失败 {status}，请核对网络、密钥、模型及接口地址。可改用本地复盘。"},502
        else:
            content = reporting.local(ctx)
        result=dict(content=content,source=cfg["model"] if ai else "本地规则",date=day)
        if signed_in:
            try:
                saved=account_client.private("reports",dict(uid=uid,op="save",**result))
                result.update(saved=saved["saved"],updated=saved["updated"])
            except account_client.AccountError:
                result["saved"]=False
        return result
    finally:
        report_lock.release()


def warmup():
    Thread(target=market_breadth.collect, daemon=True).start()
    Thread(target=news_archive.collect, args=(ARCHIVE,), daemon=True).start()
    for func in (feeds.quotes, feeds.news, lambda:feeds.history("sh000001","minute"), recap.review):
        jobs.submit(func)
    time.sleep(20)
    jobs.submit(research.weekly)
    jobs.submit(research.funds)
    while True:
        time.sleep(300)
        ts = monitor.now()
        if ts.weekday()<5 and 15 <= ts.hour <= 17:
            jobs.submit(recap.review)
        if ts.weekday()<5 and ts.hour in (16,19,22) and ts.minute<5:
            jobs.submit(research.funds)
            jobs.submit(research.weekly)


if __name__ == "__main__":
    Thread(target=warmup,daemon=True).start()
    app.run(host="127.0.0.1",port=int(os.getenv("MARKET_PORT","8768")),threaded=True,debug=False)
