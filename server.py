import email
import email.policy
import html
import json
import os
import random
import re
import socketserver
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "local_inbox.db"
INDEX_PATH = BASE_DIR / "index.html"

GUERRILLA_API = "https://api.guerrillamail.com/ajax.php"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TempMailStudyProject/1.0"

OTP_PATTERNS = [
    re.compile(r"(?:otp|code|pin|verification|passcode|token|verify)[^\d]{0,25}\b(\d{4,8})\b", re.IGNORECASE),
    re.compile(r"\b(\d{4,8})\b[^\d]{0,25}(?:is your|verification|otp|code|pin)", re.IGNORECASE),
]


def extract_otp(text: str) -> str | None:
    """Extract a likely 4-8 digit OTP code from email text."""
    if not text:
        return None
    clean = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    clean = re.sub(r"<[^>]+>", " ", clean)
    clean = html.unescape(clean)
    for pattern in OTP_PATTERNS:
        match = pattern.search(clean)
        if match:
            return match.group(1)
    for match in re.finditer(r"\b(\d{5,8})\b", clean):
        candidate = match.group(1)
        if not (2020 <= int(candidate) <= 2035):
            return candidate
    return None


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient TEXT NOT NULL,
                sender TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                otp TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_local_message(recipient: str, sender: str, subject: str, body: str) -> dict:
    otp = extract_otp(f"{subject}\n{body}")
    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
    recipient_norm = recipient.strip().lower()
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO messages (recipient, sender, subject, body, otp, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (recipient_norm, sender, subject, body, otp, created_at),
        )
        conn.commit()
        msg_id = cur.lastrowid
    return {
        "id": msg_id,
        "recipient": recipient_norm,
        "sender": sender,
        "subject": subject,
        "body": body,
        "otp": otp,
        "created_at": created_at,
    }


