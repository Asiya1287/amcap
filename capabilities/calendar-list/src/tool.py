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

def run(time_min, time_max, limit=20):
    if not 1 <= limit <= 100: raise ValueError("limit must be between 1 and 100")
    query = urlencode({"timeMin":time_min,"timeMax":time_max,"maxResults":limit,"singleEvents":"true","orderBy":"startTime"})
    data = _request("/calendars/primary/events?" + query)
    return {"events":[{k:e.get(k) for k in ("id","summary","start","end","htmlLink")} for e in data.get("items",[])], "has_more":bool(data.get("nextPageToken"))}
