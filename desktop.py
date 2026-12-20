"""Windows launcher. The default browser is the app window."""
import ctypes
import os
import sys
import threading
import time
import webbrowser

import requests
from waitress import create_server

import app


def run():
    port = int(os.getenv("MARKET_PORT", "8768"))
    addr = "http://127.0.0.1:"+str(port)+"/"
    open_window = "--serve" not in sys.argv
    try:
        existing = requests.get(addr+"api/health", timeout=1)
        if existing.ok and existing.json().get("app") == "guanlan" and existing.json().get("version")=="2.3.2":
            if open_window:
                webbrowser.open(addr)
            return
    except (ValueError, requests.RequestException):
        pass
    server = create_server(app.app, host="127.0.0.1", port=port, threads=12,
                           channel_timeout=300, expose_tracebacks=False, ident="Guanlan")
    threading.Thread(target=app.warmup, daemon=True).start()

    def idle_check():
        while time.monotonic()-app.last_visit < 600:
            time.sleep(30)
        server.close()

    if open_window:
        threading.Thread(target=idle_check,daemon=True).start()
        webbrowser.open(addr)
    server.run()


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        if "--serve" not in sys.argv and os.name=="nt":
            ctypes.windll.user32.MessageBoxW(0,"启动异常，请确认端口可用且程序所在文件夹可写。\n"+str(exc),"观澜投研",16)
        else:
            raise