def get_local_messages(recipient: str) -> list[dict]:
    recipient_norm = recipient.strip().lower()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, recipient, sender, subject, body, otp, created_at
            FROM messages
            WHERE recipient = ?
            ORDER BY id DESC
            """,
            (recipient_norm,),
        ).fetchall()
    return [dict(r) for r in rows]


def guerrilla_request(params: dict) -> dict:
    query = urllib.parse.urlencode(params)
    url = f"{GUERRILLA_API}?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


class LocalSMTPHandler(socketserver.StreamRequestHandler):
    """Minimal local SMTP server on port 1025 for testing real SMTP delivery."""

    def handle(self) -> None:
        try:
            self._handle_session()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def _handle_session(self) -> None:
        self.wfile.write(b"220 local.test Simple Study SMTP Ready\r\n")
        sender = "unknown@local.test"
        recipients: list[str] = []
        in_data = False
        data_lines: list[str] = []

        while True:
            raw = self.rfile.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")

            if in_data:
                if line == ".":
                    in_data = False
                    raw_msg = "\n".join(data_lines)
                    parsed = email.message_from_string(raw_msg, policy=email.policy.default)
                    subject = str(parsed.get("Subject", "(No Subject)"))
                    from_hdr = str(parsed.get("From", sender))
                    body = ""
                    if parsed.is_multipart():
                        for part in parsed.walk():
                            if part.get_content_type() == "text/plain":
                                body = part.get_content()
                                break
                    else:
                        body = parsed.get_content() if parsed.get_payload() else raw_msg
                    for rcpt in recipients:
                        save_local_message(rcpt, from_hdr, subject, str(body))
                    data_lines.clear()
                    self.wfile.write(b"250 OK: Message queued\r\n")
                else:
                    if line.startswith(".."):
                        line = line[1:]
                    data_lines.append(line)
                continue

            upper = line.upper()
            if upper.startswith("EHLO") or upper.startswith("HELO"):
                self.wfile.write(b"250-local.test\r\n250 OK\r\n")
            elif upper.startswith("MAIL FROM:"):
                sender = line.split(":", 1)[1].strip().strip("<>")
                self.wfile.write(b"250 OK\r\n")
            elif upper.startswith("RCPT TO:"):
                rcpt = line.split(":", 1)[1].strip().strip("<>")
                recipients.append(rcpt)
                self.wfile.write(b"250 OK\r\n")
            elif upper == "DATA":
                in_data = True
                self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
            elif upper == "QUIT":
                self.wfile.write(b"221 Bye\r\n")
                break
            else:
                self.wfile.write(b"250 OK\r\n")


class ReusableSMTPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


class AppHandler(BaseHTTPRequestHandler):
    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        if length > 65536:
            raise ValueError("Payload too large")
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def log_message(self, format: str, *args) -> None:
        return

    def _send_file(self, path: Path, content_type: str, send_body: bool = True) -> None:
        if not path.is_file():
            self.send_response(404)
            self._send_security_headers()
            self.end_headers()
            return
        content = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self._send_security_headers()
        self.end_headers()
        if send_body:
            self.wfile.write(content)

    def do_HEAD(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            data = json.dumps({"status": "ok"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self._send_security_headers()
            self.end_headers()
            return
        static_routes = {
            "/": (INDEX_PATH, "text/html; charset=utf-8"),
            "/index.html": (INDEX_PATH, "text/html; charset=utf-8"),
            "/robots.txt": (BASE_DIR / "robots.txt", "text/plain; charset=utf-8"),
            "/sitemap.xml": (BASE_DIR / "sitemap.xml", "application/xml; charset=utf-8"),
        }
        if parsed.path in static_routes:
            path, ctype = static_routes[parsed.path]
            self._send_file(path, ctype, send_body=False)
            return
        self.send_response(404)
        self._send_security_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self._send_json(200, {"status": "ok"})
            return

        static_routes = {
            "/": (INDEX_PATH, "text/html; charset=utf-8"),
            "/index.html": (INDEX_PATH, "text/html; charset=utf-8"),
            "/robots.txt": (BASE_DIR / "robots.txt", "text/plain; charset=utf-8"),
            "/sitemap.xml": (BASE_DIR / "sitemap.xml", "application/xml; charset=utf-8"),
        }
        if parsed.path in static_routes:
            path, ctype = static_routes[parsed.path]
            self._send_file(path, ctype, send_body=True)
            return

        if parsed.path == "/api/live/messages":
            qs = urllib.parse.parse_qs(parsed.query)
            sid_token = qs.get("sid_token", [""])[0]
            if not sid_token:
                self._send_json(400, {"error": "sid_token is required"})
                return
            try:
                inbox = guerrilla_request({"f": "get_email_list", "offset": "0", "sid_token": sid_token})
                items = inbox.get("list", [])
                messages = []
                for item in items[:15]:
                    mail_id = item.get("mail_id")
                    body = item.get("mail_excerpt", "")
                    if mail_id:
                        try:
                            full = guerrilla_request(
                                {"f": "fetch_email", "email_id": str(mail_id), "sid_token": sid_token}
                            )
                            body = full.get("mail_body", body)
                        except Exception:
                            pass
                    subject = item.get("mail_subject", "(No Subject)")
                    messages.append(
                        {
                            "id": mail_id,
                            "sender": item.get("mail_from", ""),
                            "subject": subject,
                            "body": body,
                            "otp": extract_otp(f"{subject}\n{body}"),
                            "created_at": item.get("mail_date", ""),
                        }
                    )
                self._send_json(200, {"messages": messages})
            except Exception as exc:
                self._send_json(502, {"error": f"Live API error: {exc}"})
            return

        if parsed.path == "/api/local/messages":
            qs = urllib.parse.parse_qs(parsed.query)
            email_addr = qs.get("email", [""])[0]
            if not email_addr:
                self._send_json(400, {"error": "email is required"})
                return
            self._send_json(200, {"messages": get_local_messages(email_addr)})
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        try:
            body = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": f"Invalid request body: {exc}"})
            return

        if parsed.path == "/api/live/generate":
            try:
                data = guerrilla_request({"f": "get_email_address", "lang": "en"})
                self._send_json(
                    200,
                    {
                        "email": data.get("email_addr"),
                        "sid_token": data.get("sid_token"),
                        "alias": data.get("alias"),
                    },
                )
            except Exception as exc:
                self._send_json(502, {"error": f"Failed to generate live email: {exc}"})
            return

        if parsed.path == "/api/live/rename":
            raw_user = body.get("username", "").strip().split("@", 1)[0]
            username = re.sub(r"[^a-zA-Z0-9._-]", "", raw_user)
            sid_token = body.get("sid_token", "").strip()
            if not username or not sid_token:
                self._send_json(400, {"error": "username and sid_token are required"})
                return
            try:
                data = guerrilla_request(
                    {
                        "f": "set_email_user",
                        "email_user": username,
                        "lang": "en",
                        "sid_token": sid_token,
                    }
                )
                self._send_json(
                    200,
                    {
                        "email": data.get("email_addr"),
                        "sid_token": data.get("sid_token", sid_token),
                    },
                )
            except Exception as exc:
                self._send_json(502, {"error": f"Failed to rename live email: {exc}"})
            return

        if parsed.path == "/api/local/create":
            raw_user = body.get("username", "").strip().split("@", 1)[0]
            username = re.sub(r"[^a-zA-Z0-9._-]", "", raw_user)
            if not username:
                username = f"student{random.randint(1000, 9999)}"
            raw_domain = body.get("domain", "local.test").strip().lstrip("@")
            domain = re.sub(r"[^a-zA-Z0-9.-]", "", raw_domain).lower() or "local.test"
            self._send_json(200, {"email": f"{username.lower()}@{domain}"})
            return

        if parsed.path == "/api/local/simulate":
            recipient = body.get("email", "").strip()
            if not recipient:
                self._send_json(400, {"error": "email is required"})
                return
            otp_code = str(random.randint(100000, 999999))
            msg = save_local_message(
                recipient=recipient,
                sender="noreply@study-portal.edu",
                subject=f"Your Verification OTP Code: {otp_code}",
                body=(
                    f"Hello,\n\n"
                    f"Use the following One-Time Password (OTP) to verify your account:\n\n"
                    f"    {otp_code}\n\n"
                    f"This code expires in 10 minutes.\n"
                ),
            )
            self._send_json(200, {"message": msg})
            return

        self._send_json(404, {"error": "Not found"})


def start_servers(http_port: int = 8765, smtp_port: int = 1025) -> None:
    init_db()
    http_port = int(os.environ.get("PORT", http_port))
    http_host = os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")

    try:
        smtp_server = ReusableSMTPServer(("127.0.0.1", smtp_port), LocalSMTPHandler)
        smtp_thread = threading.Thread(target=smtp_server.serve_forever, daemon=True)
        smtp_thread.start()
        print(f"Local SMTP listener running on 127.0.0.1:{smtp_port}")
    except OSError as exc:
        print(f"Local SMTP listener skipped ({exc})")

    http_server = ThreadingHTTPServer((http_host, http_port), AppHandler)
    print(f"Temp Mail Study Demo running at http://{http_host}:{http_port}")
    http_server.serve_forever()


if __name__ == "__main__":
    start_servers()
