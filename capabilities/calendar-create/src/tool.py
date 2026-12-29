import json
import os
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urlparse

def _request(path, body=None):
    token = os.environ.get("AMCAP_CALENDAR_TOKEN")
    if not token: raise ValueError("Missing required configuration: AMCAP_CALENDAR_TOKEN")
    base = os.environ.get("AMCAP_CALENDAR_URL", "https://www.googleapis.com/calendar/v3")
    parsed = urlparse(base)
    if base != "https://www.googleapis.com/calendar/v3" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")):
        raise ValueError("Unsupported calendar endpoint")
    request = Request(base.rstrip("/") + path, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization":"Bearer " + token, "Content-Type":"application/json"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)

def run(summary, start, end, description=""):
    from datetime import datetime
    a, b = datetime.fromisoformat(start.replace("Z","+00:00")), datetime.fromisoformat(end.replace("Z","+00:00"))
    if a.tzinfo is None or b.tzinfo is None or b <= a:
        raise ValueError("Start and end must include time zones and end must follow start")
    event = _request("/calendars/primary/events", {"summary":summary,"description":description,"start":{"dateTime":start},"end":{"dateTime":end}})
    return {k:event.get(k) for k in ("id","summary","start","end","htmlLink")}
