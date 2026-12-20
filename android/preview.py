"""Short-lived local display test. Read only; not packaged or used on device."""
from check_apk import unpack,apk
from pathlib import Path
from tempfile import TemporaryDirectory
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from zipfile import ZipFile
import time
from urllib.parse import urlsplit

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.headers.get('Host')!='127.0.0.1:18768':
            self.send_error(403);return
        u=urlsplit(self.path)
        if u.path=='/':
            urls=['home','weekly/bond','micro'] if u.query!='alt' else ['review','funds','macro']
            data=('<style>body{display:flex;gap:10px;background:#dde3ef}iframe{border:0;flex-shrink:0}</style>'+
                  ''.join(f'<iframe width=390 height=844 src="/static/index.html#{r}"></iframe>' for r in urls)).encode()
            mime='text/html'
        elif u.path.startswith('/static/') and 'assets'+u.path in a.namelist():
            data=a.read('assets'+u.path)
            mime={'.svg':'image/svg+xml','.js':'application/javascript','.html':'text/html','.css':'text/css'}[Path(u.path).suffix]
        elif u.path.startswith('/api/'):
            data=phone.call(self.path[5:],None).encode()
            mime='application/json'
        else:self.send_error(404);return
        self.send_response(200)
        self.send_header('Content-Type',mime+'; charset=UTF-8')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

with TemporaryDirectory() as tmp, ZipFile(apk) as a:
    phone=unpack(Path(tmp))
    with ThreadingHTTPServer(('127.0.0.1',18768),Handler) as svr:
        svr.timeout=1
        stop=time.monotonic()+350
        print('Ready http://127.0.0.1:18768/',flush=True)
        while time.monotonic()<stop:svr.handle_request()
