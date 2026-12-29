# TempMail Studio

**Live Site:** https://local-temp-mail.onrender.com

An automated temporary email generator and real-time OTP receiver built with Python (standard library only, zero external packages) and a web UI.

## Features
1. **Live Internet Mode** (via GuerrillaMail API):
   - Generates a disposable email address with selectable domains.
   - Allows customizing the email username prefix on the fly.
   - Polls automatically every 5 seconds for incoming messages and OTPs.
   - Automatically extracts 4–8 digit OTP codes using regex.
2. **Local Demo / SMTP Mode** (`@local.test`):
   - Works 100% offline for local testing and demonstrations.
   - Includes a **Send Test OTP Email** button in the UI.
   - Runs a local SMTP listener on `127.0.0.1:1025` backed by SQLite (`local_inbox.db`).
3. **Cloud & Search Ready**:
   - Reads `PORT` and `HOST` environment variables (defaults to `127.0.0.1:8765` locally, `0.0.0.0:$PORT` on cloud hosts).
   - Includes `/health` (`GET` and `HEAD`) endpoint for uptime monitoring.
   - Includes `Procfile`, `requirements.txt`, `robots.txt`, `sitemap.xml`, and SEO metadata.

## Security
- Sanitizes incoming email HTML using `DOMParser` (prevents inline script/event-handler XSS).
- Sends `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer` headers.
- Enforces a 64 KB JSON request body limit with strict JSON validation.
- Excludes local SQLite database (`local_inbox.db`) and cache files via `.gitignore`.

## How to Run Locally
```powershell
python server.py
```
Then open: `http://127.0.0.1:8765`

## Sending an Email via Python SMTP (for Local Demo)
```python
import smtplib
from email.message import EmailMessage

msg = EmailMessage()
msg["Subject"] = "Your Login OTP: 482910"
msg["From"] = "auth@university-demo.edu"
msg["To"] = "myname@local.test"
msg.set_content("Your verification code is 482910.")

with smtplib.SMTP("127.0.0.1", 1025) as s:
    s.send_message(msg)
```
