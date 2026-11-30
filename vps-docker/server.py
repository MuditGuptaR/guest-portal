import os
import secrets
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
GUEST_PIN = os.environ.get("GUEST_PIN", "2026")
API_SECRET = os.environ.get("API_SECRET", "change_this_router_secret")
PORTAL_FILE = os.environ.get("PORTAL_FILE", "/app/guest_portal.html")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return  # keep container logs quiet

    def _send(self, code, content_type, body):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if parsed.path in ("/", "/portal"):
            try:
                with open(PORTAL_FILE, "r", encoding="utf-8") as f:
                    self._send(200, "text/html; charset=utf-8", f.read())
            except FileNotFoundError:
                self._send(404, "text/plain", "guest_portal.html not found")
            return

        if parsed.path == "/api/pin":
            secret = params.get("secret", [""])[0]
            if not secrets.compare_digest(secret, API_SECRET):
                self._send(403, "text/plain", "forbidden")
                return
            self._send(200, "text/plain; charset=utf-8", GUEST_PIN)
            return

        self._send(404, "text/plain", "not found")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
