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

def run(to, subject, body):
    if any(c in to + subject for c in "\r\n") or "@" not in to:
        raise ValueError("Provide a single valid recipient and subject")
    from email.utils import parseaddr
    if parseaddr(to)[1] != to or "," in to:
        raise ValueError("Provide a single email address")
    user = _setting("AMCAP_MAIL_USER")
    password = _setting("AMCAP_MAIL_PASSWORD")
    host = os.environ.get("AMCAP_SMTP_HOST", "smtp.gmail.com")
    if host not in ("smtp.gmail.com", "127.0.0.1", "localhost"):
        raise ValueError("Unsupported SMTP host")
    port = int(os.environ.get("AMCAP_SMTP_PORT", "465"))
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = user, to, subject
    message.set_content(body)
    try:
        if host in ("127.0.0.1", "localhost"):
            with smtplib.SMTP(host, port, timeout=30) as client:
                client.send_message(message)
        elif port == 587:
            with smtplib.SMTP(host, port, timeout=30) as client:
                client.ehlo()
                client.starttls()
                client.ehlo()
                client.login(user, password)
                client.send_message(message)
        else:
            with smtplib.SMTP_SSL(host, port, timeout=30) as client:
                client.login(user, password)
                client.send_message(message)
    except smtplib.SMTPServerDisconnected as exc:
        raise RuntimeError(
            "SMTP server closed the connection during login; verify AMCAP_MAIL_USER and your Google App Password in AMCAP_MAIL_PASSWORD (and that AMCAP_SMTP_PORT matches 465/587)."
        ) from exc
    return {"sent":True, "to":to, "subject":subject}
