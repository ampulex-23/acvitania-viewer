"""Локальный сервер вьюера: корень = репо (viewer/ + dist/).
   python viewer/serve.py [port]  → http://localhost:8008/viewer/"""
import http.server
import os
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8008

os.chdir(ROOT)
url = f"http://localhost:{PORT}/viewer/"
print(f"serving {ROOT}\n{url}")
try:
    webbrowser.open(url)
except Exception:
    pass


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/viewer/")
            self.end_headers()
            return
        super().do_GET()

    def end_headers(self):
        # вьюер читает живые dist/ и src/ — кэш браузера отключаем совсем
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
