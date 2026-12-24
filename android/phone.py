"""Private in-process transport between the bundled UI and the local Flask handlers."""
from pathlib import Path
import os
import json
from urllib.parse import urlsplit

def initialize(home):
    global app
    root=Path(home)
    os.environ['GUANLAN_ANDROID_HOME']=str(root)
    cert=root/'cacert.pem'
    if cert.exists():
        os.environ['REQUESTS_CA_BUNDLE']=str(cert)
        os.environ['SSL_CERT_FILE']=str(cert)
    import app
    # No network listener: the embedded UI is the only caller.
    return app.resource.__name__

def call(path, payload):
    if payload=="":
        payload=None
    parts=urlsplit(path)
    if parts.scheme or parts.netloc or parts.fragment or not parts.path.isalpha() and parts.path not in ("bond-import","bond-source","world-history"):
        raise ValueError("无效请求")
    if payload is not None:
        if parts.path not in ("account","report","archive","bond-import","bond-source","ai"):
            raise ValueError("无效操作")
        if parts.path=="ai":
            obj=json.loads(payload)
            if not obj.get('clear') and urlsplit(obj.get("url","").strip()).scheme!="https":
                return json.dumps({"error":"手机端请使用 HTTPS 模型接口"},ensure_ascii=False)
    with app.app.test_request_context("/api/"+path,method="POST" if payload is not None else "GET",
            data=payload, content_type="application/json" if payload is not None else None,
            base_url="https://localhost/"):
        response=app.app.full_dispatch_request()
        return response.get_data(as_text=True)
