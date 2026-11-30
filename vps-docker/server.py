import hashlib
import json
import os
import random
import secrets
import sqlite3
import urllib.parse
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
INITIAL_PIN = os.environ.get("GUEST_PIN", "2026")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "ChangeMeAdmin123")
API_SECRET = os.environ.get("API_SECRET", "ChangeMeRouterSecret987")
PORTAL_FILE = os.environ.get("PORTAL_FILE", "/app/guest_portal.html")
ADMIN_FILE = os.environ.get("ADMIN_FILE", "/app/admin.html")
ADMIN_CSS_FILE = os.environ.get("ADMIN_CSS_FILE", "/app/admin.css")
ADMIN_JS_FILE = os.environ.get("ADMIN_JS_FILE", "/app/admin.js")
DB_PATH = os.environ.get("DB_PATH", "/app/data/portal.db")

SESSIONS = set()


def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                pw_salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                auth_type TEXT NOT NULL,
                identifier TEXT NOT NULL,
                email TEXT,
                ip TEXT,
                mac TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            )"""
        )
        row = conn.execute("SELECT value FROM settings WHERE key='guest_pin'").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('guest_pin', ?)",
                (INITIAL_PIN,),
            )


def hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    _, computed = hash_password(password, salt_hex)
    return secrets.compare_digest(computed, hash_hex)


def get_guest_pin(conn) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key='guest_pin'").fetchone()
    return row["value"] if row else INITIAL_PIN


def log_auth(conn, auth_type: str, identifier: str, email: str, ip: str, mac: str):
    conn.execute(
        "INSERT INTO logs (auth_type, identifier, email, ip, mac) VALUES (?, ?, ?, ?, ?)",
        (auth_type, identifier[:80], email[:120], ip[:45], mac[:32]),
    )
    conn.execute(
        "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 500)"
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send(self, code, content_type, body, extra_headers=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, code, payload, extra_headers=None):
        self._send(code, "application/json; charset=utf-8", json.dumps(payload), extra_headers)

    def _read_file(self, path, content_type, label):
        try:
            with open(path, "r", encoding="utf-8") as f:
                self._send(200, content_type, f.read())
        except FileNotFoundError:
            self._send(404, "text/plain", f"{label} not found")

    def _is_authed(self) -> bool:
        raw = self.headers.get("Cookie", "")
        c = cookies.SimpleCookie()
        c.load(raw)
        m = c.get("portal_admin")
        return bool(m and m.value in SESSIONS)

    def _read_body(self) -> str:
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length).decode("utf-8", errors="ignore")

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if parsed.path in ("/", "/portal"):
            self._read_file(PORTAL_FILE, "text/html; charset=utf-8", "guest_portal.html")
            return

        if parsed.path == "/admin":
            self._read_file(ADMIN_FILE, "text/html; charset=utf-8", "admin.html")
            return

        if parsed.path == "/admin/admin.css":
            self._read_file(ADMIN_CSS_FILE, "text/css; charset=utf-8", "admin.css")
            return

        if parsed.path == "/admin/admin.js":
            self._read_file(ADMIN_JS_FILE, "application/javascript; charset=utf-8", "admin.js")
            return

        if parsed.path == "/api/pin":
            secret = params.get("secret", [""])[0]
            if not secrets.compare_digest(secret, API_SECRET):
                self._send(403, "text/plain", "forbidden")
                return
            with get_db() as conn:
                self._send(200, "text/plain; charset=utf-8", get_guest_pin(conn))
            return

        if parsed.path == "/admin/api/state":
            if not self._is_authed():
                self._send_json(401, {"error": "Unauthorized"})
                return
            with get_db() as conn:
                pin = get_guest_pin(conn)
                users = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id, username, active, created_at FROM users ORDER BY id DESC"
                    ).fetchall()
                ]
                logs = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT auth_type, identifier, email, ip, mac, created_at FROM logs ORDER BY id DESC LIMIT 100"
                    ).fetchall()
                ]
            self._send_json(200, {"pin": pin, "users": users, "logs": logs})
            return

        self._send(404, "text/plain", "not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        raw_body = self._read_body()

        if parsed.path == "/api/verify":
            secret = self.headers.get("X-API-Secret") or params.get("secret", [""])[0]
            if not secrets.compare_digest(secret, API_SECRET):
                self._send(403, "text/plain", "ERR:forbidden")
                return
            form = urllib.parse.parse_qs(raw_body)
            mode = form.get("mode", ["pin"])[0]
            username = form.get("username", [""])[0].strip()
            email = form.get("emailaddress", [""])[0].strip()
            guestpin = form.get("guestpin", [""])[0].strip()
            password = form.get("password", [""])[0]
            ip = form.get("ip", [""])[0]
            mac = form.get("mac", [""])[0]

            with get_db() as conn:
                if mode == "member":
                    if not username or not password:
                        self._send(200, "text/plain", "ERR:Enter username and password.")
                        return
                    row = conn.execute(
                        "SELECT pw_salt, pw_hash, active FROM users WHERE LOWER(username)=LOWER(?)",
                        (username,),
                    ).fetchone()
                    if not row or not row["active"] or not verify_password(password, row["pw_salt"], row["pw_hash"]):
                        self._send(200, "text/plain", "ERR:Invalid username or password.")
                        return
                    log_auth(conn, "member", username, "", ip, mac)
                    self._send(200, "text/plain", "OK")
                    return

                if not username or not email:
                    self._send(200, "text/plain", "ERR:Please enter your name and email.")
                    return
                if not secrets.compare_digest(guestpin, get_guest_pin(conn)):
                    self._send(200, "text/plain", "ERR:Incorrect Guest PIN. Please try again.")
                    return
                log_auth(conn, "pin", username, email, ip, mac)
                self._send(200, "text/plain", "OK")
            return

        try:
            data = json.loads(raw_body) if raw_body else {}
        except json.JSONDecodeError:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        if parsed.path == "/admin/api/login":
            pw = str(data.get("password", ""))
            if not secrets.compare_digest(pw, ADMIN_PASSWORD):
                self._send_json(401, {"error": "Incorrect admin password."})
                return
            token = secrets.token_urlsafe(32)
            SESSIONS.add(token)
            self._send_json(
                200,
                {"ok": True},
                [("Set-Cookie", f"portal_admin={token}; Path=/admin; HttpOnly; SameSite=Lax")],
            )
            return

        if parsed.path == "/admin/api/logout":
            raw = self.headers.get("Cookie", "")
            c = cookies.SimpleCookie()
            c.load(raw)
            m = c.get("portal_admin")
            if m:
                SESSIONS.discard(m.value)
            self._send_json(
                200,
                {"ok": True},
                [("Set-Cookie", "portal_admin=; Path=/admin; Max-Age=0")],
            )
            return

        if not self._is_authed():
            self._send_json(401, {"error": "Unauthorized"})
            return

        if parsed.path == "/admin/api/pin":
            action = data.get("action", "set")
            if action == "random":
                new_pin = f"{random.SystemRandom().randint(1000, 9999)}"
            else:
                new_pin = str(data.get("pin", "")).strip()
                if not new_pin:
                    self._send_json(400, {"error": "PIN cannot be empty."})
                    return
            with get_db() as conn:
                conn.execute("UPDATE settings SET value=? WHERE key='guest_pin'", (new_pin,))
            self._send_json(200, {"pin": new_pin})
            return

        if parsed.path == "/admin/api/users":
            action = data.get("action")
            with get_db() as conn:
                if action == "create":
                    u = str(data.get("username", "")).strip()
                    p = str(data.get("password", ""))
                    if not u or not p:
                        self._send_json(400, {"error": "Username and password required."})
                        return
                    if conn.execute("SELECT 1 FROM users WHERE LOWER(username)=LOWER(?)", (u,)).fetchone():
                        self._send_json(409, {"error": f"User '{u}' already exists."})
                        return
                    salt, pwh = hash_password(p)
                    try:
                        conn.execute(
                            "INSERT INTO users (username, pw_salt, pw_hash) VALUES (?, ?, ?)",
                            (u, salt, pwh),
                        )
                    except sqlite3.IntegrityError:
                        self._send_json(409, {"error": f"User '{u}' already exists."})
                        return
                    self._send_json(200, {"ok": True})
                    return

                uid = data.get("id")
                if action == "toggle":
                    conn.execute("UPDATE users SET active = 1 - active WHERE id=?", (uid,))
                    self._send_json(200, {"ok": True})
                    return
                if action == "reset_password":
                    p = str(data.get("password", ""))
                    if not p:
                        self._send_json(400, {"error": "Password cannot be empty."})
                        return
                    salt, pwh = hash_password(p)
                    conn.execute("UPDATE users SET pw_salt=?, pw_hash=? WHERE id=?", (salt, pwh, uid))
                    self._send_json(200, {"ok": True})
                    return
                if action == "delete":
                    conn.execute("DELETE FROM users WHERE id=?", (uid,))
                    self._send_json(200, {"ok": True})
                    return

            self._send_json(400, {"error": "Invalid action."})
            return

        self._send_json(404, {"error": "Not found"})


if __name__ == "__main__":
    init_db()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
