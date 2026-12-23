"""Transport shared by the local web application and the Android Python bridge."""
from pathlib import Path
import hashlib
import json
import os
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request
import requests

accounts = Blueprint("accounts", __name__)


class AccountError(Exception):
    def __init__(self, body, status=400):
        self.body, self.status = body, status


@accounts.app_errorhandler(AccountError)
def failed(exc):
    return exc.body, exc.status


def default_server():
    return os.getenv("GUANLAN_ACCOUNT_URL", "http://127.0.0.1:8770").rstrip("/")


def phone_file():
    return Path(os.environ["GUANLAN_ANDROID_HOME"])/"account.json"


def cookie():
    return "gl_session_" + hashlib.sha256(default_server().encode()).hexdigest()[:12]


def session():
    if os.getenv("GUANLAN_ANDROID_HOME"):
        path = phone_file()
        return json.loads(path.read_text(encoding="utf8")) if path.exists() else {"server": "https://www.boxtool.net", "token": ""}
    return {"server": default_server(), "token": request.cookies.get(cookie(), "")}


def remember(response, server, token):
    if os.getenv("GUANLAN_ANDROID_HOME"):
        path = phone_file()
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(dict(server=server, token=token)), encoding="utf8")
        temp.replace(path)
    elif token:
        response.set_cookie(cookie(), token, max_age=30*86400, httponly=True, secure=bool(os.getenv("GUANLAN_PUBLIC_HOST")), samesite="Strict", path="/api/")
    else:
        response.delete_cookie(cookie(), path="/api/")
    return response


def remote(action, data, server, token=""):
    try:
        url = urlsplit(server)
        if ((url.scheme != "https" and not (server == "http://127.0.0.1:8770" and not os.getenv("GUANLAN_ANDROID_HOME")))
                or not url.hostname or url.username or url.password or url.query or url.fragment or "\\" in server):
            raise AccountError({"error": "请设置可信的 HTTPS 账号服务地址"})
        headers = {"Authorization": "Bearer "+token} if token else {}
        if os.getenv("GUANLAN_PUBLIC_HOST"):
            headers["X-Real-IP"] = request.headers.get("X-Real-IP", request.remote_addr or "127.0.0.1")
        response = requests.post(server+"/v1/"+action, json=data, headers=headers,
                                 timeout=(4, 6 if action == "profile" else 30), allow_redirects=False)
        result = response.json()
        if not isinstance(result, dict) or not 200 <= response.status_code < 300:
            if isinstance(result, dict) and "error" in result:
                raise AccountError(result, response.status_code)
            raise ValueError()
        return result
    except (requests.RequestException, ValueError):
        raise AccountError({"error": "无法连接账号服务，请检查网络和服务地址"}, 503) from None


def private(action, data):
    current = session()
    if not current["token"]:
        raise AccountError({"error": "请重新登录", "expired": True}, 401)
    return remote(action, data, **current)


@accounts.post("/api/account")
def account():
    data = request.get_json().copy()
    action = data.pop("action", None)
    current = session()
    server = current["server"]
    public = ("https://"+os.environ["GUANLAN_PUBLIC_HOST"]) if os.getenv("GUANLAN_PUBLIC_HOST") else server
    if action == "contact":
        return remote("contact", {}, server)
    if action in ("send", "login", "reset", "register"):
        if os.getenv("GUANLAN_ANDROID_HOME"):
            server = str(data.pop("server", "")).strip().rstrip("/")
        result = remote(action, data, server)
        if action in ("login", "register"):
            token = result.pop("token")
            return remember(jsonify(result), server, token)
        return result
    if action == "logout":
        revoked = True
        if current["token"]:
            try:
                private(action, {})
            except AccountError as exc:
                revoked = exc.status == 401
        return remember(jsonify(revoked=revoked), server, "")
    if action == "profile":
        if not current["token"]:
            return dict(server=public, uid=None, hosted=bool(os.getenv("GUANLAN_PUBLIC_HOST")))
        try:
            return dict(private(action, {}), server=public, hosted=bool(os.getenv("GUANLAN_PUBLIC_HOST")))
        except AccountError as exc:
            if exc.status != 401:
                raise
            return remember(jsonify(server=public, uid=None, hosted=bool(os.getenv("GUANLAN_PUBLIC_HOST")), expired=True), server, "")
    if action in ("favorites", "password", "tracking","reports","portfolio"):
        return private(action, data)
    return {"error": "未知账号操作"}, 400
