import email
import imaplib
import os
import smtplib
from email.message import EmailMessage
from email.policy import default
from email.header import decode_header, make_header

def _setting(name):
    value = os.environ.get(name)
    if not value:
        raise ValueError("Missing required configuration: " + name)
    return value

def _imap():
    host = os.environ.get("AMCAP_IMAP_HOST", "imap.gmail.com")
    if host not in ("imap.gmail.com", "127.0.0.1", "localhost"):
        raise ValueError("Unsupported IMAP host")
    port = int(os.environ.get("AMCAP_IMAP_PORT", "993"))
    client = imaplib.IMAP4(host, port, timeout=30) if host in ("127.0.0.1", "localhost") else imaplib.IMAP4_SSL(host, port, timeout=30)
    try:
        client.login(_setting("AMCAP_MAIL_USER"), _setting("AMCAP_MAIL_PASSWORD"))
    except Exception:
        client.shutdown()
        raise
    return client

def _quote(value):
    if any(c in value for c in "\r\n"):
        raise ValueError("Invalid mail search value")
    return '"' + value.replace("\\", "\\\\").replace('"', '\"') + '"'

def _header(value):
    return str(make_header(decode_header(value or "")))

def _message_id(value):
    if not value.isascii() or not value.isdigit() or int(value) < 1:
        raise ValueError("Message ID must be a positive IMAP UID")
    return value

def run(query, limit=10):
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    client = _imap()
    try:
        status, _ = client.select("INBOX", readonly=True)
        if status != "OK": raise ValueError("Cannot open inbox")
        status, data = client.uid("search", None, "TEXT", _quote(query))
        if status != "OK": raise ValueError("Mail search failed")
        results = []
        for uid in reversed((data[0] or b"").split()[-limit:]):
            status, parts = client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            if status != "OK": continue
            raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
            if raw is None: continue
            msg = email.message_from_bytes(raw, policy=default)
            results.append({"uid":uid.decode(), "from":_header(msg["From"]), "subject":_header(msg["Subject"]), "date":str(msg["Date"] or "")})
        return {"messages":results}
    finally:
        client.logout()
