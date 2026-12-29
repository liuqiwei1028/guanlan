"""Account service extensions. Never send configuration secrets to the UI."""
from calendar import monthrange
from datetime import datetime, timedelta, timezone
import os
import re
import time

import requests

SENDER = os.getenv("GUANLAN_RESEND_FROM", "").strip()


def sender_ready():
    return len(SENDER)<=254 and bool(re.fullmatch(r"[A-Za-z0-9._+%-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}",SENDER))


SCHEMA = """
CREATE TABLE IF NOT EXISTS administrators (uid TEXT PRIMARY KEY REFERENCES users(id));
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id=1), resend BLOB, active INTEGER NOT NULL DEFAULT 0,
    vip_only INTEGER NOT NULL DEFAULT 0, changed REAL, version INTEGER NOT NULL DEFAULT 0);
INSERT OR IGNORE INTO settings(id) VALUES(1);
CREATE TABLE IF NOT EXISTS admin_events (
    at REAL NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL, target TEXT);
"""


def initialize(db):
    db.executescript(SCHEMA)
    if not any(row[1] == "contact" for row in db.execute("PRAGMA table_info(settings)")):
        db.execute("ALTER TABLE settings ADD COLUMN contact TEXT NOT NULL DEFAULT ''")
    # Positive values count days, negative values count calendar months, zero pauses claims.
    if not any(row[1] == "gift_days" for row in db.execute("PRAGMA table_info(settings)")):
        db.execute("ALTER TABLE settings ADD COLUMN gift_days INTEGER NOT NULL DEFAULT -1")
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    for name, spec in (("tier","TEXT NOT NULL DEFAULT 'normal' CHECK (tier IN ('normal','vip'))"),
                       ("vip_until","REAL"), ("gift_claimed","REAL"), ("new_member","INTEGER NOT NULL DEFAULT 0"),
                       ("created","REAL"), ("last_login","REAL")):
        if name not in columns:
            db.execute(f"ALTER TABLE users ADD COLUMN {name} {spec}")


def expiration(now, duration):
    if duration == "long":
        return None
    if duration == "7d":
        return now + 7*86400
    dt = datetime.fromtimestamp(now, timezone(timedelta(hours=8)))
    year, month = divmod(dt.month-1 + int(duration[:-1]), 12)
    year += dt.year
    month += 1
    return dt.replace(year=year, month=month, day=min(dt.day, monthrange(year,month)[1])).timestamp()


def gift_info(db, user):
    days = db.execute("SELECT gift_days FROM settings WHERE id=1").fetchone()[0]
    return dict(days=days, eligible=bool(user["new_member"]), claimed=user["gift_claimed"])


def claim(db, user, data, now):
    gift = gift_info(db, user)
    if not gift["eligible"] or gift["claimed"]:
        return {"error":"此账号没有可领取的新用户礼包"}, 409
    if not gift["days"] or gift["days"] != data.get("days"):
        return {"error":"礼包设置已变化，请刷新面板"}, 409
    if user["tier"] == "vip" and user["vip_until"] is None:
        return {"error":"已是长期 VIP，无需领取"}, 409
    start = max(now, user["vip_until"] or 0)
    until = (expiration(start, str(-gift["days"])+"m") if gift["days"] < 0
             else start + gift["days"]*86400)
    changed = db.execute("UPDATE users SET tier='vip',vip_until=?,gift_claimed=? "
                         "WHERE id=? AND new_member=1 AND gift_claimed IS NULL", (until,now,user["id"]))
    if not changed.rowcount:
        return {"error":"礼包已领取"}, 409
    return dict(tier="vip", vipUntil=until, aiAllowed=True, gift=dict(gift,claimed=now))


def public_contact(db):
    return {"contact": db.execute("SELECT contact FROM settings WHERE id=1").fetchone()[0]}


