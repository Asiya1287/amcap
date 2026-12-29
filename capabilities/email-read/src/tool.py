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

def run(uid):
    uid = _message_id(uid)
    client = _imap()
    try:
        status, _ = client.select("INBOX", readonly=True)
        if status != "OK": raise ValueError("Cannot open inbox")
        status, parts = client.uid("fetch", uid, "(BODY.PEEK[]<0.65536>)")
        raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
        if status != "OK" or raw is None: raise ValueError("Message not found")
        msg = email.message_from_bytes(raw, policy=default)
        body = msg.get_body(preferencelist=("plain", "html")) if msg.is_multipart() else msg
        content = body.get_content() if body and body.get_content_maintype() == "text" else ""
        return {"uid":uid, "from":_header(msg["From"]), "subject":_header(msg["Subject"]), "date":str(msg["Date"] or ""), "body":str(content)[:20000], "possibly_truncated":len(raw)>=65536 or len(str(content))>20000}
    finally:
        client.logout()
