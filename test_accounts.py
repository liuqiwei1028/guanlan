"""Run with requirements-server.txt. No outbound mail or live credentials."""
import json
import sqlite3
import secrets
from contextlib import closing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

import app
import account_client
from android import phone

try:
    import account_server as server
except ModuleNotFoundError as err:
    if err.name not in ("cryptography", "PIL"):
        raise
    raise unittest.SkipTest("Install requirements-server.txt for account tests") from err


class Accounts(unittest.TestCase):
    email = "investor@example.org"
    password = secrets.token_urlsafe(18)
    alternate = secrets.token_urlsafe(18)

    def setUp(self):
        where = TemporaryDirectory()
        self.addCleanup(where.cleanup)
        self.home = Path(where.name)
        self.messages = []
        self.service = server.create_app(self.home/"db", server.Fernet.generate_key(),
                                         lambda *args:self.messages.append(args)).test_client()

    def call(self, action, token="", **kw):
        return self.service.post("/v1/"+action, json=kw, headers={"Authorization":"Bearer "+token})

    def send(self, purpose="register", email=None):
        result = self.call("send", email=email or self.email, purpose=purpose)
        self.assertEqual(result.status_code, 200)
        self.assertNotIn(self.messages[-1][-1], result.text)
        return self.messages[-1][-1]

    def register(self, email=None):
        return self.call("register", email=email or self.email, password=self.password, code=self.send(email=email)).json

    def test_private_report_history(self):
        user=self.register()
        other=self.register("other@example.org")
        uid,token=user['uid'],user['token']
        today=server.china_day(server.time.time())
        old='2020-01-02'
        def report(day=today,**kw):
            return self.call("reports",token,uid=uid,date=day,**kw)
        self.assertEqual(self.call("reports",uid=uid,date=today).status_code,401)
        self.assertEqual(report("2025-02-29").status_code,400)
        self.assertEqual(report("2099-01-01").status_code,400)
        with closing(sqlite3.connect(self.home/'db')) as db,db:
            db.execute("UPDATE users SET tier='vip' WHERE id=?",(uid,))
        def store(text,op='save',day=today,**kw):
            return report(day,op=op,content=text,source='model',**kw)
        self.assertEqual(store(' ').status_code,400)
        self.assertTrue(store('archive',day=old,op='import').json['saved'])
        first=store('private report').json
        self.assertTrue(first['saved'])
        self.assertFalse(store('stale','import').json['saved'])
        self.assertFalse(store('stale','retry',previous=0).json['saved'])
        self.assertEqual(report(old,latest=True).json['report']['content'],'private report')
        self.assertTrue(store('next version','retry',previous=first['updated']).json['saved'])
        self.assertTrue(store('updated content').json['saved'])
        with closing(sqlite3.connect(self.home/'db')) as db:
            payload=db.execute("select payload from ai_reports where day=?",(today,)).fetchone()[0]
            self.assertNotIn(b'updated content',payload)
        self.assertEqual(report().json['dates'],[today,old])
        self.assertEqual(report(old).json['report']['content'],'archive')
        self.assertEqual(self.call('reports',other['token'],uid=uid,date=today).status_code,409)
        self.assertEqual(self.call('reports',other['token'],uid=other['uid'],date=today).json['dates'],[])
        login=self.call("login",email=self.email,password=self.password).json
        self.assertTrue(login['todayReport'])
        self.assertEqual(self.call('reports',login['token'],uid=uid,date=today).json['report']['content'],'updated content')

    def test_tracking_requires_current_vip(self):
        user=self.register()
        token=user["token"]
        uid=self.call("profile",token).json["uid"]
        (self.home/"hot.json").write_text('{"ts":0,"items":[1]}',encoding="utf8")
        def check(kind="hot"):
            return self.call("tracking",token,uid=uid,kind=kind,tier="vip")
        with patch.dict(os.environ,GUANLAN_TRACKING_DIR=str(self.home)), closing(sqlite3.connect(self.home/"db")) as db:
            self.assertEqual(self.call("tracking",uid=uid,kind="hot").status_code,401)
            with db:
                db.execute("INSERT INTO administrators VALUES(?)",(uid,))
            self.assertEqual(check().status_code,403)
            with db:
                db.execute("UPDATE users SET tier='vip' WHERE id=?",(uid,))
            self.assertEqual(check().json["items"],[1])
            self.assertTrue(check().json["stale"])
            self.assertEqual(check("../hot").status_code,400)
            self.assertEqual(check("sectors").status_code,503)
            self.assertEqual(self.call("tracking",token,uid="other",kind="hot").status_code,409)
            with db:
                db.execute("UPDATE users SET tier='normal' WHERE id=?",(uid,))
            self.assertEqual(check().status_code,403)

    def test_vip_contracts_flow_and_us_sync(self):
        token=self.register()["token"]
        uid=self.call("profile",token).json["uid"]
        stocks=[dict(code="us.brk-b",name="Berkshire"),dict(code="us.aapl",name="Apple")]
        self.assertEqual(self.call("favorites",token,uid=uid,revision=0,favorites=stocks).status_code,200)
        self.assertEqual(self.call("profile",token).json["favorites"],stocks)
        def query(kind):
            return self.call("tracking",token,uid=uid,kind=kind,bars=[["2026-12-18",2,1,2,20]],tier="vip")
        (self.home/"derivatives.json").write_text('{"ts":0,"items":[1]}',encoding="utf8")
        with patch.dict(os.environ,GUANLAN_TRACKING_DIR=str(self.home)), closing(sqlite3.connect(self.home/"db")) as db:
            for tier,status in (("normal",403),("vip",200),("normal",403)):
                with db:
                    db.execute("UPDATE users SET tier=? WHERE id=?",(tier,uid))
                for kind in ("flow","derivatives"):
                    self.assertEqual(query(kind).status_code,status)

    def test_time_limits_and_purpose(self):
        with patch("account_server.time.time", return_value=10000) as now:
            code = self.send()
            now.return_value += 59
            limited = self.call("send", email=self.email.upper(), purpose="reset")
            self.assertEqual((limited.status_code, limited.json["retry"]), (429,1))
            now.return_value += 1
            new = self.send("reset")
            params = dict(email=self.email, password=self.password)
            for val in (code, new):
                self.assertEqual(self.call("register", code=val, **params).status_code,400)
            now.return_value += 60
            code = self.send()
            now.return_value += 600
            self.assertEqual(self.call("register", code=code, **params).status_code,400)
            code = self.send()
            now.return_value += 599
            self.assertEqual(self.call("register", code=code, **params).status_code,200)
            self.assertEqual(self.call("register", code=code, **params).status_code,400)

    def test_excessive_wrong_codes(self):
        code = self.send()
        for _ in range(5):
            self.call("register",email=self.email,password=self.password,code="bad")
        self.assertEqual(self.call("register",email=self.email,password=self.password,code=code).status_code,400)

    def test_login_challenge(self):
        u = self.register()
        for i in range(3):
            r = self.call("login",email=self.email,password=self.alternate)
            self.assertEqual("image" in r.json,i==2)
        self.assertTrue(r.json["image"].startswith("data:image/png;base64,"))
        with patch.object(server, "picture", wraps=server.picture) as render:
            auth = dict(email=self.email,password=self.password)
            r = self.call("login", **auth)
            self.assertEqual(r.status_code,400)
            answer = render.call_args.args[0]
            result = self.call("login", **auth, captchaId=r.json["captchaId"], captcha=answer)
            self.assertEqual(u["uid"],result.json["uid"])
            self.assertNotIn("captchaId",self.call("login",email=self.email,password=self.alternate).json)

    def test_reset_revokes_all_sessions(self):
        with patch("account_server.time.time", return_value=20000) as now:
            u = self.register()
            v = self.call("login",email=self.email,password=self.password).json
            now.return_value += 61
            code = self.send("reset")
            r = self.call("reset",email=self.email,password=self.alternate,code=code)
            self.assertTrue(r.json["reset"])
            for account in (u,v):
                self.assertEqual(self.call("profile",account["token"]).status_code,401)
            self.assertEqual(self.call("login",email=self.email,password=self.password).status_code,400)
            self.assertEqual(self.call("login",email=self.email,password=self.alternate).json["uid"],u["uid"])

    def test_web_android_sync(self):
        def request(url,json,headers,**kwargs):
            res=self.service.post("/v1/"+url.split("/")[-1],json=json,headers=headers)
            return Mock(status_code=res.status_code,json=lambda:res.json)
        auth=dict(email=self.email,password=self.password)
        web=app.app.test_client()
        second=self.register("other@example.org")
        with patch.object(account_client.requests,"post",side_effect=request):
            out=web.post("/api/account",json=dict(action="register",**auth,code=self.send()))
            self.assertNotIn("token",out.json)
            uid=out.json["uid"]
            self.assertNotEqual(uid,second["uid"])
            data=dict(uid=uid,action="favorites",revision=0,favorites=[dict(code="sz300750",name="宁德时代")])
            self.assertEqual(web.post("/api/account", json=data).json["revision"],1)
            self.assertEqual(web.post("/api/account", json=data).status_code,409)
            self.assertEqual(self.call("profile",second["token"]).json["favorites"],[])
            cfg=dict(uid=uid,url="https://model.example.org",model="test-model",key=secrets.token_urlsafe(24))
            self.assertTrue(web.post("/api/ai",json=cfg).json["ready"])
            self.assertNotIn(cfg["key"].encode(),(self.home/"db").read_bytes())
            def mobile(path, **kw):
                return json.loads(phone.call(path,json.dumps(kw) if kw else ""))
            with patch.object(phone,"app",app,create=True), patch.dict(os.environ,GUANLAN_ANDROID_HOME=str(self.home)):
                self.assertEqual(mobile("account",action="login",server="https://test.invalid",**auth)["uid"],uid)
                self.assertEqual(mobile("account",action="profile")["favorites"],data["favorites"])
                self.assertEqual(mobile("ai?uid="+uid),dict(ready=True,url=cfg["url"],model=cfg["model"]))
                self.assertEqual(account_client.private("credential",dict(uid=uid))["key"],cfg["key"])
                self.assertFalse(mobile("ai",uid=uid,clear=True)["ready"])
                self.assertTrue(mobile("account",action="logout")["revoked"])
                self.assertIsNone(mobile("account",action="profile")["uid"])
            self.assertFalse(web.get("/api/ai?uid="+uid).json["ready"])
            self.assertEqual(web.post("/api/account",json={"action":"credential","uid":uid}).status_code,400)
            self.assertEqual(web.get("/api/ai?uid="+second["uid"]).status_code,409)

    def test_password_change_revokes_sessions(self):
        u = self.register()
        self.assertEqual(self.call("password",**u,current="bad",password=self.alternate).status_code,400)
        self.assertTrue(self.call("password",**u,current=self.password,password=self.alternate).json["ok"])
        self.assertEqual(self.call("profile",u["token"]).status_code,401)
        self.assertEqual(self.call("login",email=self.email,password=self.alternate).json["uid"],u["uid"])

    def test_public_web_boundaries(self):
        host="www.boxtool.net"
        with patch.object(app,"PUBLIC_HOST",host),patch.dict(os.environ,GUANLAN_PUBLIC_HOST=host):
            client=app.app.test_client()
            base="https://"+host
            def post(path,origin=base):
                return client.post("/api/"+path,base_url=base,json={"action":"profile"},headers={"Origin":origin})
            self.assertEqual(post("account","https://other.invalid").status_code,403)
            self.assertEqual(post("account").json["server"],base)
            self.assertEqual(post("ai").status_code,401)
            self.assertEqual(post("bond-import").status_code,403)
            self.assertEqual(post("report").status_code,401)
            self.assertEqual(client.get("/api/health").status_code,403)

    def admin(self):
        owner = self.register()
        with closing(sqlite3.connect(self.home/"db")) as db, db:
            db.execute("INSERT INTO administrators VALUES(?)",(owner["uid"],))
        return owner["token"]

    def test_admin_access_and_policy(self):
        token = self.admin()
        ordinary = self.register("ordinary@example.org")
        self.assertEqual(self.call("admin",op="list").status_code,401)
        self.assertEqual(self.call("admin",ordinary["token"],op="mail",enabled=True).status_code,403)
        self.assertTrue(self.call("profile",**ordinary).json["aiAllowed"])
        self.assertTrue(self.call("admin",token,op="policy",vipOnly=True).json["ok"])
        self.assertFalse(self.call("profile",**ordinary).json["aiAllowed"])
        self.assertEqual(self.call("credential",**ordinary).status_code,403)
        params=dict(op="tier",target=ordinary["uid"],previous="normal",tier="vip")
        self.assertEqual(self.call("admin",token,**params).status_code,200)
        self.assertEqual(self.call("admin",token,**params).status_code,409)
        self.assertEqual(self.call("admin",ordinary["token"],op="list").status_code,403)
        self.assertEqual(self.call("credential",**ordinary).status_code,200)
        result=self.call("admin",token,op="list",query="ORDINARY",tier="vip").json
        self.assertEqual((result["total"],result["vip"],result["count"]),(2,1,1))
        self.assertNotIn("password",result["users"][0])
        self.assertEqual(self.call("admin",token,op="tier",target=ordinary["uid"],previous="vip",tier="admin").status_code,400)
        self.call("admin",token,op="tier",target=ordinary["uid"],previous="vip",tier="normal")
        self.assertEqual(self.call("credential",**ordinary).status_code,403)

    @patch("admin_service.SENDER","")
    @patch("admin_service.requests.post")
    def test_resend_requires_sender(self, post):
        token=self.admin()
        for op in ("mail","test"):
            res=self.call("admin",token,op=op,version=0,enabled=True,key="re_"+"x"*16,recipient=self.email)
            self.assertEqual(res.status_code,400)
            self.assertIn("GUANLAN_RESEND_FROM",res.json["error"])
        post.assert_not_called()

    @patch("admin_service.SENDER","sender@example.org")
    @patch("admin_service.requests.post")
    def test_resend_with_encrypted_secret(self, post):
        token=self.admin()
        key="re_"+"x"*24
        self.assertEqual(self.call("admin",token,op="mail",enabled=True,version=0).status_code,400)
        response=self.call("admin",token,op="mail",key=key,enabled=True,version=0)
        self.assertTrue(response.json["mail"]["enabled"])
        self.assertNotIn(key,response.text)
        self.assertNotIn(key,self.call("admin",token,op="list").text)
        self.assertNotIn(key.encode(),(self.home/"db").read_bytes())
        post.return_value.status_code=200
        post.return_value.json.return_value={"id":"accepted"}
        for purpose in ("register","reset"):
            recipient=purpose+"@example.org"
            self.assertEqual(self.call("send",email=recipient,purpose=purpose).status_code,200)
            self.assertEqual(post.call_args.args[0],"https://api.resend.com/emails")
            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"],"Bearer "+key)
            msg=post.call_args.kwargs["json"]
            self.assertIn("sender@example.org",msg["from"])
            self.assertEqual(msg["to"],[recipient])
            self.assertRegex(msg["text"],r"[0-9]{6}")
            self.assertEqual(self.call("send",email=recipient,purpose=purpose).status_code,429)
        self.assertEqual(post.call_count,2)
        self.assertEqual(self.call("admin",token,op="test",version=1,recipient=self.email).status_code,200)
        self.assertEqual(self.call("admin",token,op="mail",enabled=False,version=1).status_code,200)
        self.assertEqual(self.call("send",email="paused@example.org",purpose="register").status_code,503)
        self.assertEqual(post.call_count,3)
        self.assertEqual(self.call("admin",token,op="mail",enabled=True,version=2).status_code,200)
        post.return_value.status_code=403
        failure=self.call("send",email="paused@example.org",purpose="register")
        self.assertEqual(failure.status_code,503)
        self.assertNotIn(key,failure.text)
        self.assertFalse(self.call("admin",token,op="mail",remove=True,enabled=False,version=3).json["mail"]["configured"])

    def test_upgrade_legacy_database(self):
        path=self.home/"legacy"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT,password TEXT,stocks TEXT,revision INTEGER,model BLOB)")
            db.execute("INSERT INTO users VALUES('abc','old@example.org','hash','[]',9,NULL)")
        for _ in range(2):
            server.create_app(path,server.Fernet.generate_key())
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT revision,tier FROM users WHERE id='abc'").fetchone(),(9,"normal"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM administrators").fetchone()[0],0)

    def test_no_simulation(self):
        for name in ("weekly","funds"):
            with patch.object(app.research,name,return_value=dict(demo=False)) as getter:
                self.assertFalse(app.app.test_client().get("/api/"+name+"?demo=1").json["demo"])
                getter.assert_called_once_with()
