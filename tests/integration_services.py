"""Local mail and calendar fixtures for integration tests."""
import json
import socketserver
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MESSAGE = b"From: sender@example.test\r\nTo: user@example.test\r\nSubject: Project update\r\nDate: Mon, 01 Jan 2024 12:00:00 +0000\r\n\r\nProject is ready.\r\n"

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

class IMAP(socketserver.StreamRequestHandler):
    def send(self, data):
        self.wfile.write(data)
    def handle(self):
        self.send(b"* OK test inbox\r\n")
        for line in self.rfile:
            parts = line.rstrip().split(b" ", 2)
            if len(parts) < 2: break
            tag, command = parts[:2]
            command = command.upper()
            if command == b"CAPABILITY":
                self.send(b"* CAPABILITY IMAP4rev1\r\n")
            elif command in (b"SELECT", b"EXAMINE"):
                self.send(b"* 1 EXISTS\r\n* 0 RECENT\r\n")
            elif command == b"UID":
                action = parts[2].split(b" ", 1)[0].upper()
                if action == b"SEARCH":
                    self.send(b"* SEARCH 42\r\n")
                elif action == b"FETCH":
                    self.send(b"* 1 FETCH (UID 42 BODY[] {" + str(len(MESSAGE)).encode() + b"}\r\n" + MESSAGE + b")\r\n")
            elif command == b"LOGOUT":
                self.send(b"* BYE closing\r\n" + tag + b" OK logout\r\n")
                break
            self.send(tag + b" OK done\r\n")

class SMTP(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 localhost ready\r\n")
        for line in self.rfile:
            command = line.split(b" ",1)[0].strip().upper()
            if command in (b"EHLO", b"HELO"):
                self.wfile.write(b"250 localhost\r\n")
            elif command == b"DATA":
                self.wfile.write(b"354 continue\r\n")
                content = bytearray()
                for part in self.rfile:
                    if part == b".\r\n": break
                    content.extend(part)
                self.server.messages.append(bytes(content))
                self.wfile.write(b"250 accepted\r\n")
            elif command == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                break
            else:
                self.wfile.write(b"250 ok\r\n")

class Calendar(BaseHTTPRequestHandler):
    def reply(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        self.reply({"items":[{"id":"event-1","summary":"Planning","start":{"dateTime":"2025-01-01T10:00:00Z"}}]})
    def do_POST(self):
        event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.events.append(event)
        self.reply(dict(event, id="event-2"))
    def log_message(self, *args): pass

@contextmanager
def services():
    imap = Server(("127.0.0.1", 0), IMAP)
    smtp = Server(("127.0.0.1", 0), SMTP)
    calendar = ThreadingHTTPServer(("127.0.0.1", 0), Calendar)
    smtp.messages, calendar.events = [], []
    servers = (imap, smtp, calendar)
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield {
            "AMCAP_MAIL_USER":"user@example.test", "AMCAP_MAIL_PASSWORD":"test-password",
            "AMCAP_IMAP_HOST":"127.0.0.1", "AMCAP_IMAP_PORT":str(imap.server_address[1]),
            "AMCAP_SMTP_HOST":"127.0.0.1", "AMCAP_SMTP_PORT":str(smtp.server_address[1]),
            "AMCAP_CALENDAR_TOKEN":"test-token", "AMCAP_CALENDAR_URL":f"http://127.0.0.1:{calendar.server_address[1]}",
        }, smtp.messages, calendar.events
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
