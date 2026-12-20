"""Hosted dashboard entry point. Run behind the www virtual host on loopback."""
import ipaddress
import json
import socket
import ssl
from threading import Thread
from urllib.parse import urlsplit

import urllib3


def completion(url, cfg, context, prompt):
    # Resolve once, reject non-public destinations and pin TLS to the checked IP.
    parsed = urlsplit(url)
    host = parsed.hostname
    if (parsed.scheme != "https" or parsed.port not in (None, 443) or not host
            or parsed.username or parsed.password or parsed.fragment or parsed.query
            or "\\" in url or "%" in host):
        raise ValueError("Invalid endpoint")
    host = host.encode("idna").decode("ascii")
    addresses = [ipaddress.ip_address(ai[4][0]) for ai in
                 socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)]
    if not addresses or any(not a.is_global or a.is_multicast or a.is_reserved for a in addresses):
        raise ValueError("Public HTTPS endpoint required")
    dest = min(addresses, key=lambda a:a.version)
    payload = json.dumps({"model":cfg["model"], "messages":[{"role":"system","content":prompt},
                          {"role":"user","content":json.dumps(context,ensure_ascii=False)}]})
    with urllib3.HTTPSConnectionPool(str(dest), port=443, server_hostname=host, assert_hostname=host,
                                     ssl_context=ssl.create_default_context(), timeout=urllib3.Timeout(connect=8,read=105)) as pool:
        response = pool.urlopen("POST", parsed.path or "/", body=payload.encode(),
            headers={"Host":host, "Authorization":"Bearer "+cfg["key"], "Content-Type":"application/json",
                     "Accept-Encoding":"identity"}, redirect=False, retries=False, preload_content=False)
        try:
            if response.status != 200:
                raise ValueError("Provider error")
            choice = json.loads(response.read(2_000_000))["choices"][0]
        finally:
            response.close()
    content = choice["message"]["content"]
    if not isinstance(content,str) or not content.strip():
        raise ValueError("Empty reply")
    if choice.get("finish_reason") == "length":
        content += "\n\n【模型输出达到长度上限，报告未完整生成。】"
    return content.strip()


if __name__ == "__main__":
    from waitress import serve
    import app
    if not app.PUBLIC_HOST:
        raise SystemExit("GUANLAN_PUBLIC_HOST required")
    Thread(target=app.warmup,daemon=True).start()
    serve(app.app, host="127.0.0.1", port=8768, threads=12, channel_timeout=240,
          max_request_body_size=1048576, expose_tracebacks=False)
