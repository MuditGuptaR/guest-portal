import hashlib
import html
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


ADMIN_STYLE = """
<style>
  :root{--bg:#f4f5f7;--surface:#fff;--field:#f8f9fb;--text:#18181b;--muted:#52525b;--bdr:#e4e4e7;--accent:#0066cc;--ahover:#0052a3;--danger:#dc2626;--ok:#15803d}
  @media(prefers-color-scheme:dark){:root{--bg:#09090b;--surface:#18181b;--field:#27272a;--text:#f4f4f5;--muted:#a1a1aa;--bdr:#27272a;--accent:#3b82f6;--ahover:#2563eb;--danger:#ef4444;--ok:#4ade80}}
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--text);padding:24px 16px;line-height:1.45}
  .wrap{max-width:780px;margin:0 auto;display:grid;gap:18px}
  .card{background:var(--surface);border-radius:14px;padding:22px;border:1px solid var(--bdr)}
  .top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
  h1{font-size:20px;font-weight:650}
  h2{font-size:15px;font-weight:650;margin-bottom:12px}
  .row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  input{height:40px;padding:0 12px;border-radius:9px;border:1px solid var(--bdr);background:var(--field);color:var(--text);font-size:14px;outline:none}
  input:focus{border-color:var(--accent)}
  button{height:40px;padding:0 14px;border:0;border-radius:9px;background:var(--accent);color:#fff;font-size:13px;font-weight:600;cursor:pointer}
  button:hover{background:var(--ahover)}
  button.sec{background:var(--field);color:var(--text);border:1px solid var(--bdr)}
  button.del{background:var(--danger)}
  .pin{font-size:24px;font-weight:700;letter-spacing:.14em;color:var(--accent);padding:6px 12px;background:var(--field);border-radius:8px}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--bdr)}
  th{color:var(--muted);font-weight:600;font-size:12px}
  .badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:var(--field)}
  .msg{font-size:13px;color:var(--ok);margin-bottom:8px}
  .err{color:var(--danger)}
  .scroll{overflow-x:auto}
</style>
"""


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

    def _is_authed(self) -> bool:
        raw = self.headers.get("Cookie", "")
        c = cookies.SimpleCookie()
        c.load(raw)
        m = c.get("portal_admin")
        return bool(m and m.value in SESSIONS)

    def _render_admin_login(self, msg=""):
        err_html = f'<p class="msg err">{html.escape(msg)}</p>' if msg else ""
        page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Portal Admin</title>{ADMIN_STYLE}</head>
        <body><div class="wrap" style="max-width:380px;margin-top:8vh"><div class="card">
        <h1>Portal Admin</h1><p style="color:var(--muted);font-size:13px;margin:6px 0 16px">Sign in to manage Guest PIN and Member accounts.</p>
        {err_html}<form method="POST" action="/admin/login" class="row" style="flex-direction:column;align-items:stretch">
        <input type="password" name="password" placeholder="Admin password" required autofocus>
        <button type="submit">Sign In</button></form></div></div></body></html>"""
        self._send(200, "text/html; charset=utf-8", page)

    def _render_admin(self, msg="", is_err=False):
        with get_db() as conn:
            pin = get_guest_pin(conn)
            users = conn.execute("SELECT id, username, active, created_at FROM users ORDER BY id DESC").fetchall()
            logs = conn.execute("SELECT auth_type, identifier, email, ip, mac, created_at FROM logs ORDER BY id DESC LIMIT 30").fetchall()

        notice = f'<p class="msg {"err" if is_err else ""}">{html.escape(msg)}</p>' if msg else ""
        user_rows = "".join(
            f"""<tr>
              <td><strong>{html.escape(u['username'])}</strong></td>
              <td><span class="badge">{'Active' if u['active'] else 'Disabled'}</span></td>
              <td>
                <form method="POST" action="/admin/action" class="row">
                  <input type="hidden" name="user_id" value="{u['id']}">
                  <button type="submit" name="act" value="toggle" class="sec">{'Disable' if u['active'] else 'Enable'}</button>
                  <button type="submit" name="act" value="delete" class="del">Delete</button>
                </form>
              </td>
            </tr>"""
            for u in users
        ) or '<tr><td colspan="3" style="color:var(--muted)">No member accounts yet.</td></tr>'

        log_rows = "".join(
            f"""<tr>
              <td>{html.escape(l['created_at'])}</td>
              <td><span class="badge">{html.escape(l['auth_type'])}</span></td>
              <td>{html.escape(l['identifier'])}</td>
              <td>{html.escape(l['email'] or '-')}</td>
              <td>{html.escape(l['ip'] or '')}</td>
            </tr>"""
            for l in logs
        ) or '<tr><td colspan="5" style="color:var(--muted)">No logins recorded yet.</td></tr>'

        page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Portal Admin</title>{ADMIN_STYLE}</head>
        <body><div class="wrap">
          <div class="top">
            <h1>Guest Wi-Fi Admin</h1>
            <form method="POST" action="/admin/logout"><button type="submit" class="sec">Log Out</button></form>
          </div>
          {notice}
          <div class="card">
            <h2>Active Guest PIN</h2>
            <div class="row">
              <div class="pin">{html.escape(pin)}</div>
              <form method="POST" action="/admin/action" class="row">
                <input type="text" name="new_pin" placeholder="New PIN" style="width:130px">
                <button type="submit" name="act" value="set_pin">Save PIN</button>
                <button type="submit" name="act" value="random_pin" class="sec">Random 4-Digit</button>
              </form>
            </div>
          </div>
          <div class="card">
            <h2>Add Member Account</h2>
            <form method="POST" action="/admin/action" class="row">
              <input type="text" name="username" placeholder="Username" required>
              <input type="password" name="password" placeholder="Password" required>
              <button type="submit" name="act" value="add_user">Create User</button>
            </form>
          </div>
          <div class="card scroll">
            <h2>Member Accounts</h2>
            <table><thead><tr><th>Username</th><th>Status</th><th>Actions</th></tr></thead><tbody>{user_rows}</tbody></table>
          </div>
          <div class="card scroll">
            <h2>Recent Logins</h2>
            <table><thead><tr><th>Time</th><th>Type</th><th>Name / User</th><th>Email</th><th>IP</th></tr></thead><tbody>{log_rows}</tbody></table>
          </div>
        </div></body></html>"""
        self._send(200, "text/html; charset=utf-8", page)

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
            with get_db() as conn:
                self._send(200, "text/plain; charset=utf-8", get_guest_pin(conn))
            return

        if parsed.path == "/admin":
            if self._is_authed():
                self._render_admin()
            else:
                self._render_admin_login()
            return

        self._send(404, "text/plain", "not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8", errors="ignore")
        form = urllib.parse.parse_qs(body)

        if parsed.path == "/api/verify":
            secret = self.headers.get("X-API-Secret") or params.get("secret", [""])[0]
            if not secrets.compare_digest(secret, API_SECRET):
                self._send(403, "text/plain", "ERR:forbidden")
                return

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
                        "SELECT pw_salt, pw_hash, active FROM users WHERE username=?",
                        (username,),
                    ).fetchone()
                    if not row or not row["active"] or not verify_password(password, row["pw_salt"], row["pw_hash"]):
                        self._send(200, "text/plain", "ERR:Invalid username or password.")
                        return
                    log_auth(conn, "member", username, "", ip, mac)
                    self._send(200, "text/plain", "OK")
                    return

                # Default: Guest PIN mode
                if not username or not email:
                    self._send(200, "text/plain", "ERR:Please enter your name and email.")
                    return
                if not secrets.compare_digest(guestpin, get_guest_pin(conn)):
                    self._send(200, "text/plain", "ERR:Incorrect Guest PIN. Please try again.")
                    return
                log_auth(conn, "pin", username, email, ip, mac)
                self._send(200, "text/plain", "OK")
            return

        if parsed.path == "/admin/login":
            pw = form.get("password", [""])[0]
            if not secrets.compare_digest(pw, ADMIN_PASSWORD):
                self._render_admin_login("Incorrect admin password.")
                return
            token = secrets.token_urlsafe(32)
            SESSIONS.add(token)
            self.send_response(303)
            self.send_header("Location", "/admin")
            self.send_header("Set-Cookie", f"portal_admin={token}; Path=/admin; HttpOnly; SameSite=Lax")
            self.end_headers()
            return

        if parsed.path == "/admin/logout":
            raw = self.headers.get("Cookie", "")
            c = cookies.SimpleCookie()
            c.load(raw)
            m = c.get("portal_admin")
            if m and m.value in SESSIONS:
                SESSIONS.discard(m.value)
            self.send_response(303)
            self.send_header("Location", "/admin")
            self.send_header("Set-Cookie", "portal_admin=; Path=/admin; Max-Age=0")
            self.end_headers()
            return

        if parsed.path == "/admin/action":
            if not self._is_authed():
                self._render_admin_login("Session expired.")
                return

            act = form.get("act", [""])[0]
            with get_db() as conn:
                if act == "set_pin":
                    np = form.get("new_pin", [""])[0].strip()
                    if not np:
                        self._render_admin("Enter a PIN first.", is_err=True)
                        return
                    conn.execute("UPDATE settings SET value=? WHERE key='guest_pin'", (np,))
                    self._render_admin("Guest PIN updated.")
                    return
                if act == "random_pin":
                    rp = f"{random.SystemRandom().randint(1000, 9999)}"
                    conn.execute("UPDATE settings SET value=? WHERE key='guest_pin'", (rp,))
                    self._render_admin(f"Generated new PIN: {rp}")
                    return
                if act == "add_user":
                    u = form.get("username", [""])[0].strip()
                    p = form.get("password", [""])[0]
                    if not u or not p:
                        self._render_admin("Username and password required.", is_err=True)
                        return
                    salt, pwh = hash_password(p)
                    try:
                        conn.execute(
                            "INSERT INTO users (username, pw_salt, pw_hash) VALUES (?, ?, ?)",
                            (u, salt, pwh),
                        )
                        self._render_admin(f"Created user '{u}'.")
                    except sqlite3.IntegrityError:
                        self._render_admin(f"User '{u}' already exists.", is_err=True)
                    return
                if act == "toggle":
                    uid = form.get("user_id", [""])[0]
                    conn.execute("UPDATE users SET active = 1 - active WHERE id=?", (uid,))
                    self._render_admin("User status updated.")
                    return
                if act == "delete":
                    uid = form.get("user_id", [""])[0]
                    conn.execute("DELETE FROM users WHERE id=?", (uid,))
                    self._render_admin("User deleted.")
                    return

        self._send(404, "text/plain", "not found")


if __name__ == "__main__":
    init_db()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