def valid_contact(address):
    if len(address) > 254 or address.startswith(".") or ".." in address:
        return False
    local, _, domain = address.partition("@")
    return (not local.endswith(".") and re.fullmatch(r"[A-Za-z0-9._+%-]{1,64}", local)
            and re.fullmatch(r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}", domain))


def is_admin(db, uid):
    return db.execute("SELECT 1 FROM administrators WHERE uid=?", (uid,)).fetchone() is not None


def can_use_ai(db, user):
    return (user["tier"] == "vip" or is_admin(db, user["id"]) or
            not db.execute("SELECT vip_only FROM settings WHERE id=1").fetchone()[0])


class DeliveryError(Exception):
    pass


def resend(key, email, subject, text):
    if not sender_ready():
        raise DeliveryError("请在账号服务配置 GUANLAN_RESEND_FROM 发件邮箱")
    try:
        response = requests.post("https://api.resend.com/emails",
            headers={"Authorization":"Bearer "+key, "User-Agent":"Guanlan/2.1"},
            json={"from":f"观澜投研 <{SENDER}>", "to":[email], "subject":subject, "text":text},
            timeout=(4, 12), allow_redirects=False)
        if response.status_code in (401,403,422):
            raise DeliveryError("请检查 API Key 的发信权限、发信域名验证状态和收件地址。")
        if response.status_code == 429:
            raise DeliveryError("Resend 请求受限，请检查额度或稍后重试。")
        if not 200 <= response.status_code < 300 or not response.json().get("id"):
            raise DeliveryError("Resend 未接受邮件，请查看服务商日志。")
    except (requests.RequestException, ValueError, AttributeError):
        raise DeliveryError("无法连接 Resend 或响应无效，请稍后重试。") from None


def deliver_code(db, cipher, fallback, email, purpose, code):
    cfg = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
    if cfg["changed"] is None:
        return fallback(email, purpose, code)
    if not cfg["active"]:
        raise DeliveryError("验证码发信已暂停")
    action = "注册账号" if purpose == "register" else "重置密码"
    resend(cipher.decrypt(cfg["resend"]).decode(), email, "观澜投研 · "+action,
           f"您正在{action}，验证码为 {code}，10 分钟内有效。请勿转发。如非本人操作，请忽略此邮件。")


def mail_state(cfg):
    return dict(sender=SENDER, configured=bool(cfg["resend"]), enabled=bool(cfg["active"]),
                changed=cfg["changed"], version=cfg["version"])


def manage(db, cipher, actor, data):
    if not is_admin(db, actor["id"]):
        return {"error":"此账号无管理权限"}, 403
    cfg = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
    op = data.get("op")
    now = time.time()

    def record(event, target=None):
        db.execute("INSERT INTO admin_events VALUES(?,?,?,?)", (now, actor["id"],event,target))

    db.execute("UPDATE users SET tier='normal',vip_until=NULL WHERE tier='vip' AND vip_until<=?",(now,))
    if op == "gift":
        days = data.get("days")
        if type(days) is not int or not (days in (-1,-3,-6,-12) or 0 <= days <= 3650):
            return {"error":"请选择有效的礼包期限"},400
        if cfg["gift_days"] != data.get("previous"):
            return {"error":"礼包已修改，请刷新后重试"},409
        db.execute("UPDATE settings SET gift_days=? WHERE id=1",(days,))
        record("gift_days:"+str(days))
        return dict(days=days)
    if op == "list":
        query = str(data.get("query","")).strip().lower()[:254]
        tier = data.get("tier","")
        if tier not in ("","normal","vip"):
            return {"error":"无效会员等级"},400
        page = data.get("page",1)
        if type(page) is not int or not 1 <= page <= 10000000:
            return {"error":"无效页码"},400
        where = "WHERE (instr(email,?) OR instr(id,?)) AND (?='' OR tier=?)"
        values = (query,query,tier,tier)
        found = db.execute("SELECT COUNT(*) FROM users "+where, values).fetchone()[0]
        total,vip = db.execute("SELECT COUNT(*), COUNT(CASE WHEN tier='vip' THEN 1 END) FROM users").fetchone()
        page = min(page,max(1,(found+19)//20))
        members = db.execute("SELECT id,email,tier,vip_until,created,last_login, EXISTS(SELECT 1 FROM administrators "
                             "WHERE uid=users.id) AS admin FROM users "+where+
                             " ORDER BY created DESC,id LIMIT 20 OFFSET ?",(*values,(page-1)*20))
        return dict(email=actor["email"], users=[dict(u) for u in members], count=found,
                    page=page,total=total,vip=vip,mail=mail_state(cfg),vipOnly=bool(cfg["vip_only"]),
                    contact=cfg["contact"], giftDays=cfg["gift_days"])
    if op == "contact":
        value = data.get("contact")
        if not isinstance(value, str) or (value.strip() and not valid_contact(value.strip())):
            return {"error":"请输入有效的联系邮箱"}, 400
        if cfg["contact"] != data.get("previous"):
            return {"error":"联系邮箱已被修改，请刷新后重试"}, 409
        db.execute("UPDATE settings SET contact=? WHERE id=1", (value.strip(),))
        record("contact:update" if value.strip() else "contact:clear")
        return public_contact(db)
    if op == "tier":
        tier = data.get("tier")
        if tier not in ("normal","vip") or not isinstance(data.get("target"),str):
            return {"error":"请选择用户及有效等级"},400
        duration = data.get("duration","long")
        if duration not in ("7d","1m","3m","6m","12m","long"):
            return {"error":"请选择有效的 VIP 时长"},400
        until = expiration(now,duration) if tier=="vip" else None
        previous = data.get("previousUntil")
        if previous is not None and type(previous) not in (float,int):
            return {"error":"无效的到期时间"},400
        changed = db.execute("UPDATE users SET tier=?,vip_until=? WHERE id=? AND tier=? AND vip_until IS ?",
                             (tier,until,data["target"],str(data.get("previous")),previous))
        if not changed.rowcount:
            return {"error":"用户或会员等级已变更，请刷新后重试"},409
        record("tier:"+tier+":"+duration,data["target"])
        return dict(ok=True)
    if op == "policy" and type(data.get("vipOnly")) is bool:
        db.execute("UPDATE settings SET vip_only=? WHERE id=1",(data["vipOnly"],))
        record("vip_only:"+str(data["vipOnly"]))
        return dict(ok=True)
    if op in ("mail","test"):
        if cfg["version"] != data.get("version"):
            return {"error":"配置已变更，请刷新页面后重试"},409
        key = data.get("key","")
        if not isinstance(key,str) or (key and not re.fullmatch(r"re_[a-zA-Z0-9_-]{8,250}",key)):
            return {"error":"请检查 Resend API Key 格式，应以 re_ 开头"},400
        if (op=="test" or data.get("enabled") is True) and not sender_ready():
            return {"error":"请在账号服务配置 GUANLAN_RESEND_FROM 发件邮箱"},400
        if op=="test":
            recipient = str(data.get("recipient","")).strip()
            if not re.fullmatch(r"[A-Za-z0-9._+%-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}",recipient) or len(recipient)>254:
                return {"error":"请输入有效的收件邮箱"},400
            if not key and not cfg["resend"]:
                return {"error":"请先填写 API Key"},400
            recent = db.execute("SELECT MAX(at) FROM admin_events WHERE event='test' AND actor=?",
                                (actor["id"],)).fetchone()[0]
            if recent and now-recent<10:
                return {"error":"请间隔 10 秒再测试"},429
            record("test")
            db.commit()
            try:
                resend(key or cipher.decrypt(cfg["resend"]).decode(),recipient,
                       "观澜投研 · 发信测试","这是一封来自观澜投研管理后台的测试邮件。收到即表示该邮箱可以接收发信。")
            except DeliveryError as err:
                return {"error":str(err)},502
            return dict(ok=True)
        active = data.get("enabled")
        if type(active) is not bool:
            return {"error":"请指定启用状态"},400
        blob = cipher.encrypt(key.encode()) if key else cfg["resend"]
        if data.get("remove") is True:
            blob = None
        if active and not blob:
            return {"error":"启用发信需要 API Key"},400
        db.execute("UPDATE settings SET resend=?,active=?,changed=?,version=version+1 WHERE id=1",
                   (blob,active,now))
        record("mail:enabled" if active else "mail:disabled")
        return dict(mail=mail_state(db.execute("SELECT * FROM settings WHERE id=1").fetchone()))
    return {"error":"无效操作"},400
