"""Shared account service. Run behind an HTTPS reverse proxy, separate from the local dashboard."""
import base64
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

import admin_service
import portfolio
from cryptography.fernet import Fernet
from flask import Flask, request
from PIL import Image, ImageDraw, ImageFont
from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
 stocks TEXT NOT NULL DEFAULT '[]', revision INTEGER NOT NULL DEFAULT 0, model BLOB);
CREATE TABLE IF NOT EXISTS news_bookmarks(
 uid TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, entry TEXT NOT NULL,
 version INTEGER NOT NULL, payload BLOB NOT NULL, PRIMARY KEY(uid,entry), UNIQUE(uid,version));
CREATE TABLE IF NOT EXISTS ai_reports(
 uid TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL,
 payload BLOB NOT NULL, updated REAL NOT NULL, PRIMARY KEY(uid,day));
CREATE INDEX IF NOT EXISTS ai_reports_recent ON ai_reports(uid,updated);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, uid TEXT, expires REAL);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(uid);
CREATE TABLE IF NOT EXISTS codes(email TEXT PRIMARY KEY, purpose TEXT, digest TEXT, sent REAL, tries INTEGER);
CREATE TABLE IF NOT EXISTS failures(email TEXT PRIMARY KEY, count INTEGER, updated REAL);
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY, email TEXT, answer TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS limits(ip TEXT, bucket INTEGER, count INTEGER, PRIMARY KEY(ip,bucket));
"""
SESSION_AGE = 30*86400


def mail(email, purpose, code):
    host = os.environ["GUANLAN_SMTP_HOST"]
    user = os.environ["GUANLAN_SMTP_USER"]
    password = os.environ["GUANLAN_SMTP_PASSWORD"]
    port = int(os.getenv("GUANLAN_SMTP_PORT", "465"))
    action = "注册账号" if purpose == "register" else "重置密码"
    msg = EmailMessage()
    msg["From"] = os.getenv("GUANLAN_SMTP_FROM", user)
    msg["To"] = email
    msg["Subject"] = "观澜投研 · " + action
    msg.set_content(f"您正在{action}，验证码为 {code}，10 分钟内有效。请勿转发。如非本人操作，请忽略此邮件。")
    context = ssl.create_default_context()
    with (smtplib.SMTP_SSL(host, port, timeout=12, context=context) if port == 465
          else smtplib.SMTP(host, port, timeout=12)) as smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(user, password)
        smtp.send_message(msg)


def picture(answer):
    img = Image.new("RGB", (150, 48), "#edf4ff")
    draw = ImageDraw.Draw(img)
    rand = secrets.randbelow
    for _ in range(8):
        draw.line((0, rand(48), 150, rand(48)), "#acbfdd", width=2)
    font = ImageFont.load_default(size=32)
    for i, digit in enumerate(answer):
        tile = Image.new("RGBA", (32, 40))
        ImageDraw.Draw(tile).text((6, 1), digit, font=font, fill="#213e79")
        tile = tile.rotate(rand(37)-18, resample=Image.Resampling.BICUBIC)
        img.paste(tile, (9+25*i, rand(9)), tile)
    for _ in range(180):
        draw.point((rand(150), rand(48)), "#7393c0")
    output = io.BytesIO()
    img.save(output, "PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()


def valid_model(data):
    if not all(isinstance(data.get(k), str) and 0 < len(data[k].strip()) <= n
               for k, n in (("url", 1024), ("model", 160), ("key", 4096))):
        return False
    try:
        url = urlsplit(data["url"])
        return (url.scheme == "https" and url.hostname and not url.username and not url.password
                and not url.query and not url.fragment and not re.search(r"[\s\\]", data["url"]))
    except ValueError:
        return False


def china_day(now):
    return datetime.fromtimestamp(now,timezone(timedelta(hours=8))).date().isoformat()


def bookmark_revision(db, uid):
    return db.execute("SELECT coalesce(max(version),0) FROM news_bookmarks WHERE uid=?", (uid,)).fetchone()[0]


def bookmark_change(change):
    """Accept only the public article fields used by the reader."""
    if not isinstance(change, dict) or change.get("op") not in ("add", "remove", "import"):
        raise ValueError
    op, key = change["op"], change.get("id")
    if not isinstance(key, str) or not 1 <= len(key) <= 256 or not key.strip():
        raise ValueError
    if op == "remove":
        return op, dict(id=key)
    item = change.get("item")
    if not isinstance(item, dict) or item.get("id") != key:
        raise ValueError
    record = dict(id=key, important=bool(item.get("important")))
    for field, limit in (("title", 2048), ("summary", 32768), ("category", 100),
                         ("source", 150), ("time", 30), ("url", 2048)):
        value = item.get(field, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError
        record[field] = value
    if not (record["title"].strip() or record["summary"].strip()):
        raise ValueError
    datetime.strptime(record["time"], "%Y-%m-%d %H:%M:%S")
    if record["url"] and urlsplit(record["url"]).scheme not in ("http", "https"):
        record["url"] = ""
    return op, record


def bookmarks(db, cipher, digest, uid, data):
    since, changes = data.get("since", 0), data.get("changes", [])
    revision = bookmark_revision(db, uid)
    if (type(since) is not int or not 0 <= since <= revision or
            not isinstance(changes, list) or len(changes) > 20):
        return {"error":"收藏同步参数无效"}, 400
    try:
        batch = [bookmark_change(c) for c in changes]
    except (ValueError, TypeError):
        return {"error":"收藏快讯格式无效"}, 400
    for op, item in batch:
        key = digest("news", uid, item["id"])
        previous = db.execute("SELECT version FROM news_bookmarks WHERE uid=? AND entry=?", (uid,key)).fetchone()
        # Keep a deletion marker so old local imports and lost acknowledgements
        # cannot resurrect a removed bookmark. Unrelated concurrent edits merge.
        if previous and (op == "import" or previous[0] > since):
            continue
        revision += 1
        payload = cipher.encrypt(json.dumps(item,ensure_ascii=False).encode())
        db.execute("INSERT INTO news_bookmarks(uid,entry,version,payload) VALUES(?,?,?,?) "
                   "ON CONFLICT(uid,entry) DO UPDATE SET version=excluded.version,payload=excluded.payload",
                   (uid,key,revision,payload))
    rows = db.execute("SELECT payload FROM news_bookmarks WHERE uid=? AND version>? ORDER BY version", (uid,since))
    updates = [json.loads(cipher.decrypt(row[0])) for row in rows]
    return dict(revision=revision, changes=updates)


def reports(db,cipher,user,data,now):
    uid=user["id"]
    day=data.get("date")
    op=data.get("op","read")
    try:
        if not isinstance(day,str) or len(day)!=10 or date.fromisoformat(day).isoformat()!=day or day>china_day(now):
            raise ValueError
    except ValueError:
        return {"error":"无效复盘日期"},400
    if op=="read":
        dates=[row[0] for row in db.execute("SELECT day FROM ai_reports WHERE uid=? ORDER BY day DESC",(uid,))]
        if data.get("latest") and dates and dates[0]>day:
            day=dates[0]
        row=db.execute("SELECT payload,updated FROM ai_reports WHERE uid=? AND day=?",(uid,day)).fetchone()
        report=None
        if row:
            report=dict(json.loads(cipher.decrypt(row["payload"])),date=day,updated=row["updated"],saved=True)
        return dict(dates=dates,report=report)
    if op not in ("save","import","retry"):
        return {"error":"无效的报告操作"},400
    if not admin_service.can_use_ai(db,user):
        return {"error":"当前账号无法生成 AI 深度报告"},403
    source,content=data.get("source"),data.get("content")
    if (not isinstance(source,str) or not 1<=len(source.strip())<=160 or source=="本地规则"
            or not isinstance(content,str) or not content.strip() or len(content.encode("utf8"))>196608):
        return {"error":"报告内容为空、过长或来源无效"},400
    if op=="retry":
        existing=db.execute("SELECT updated FROM ai_reports WHERE uid=? AND day=?",(uid,day)).fetchone()
        if existing and existing[0]!=data.get("previous"):
            return dict(saved=False,updated=existing[0])
    blob=cipher.encrypt(json.dumps(dict(source=source,content=content),ensure_ascii=False).encode())
    # Old local copies never displace a newer report saved by another device.
    sql="INSERT INTO ai_reports(uid,day,payload,updated) VALUES(?,?,?,?) ON CONFLICT(uid,day) "
    sql+=("DO NOTHING" if op=="import" else "DO UPDATE SET payload=excluded.payload,updated=excluded.updated")
    written=db.execute(sql,(uid,day,blob,now)).rowcount
    return dict(saved=bool(written),updated=now)


def create_app(database, key, deliver=mail):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 512*1024
    cipher = Fernet(key)
    secret = base64.urlsafe_b64decode(key)
    dummy = generate_password_hash(secrets.token_urlsafe())
    with closing(sqlite3.connect(database)) as db:
        db.executescript(SCHEMA + portfolio.SCHEMA)
        admin_service.initialize(db)

    def digest(*values):
        return hmac.new(secret, json.dumps(values).encode(), hashlib.sha256).hexdigest()

    def challenge(db, email, message):
        answer = "".join(secrets.choice("23456789") for _ in range(5))
        cid = secrets.token_hex(16)
        db.execute("INSERT INTO challenges VALUES(?,?,?,?)",
                   (cid, email, digest(cid, answer), time.time()+180))
        return dict(error=message, captchaId=cid, image=picture(answer)), 400

    def send(db, email, purpose, now):
        if purpose not in ("register", "reset"):
            return {"error": "请选择注册或重置密码"}, 400
        last = db.execute("SELECT sent FROM codes WHERE email=?", (email,)).fetchone()
        if last and now < last[0]+60:
            return dict(error="请稍后再发送", retry=math.ceil(last[0]+60-now)), 429
        bucket = int(now//3600)
        ip = request.headers.get("X-Real-IP", request.remote_addr) if os.getenv("GUANLAN_BEHIND_PROXY") else request.remote_addr
        db.execute("INSERT INTO limits VALUES(?,?,1) ON CONFLICT(ip,bucket) DO UPDATE SET count=count+1",
                   (ip, bucket))
        if db.execute("SELECT count FROM limits WHERE ip=? AND bucket=?", (ip,bucket)).fetchone()[0] > 30:
            return {"error": "发送次数过多，请稍后再试"}, 429
        code = f"{secrets.randbelow(1000000):06d}"
        hashed = digest(email, purpose, code)
        db.execute("INSERT OR REPLACE INTO codes VALUES(?,?,?,?,0)", (email, purpose, hashed, now))
        db.commit()  # Reserve the cooldown before SMTP, without blocking other accounts.
        try:
            admin_service.deliver_code(db, cipher, deliver, email, purpose, code)
        except Exception:
            db.execute("DELETE FROM codes WHERE email=? AND digest=? AND sent=?", (email, hashed, now))
            return {"error": "暂时无法发送验证码，请稍后重试或联系管理员"}, 503
        return dict(retry=60, expires=600)

    def authenticate(db, action, data, now):
        email = str(data.get("email", "")).strip().lower()
        if len(email)>254 or not re.fullmatch(r"[a-z0-9_+.%\-]{1,64}@[a-z0-9\-]+(?:\.[a-z0-9\-]+)+", email):
            return {"error": "请填写有效邮箱"}, 400
        if action == "send":
            return send(db, email, data.get("purpose"), now)
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        password = data.get("password")
        if not isinstance(password, str) or len(password)>128:
            return {"error": "密码最长 128 位"}, 400
        if action == "login":
            row = db.execute("SELECT count FROM failures WHERE email=?", (email,)).fetchone()
            if row and row[0] >= 3:
                cid = str(data.get("captchaId", ""))
                item = db.execute("SELECT answer FROM challenges WHERE id=? AND email=? AND expires>?",
                                  (cid, email, now)).fetchone()
                db.execute("DELETE FROM challenges WHERE id=? AND email=?", (cid, email))
                if not item or not hmac.compare_digest(item[0], digest(cid, data.get("captcha"))):
                    return challenge(db, email, "请重新输入图形验证码")
            if not check_password_hash(user["password"] if user else dummy, password) or not user:
                db.execute("INSERT INTO failures VALUES(?,1,?) ON CONFLICT(email) DO UPDATE SET count=count+1, updated=?",
                           (email, now, now))
                if row and row[0] >= 2:
                    return challenge(db, email, "邮箱或密码错误，请输入图形验证码")
                return {"error": "邮箱或密码错误"}, 400
            uid = user["id"]
        else:
            if len(password.strip()) < 8:
                return {"error": "请设置至少 8 位密码"}, 400
            row = db.execute("SELECT * FROM codes WHERE email=? AND purpose=?", (email, action)).fetchone()
            if not row or now >= row["sent"]+600 or row["tries"] >= 5:
                return {"error": "请重新获取邮箱验证码"}, 400
            if not hmac.compare_digest(row["digest"], digest(email, action, data.get("code"))):
                db.execute("UPDATE codes SET tries=tries+1 WHERE email=?", (email,))
                return {"error": "邮箱验证码错误"}, 400
            db.execute("DELETE FROM codes WHERE email=?", (email,))
            if action == "register":
                if user:
                    return {"error": "邮箱已注册，请登录"}, 409
                uid = uuid.uuid4().hex
                db.execute("INSERT INTO users(id,email,password,created,new_member) VALUES(?,?,?,?,1)",
                           (uid, email, generate_password_hash(password), now))
            else:
                if not user:
                    return {"error": "此邮箱尚未注册"}, 400
                uid = user["id"]
                db.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(password), uid))
                db.execute("DELETE FROM sessions WHERE uid=?", (uid,))
        db.execute("DELETE FROM failures WHERE email=?", (email,))
        db.execute("DELETE FROM challenges WHERE email=?", (email,))
        if action == "reset":
            return {"reset": True}
        db.execute('UPDATE users SET last_login=? WHERE id=?',(now,uid))
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), uid, now+SESSION_AGE))
        today=db.execute("SELECT 1 FROM ai_reports WHERE uid=? AND day=?",(uid,china_day(now))).fetchone()
        return dict(token=token, uid=uid,todayReport=bool(today))

    @app.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/v1/<action>")
    def handle(action):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return {"error": "请求格式错误"}, 400
        token = digest(request.headers.get("Authorization", "").removeprefix("Bearer "))
        with closing(sqlite3.connect(database, timeout=12)) as db, db:
            db.row_factory = sqlite3.Row
            if action == "contact":
                return admin_service.public_contact(db)
            claiming = action == "portfolio" and data.get("op") == "claim"
            report_read = action == "reports" and data.get("op","read") == "read"
            news = action == "favorites" and data.get("scope") == "news"
            if news and not data.get("changes"):
                db.execute("BEGIN")
            elif claiming or (action not in ("profile","model","credential","tracking","portfolio") and not report_read):
                db.execute("BEGIN IMMEDIATE")
            now = time.time()
            if action in ("send", "login", "register", "reset"):
                db.execute("DELETE FROM codes WHERE sent<=?", (now-600,))
                db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
                db.execute("DELETE FROM challenges WHERE expires<=?", (now,))
                db.execute("DELETE FROM limits WHERE bucket<?", (int(now//3600),))
                db.execute("DELETE FROM failures WHERE updated<? AND email NOT IN (SELECT email FROM users)", (now-86400,))
                return authenticate(db, action, data, now)
            u = db.execute("SELECT users.* FROM users JOIN sessions ON users.id=sessions.uid "
                           "WHERE token=? AND expires>?", (token, now)).fetchone()
            if not u:
                return {"error": "登录已失效，请重新登录", "expired": True}, 401
            uid = u["id"]
            if u["tier"] == "vip" and u["vip_until"] is not None and u["vip_until"] <= now:
                u = dict(u, tier="normal", vip_until=None)
            if action == "logout":
                db.execute("DELETE FROM sessions WHERE token=?", (token,))
                return {"ok": True}
            if action == "admin":
                return admin_service.manage(db,cipher,u,data)
            if action == "profile":
                return dict(uid=uid, email=u["email"], favorites=json.loads(u["stocks"]), revision=u["revision"],
                            tier=u["tier"], vipUntil=u["vip_until"], gift=admin_service.gift_info(db,u),
                            admin=admin_service.is_admin(db,uid), aiAllowed=admin_service.can_use_ai(db,u),
                            bookmarkRevision=bookmark_revision(db,uid),
                            reportRevision=db.execute("SELECT max(updated) FROM ai_reports WHERE uid=?",(uid,)).fetchone()[0])
            if action=="credential" and not admin_service.can_use_ai(db,u):
                return {"error":"AI 深度报告仅对 VIP 会员开放"},403
            if data.get("uid") != uid:
                return {"error": "账号已切换，请刷新页面"}, 409
            if news:
                return bookmarks(db,cipher,digest,uid,data)
            if claiming:
                return admin_service.claim(db,u,data,now)
            if action == "portfolio":
                return portfolio.handle(db, cipher, uid, data)
            if action == "reports":
                return reports(db,cipher,u,data,now)
            if action == "tracking":
                if u["tier"] != "vip":
                    return {"error":"该功能仅向 VIP 会员开放"},403
                kind = data.get("kind")
                if kind=="flow":
                    from flow_signal import evaluate
                    try:
                        return evaluate(data.get("bars"))
                    except (ValueError,OverflowError):
                        return {"error":"K 线数据无效，请刷新行情"},400
                if kind not in ("sectors","hot","derivatives"):
                    return {"error":"无效追踪类型"},400
                root=Path(os.getenv("GUANLAN_TRACKING_DIR","/var/lib/guanlan-track"))
                try:
                    result=json.loads((root/(kind+".json")).read_text("utf8"))
                    result["stale"]=now-result.get("verified",result["ts"])>(30 if kind=="derivatives" else 6)*3600
                    return result
                except (OSError,ValueError,KeyError):
                    return {"error":"追踪数据正在更新，请稍后重试"},503
            if action == "password":
                current, new = data.get("current"), data.get("password")
                if not isinstance(new, str) or not 8 <= len(new.strip()) or len(new)>128:
                    return {"error":"新密码应为 8 至 128 位"},400
                if not isinstance(current,str) or len(current)>128 or not check_password_hash(u["password"],current):
                    return {"error":"当前密码错误"},400
                if current == new:
                    return {"error":"请设置不同的新密码"},400
                db.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(new),uid))
                db.execute("DELETE FROM sessions WHERE uid=?", (uid,))
                db.execute("DELETE FROM codes WHERE email=?", (u["email"],))
                return {"ok":True}
            if action == "favorites":
                items = data.get("favorites")
                if not isinstance(items, list) or len(items)>1000:
                    return {"error": "最多可保存 1000 个自选"}, 400
                stocks = {}
                for item in items:
                    if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                            or not 1 <= len(item["name"]) <= 80 or not isinstance(item.get("code"), str)
                            or not re.fullmatch(r"(?:sh|sz|bj)[0-9]{6}|bk[0-9]{4,5}|us\.[a-z]{1,6}(?:-[a-z])?", item["code"])):
                        return {"error": "自选格式无效"}, 400
                    stocks[item["code"]] = dict(code=item["code"], name=item["name"])
                if data.get("revision") != u["revision"]:
                    return dict(error="自选已更新", conflict=True), 409
                db.execute("UPDATE users SET stocks=?, revision=revision+1 WHERE id=?",
                           (json.dumps(list(stocks.values())), uid))
                return {"revision": u["revision"]+1}
            if action == "save":
                blob = None
                if not data.get("clear"):
                    if not valid_model(data):
                        return {"error": "请填写 HTTPS 接口地址、模型和 API Key"}, 400
                    blob = cipher.encrypt(json.dumps({k:data[k].strip() for k in ("url","model","key")}).encode())
                db.execute("UPDATE users SET model=? WHERE id=?", (blob, uid))
                return {"ready": bool(blob)}
            if action in ("model", "credential"):
                cfg = json.loads(cipher.decrypt(u["model"])) if u["model"] else dict(
                    url="https://api.openai.com/v1", model="gpt-4.1-mini", key="")
                if action == "credential":
                    return cfg
                return dict(url=cfg["url"], model=cfg["model"], ready=bool(cfg["key"]))
            return {"error": "未知操作"}, 404
    return app


if __name__ == "__main__":
    from waitress import serve
    directory = Path(os.getenv("GUANLAN_ACCOUNT_DIR", Path.home()/".guanlan-accounts"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = os.getenv("GUANLAN_ACCOUNT_KEY")
    if not key:
        raise SystemExit("请先设置 GUANLAN_ACCOUNT_KEY，详见 README.md")
    database = directory/"accounts.sqlite3"
    app = create_app(database, key)
    portfolio.start(database, Fernet(key))
    serve(app, host="127.0.0.1", port=8770, threads=8)
