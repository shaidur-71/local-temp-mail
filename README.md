# TempMail Studio (Study Project)

An automated temporary email generator and OTP receiver built with Python (standard library only, zero external packages) and a web UI.

## Features
1. **Live Internet Mode** (via GuerrillaMail API):
   - Generates a real disposable email address.
   - Allows modifying/customizing the email username prefix on the fly.
   - Polls automatically every 5 seconds for incoming notifications and OTPs.
   - Automatically extracts 4–8 digit OTP codes using regex.
2. **Local Demo / SMTP Mode** (`@local.test`):
   - Works 100% offline for reliable classroom demonstrations.
   - Includes a **Send Test OTP Email** button in the UI.
   - Runs a real local SMTP server on `127.0.0.1:1025` backed by SQLite (`local_inbox.db`).

## How to Run
```powershell
python server.py
```
Then open: `http://127.0.0.1:8765`

## Sending an Email via Python SMTP (for Demo)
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
