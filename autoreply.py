"""Official auto-reply bot for WhatsApp Cloud API and Instagram Messaging API.

Python standard library only. Run:  python autoreply.py

Endpoints:
  GET  /webhook          Meta webhook verification
  POST /webhook          Incoming messages from Meta (signature checked)
  GET  /admin            Control page (fixed messages, away schedule)
  GET  /admin/api/settings, POST /admin/api/settings, GET /admin/api/events

The bot sends fixed text replies only when Away mode is on (or inside the
schedule), and at most once per chat every N hours.
"""

import hashlib
import hmac
import json
import os
import stat as stat_mod
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
SETTINGS_FILE = DATA_DIR / "autoreply.json"
STATE_FILE = DATA_DIR / "autoreply_state.json"
ADMIN_HTML = APP_DIR / "static" / "autoreply.html"

MAX_AGE_SECONDS = 600          # Ignore messages older than this (old backlog).
MAX_SEEN_IDS = 500
DEFAULT_IG_LIMIT = 1000         # Instagram text limit, in bytes (UTF-8).
DEFAULT_WA_LIMIT = 4096         # WhatsApp text limit, in characters.

DEFAULT_SETTINGS = {
    "mode": "off",              # "off" | "away" | "schedule"
    "schedule_start": "22:00",
    "schedule_end": "08:00",
    "days": [0, 1, 2, 3, 4, 5, 6],  # Monday=0 ... Sunday=6
    "cooldown_hours": 4,
    "enabled_whatsapp": True,
    "enabled_instagram": True,
    "whatsapp_message": "Hi! I'm away right now and can't reply. I'll get back to you as soon as I can.",
    "instagram_message": "Hi! I'm away right now and can't reply. I'll get back to you as soon as I can.",
}

EVENTS = deque(maxlen=100)
EVENTS_LOCK = threading.Lock()


# --------------------------------------------------------------------------
# Config and storage
# --------------------------------------------------------------------------

def load_env_file() -> None:
    env_path = APP_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def graph_version() -> str:
    return env("GRAPH_VERSION", "v26.0")


def _ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                settings.update({k: v for k, v in saved.items() if k in DEFAULT_SETTINGS})
        except Exception:
            pass
    return settings


def save_settings(settings: dict) -> None:
    _ensure_data_dir()
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2, ensure_ascii=False), encoding="utf-8")


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("seen", [])
                data.setdefault("last_reply", {})
                return data
        except Exception:
            pass
    return {"seen": [], "last_reply": {}}


_STATE_LOCK = threading.Lock()


def _update_state(func) -> None:
    with _STATE_LOCK:
        state = load_state()
        func(state)
        state["seen"] = state["seen"][-MAX_SEEN_IDS:]
        _ensure_data_dir()
        STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def log_event(platform: str, contact: str, text: str, action: str, reason: str = "") -> None:
    event = {
        "time": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "platform": platform,
        "contact": str(contact),
        "text": (text or "")[:120],
        "action": action,      # replied | skipped | error
        "reason": reason,      # why skipped, or error detail
    }
    with EVENTS_LOCK:
        EVENTS.appendleft(event)
    line = f"[{event['time']}] {platform} {contact} -> {action}"
    if reason:
        line += f" ({reason})"
    print(line, flush=True)


# --------------------------------------------------------------------------
# Away schedule
# --------------------------------------------------------------------------

def _parse_hhmm(value: str):
    try:
        hh, mm = str(value).split(":", 1)
        hh, mm = int(hh), int(mm)
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh * 60 + mm
    except Exception:
        pass
    return None


def in_schedule(now: datetime, start_text: str, end_text: str, days: list) -> bool:
    start = _parse_hhmm(start_text)
    end = _parse_hhmm(end_text)
    if start is None or end is None or start == end:
        return False
    days = [int(d) for d in (days or []) if str(d).isdigit()]
    t = now.hour * 60 + now.minute
    if start < end:
        return start <= t < end and now.weekday() in days
    # Window crosses midnight, for example 22:00 to 08:00.
    if t >= start:
        return now.weekday() in days
    if t < end:
        return ((now.weekday() - 1) % 7) in days
    return False


def is_away(settings: dict, now: datetime = None) -> bool:
    now = now or datetime.now().astimezone()
    mode = settings.get("mode", "off")
    if mode == "away":
        return True
    if mode == "schedule":
        return in_schedule(
            now, settings.get("schedule_start", ""), settings.get("schedule_end", ""), settings.get("days", [])
        )
    return False


# --------------------------------------------------------------------------
# Sending messages
# --------------------------------------------------------------------------

class SendError(Exception):
    pass


def _post_json(url: str, body: dict, token: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err = json.loads(exc.read().decode("utf-8", errors="replace"))
            e = err.get("error", {})
            detail = e.get("message") or str(err)
            if e.get("code"):
                detail = f"code {e.get('code')}: {detail}"
        except Exception:
            pass
        raise SendError(f"Meta API error {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise SendError(f"Cannot reach the Meta API: {exc.reason}") from exc


def send_whatsapp(to: str, text: str, phone_number_id: str = "") -> dict:
    token = env("WHATSAPP_TOKEN")
    phone_id = env("WHATSAPP_PHONE_NUMBER_ID") or phone_number_id
    if not token or not phone_id:
        raise SendError("WHATSAPP_TOKEN or WHATSAPP_PHONE_NUMBER_ID is not set in .env.")
    url = f"https://graph.facebook.com/{graph_version()}/{phone_id}/messages"
    body = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "text",
        "text": {"preview_url": False, "body": text[:DEFAULT_WA_LIMIT]},
    }
    return _post_json(url, body, token)


def send_instagram(igsid: str, text: str) -> dict:
    token = env("IG_ACCESS_TOKEN")
    ig_id = env("IG_USER_ID")
    if not token or not ig_id:
        raise SendError("IG_ACCESS_TOKEN or IG_USER_ID is not set in .env.")
    url = f"https://graph.instagram.com/{graph_version()}/{ig_id}/messages"
    body = {"recipient": {"id": igsid}, "message": {"text": text[:DEFAULT_IG_LIMIT]}}
    return _post_json(url, body, token)


# --------------------------------------------------------------------------
# Webhook handling
# --------------------------------------------------------------------------

def verify_signature(raw_body: bytes, header_value: str) -> bool:
    secret = env("META_APP_SECRET")
    if not secret or not header_value:
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header_value.strip())


def extract_events(payload: dict) -> list:
    """Turn a Meta webhook payload into a list of incoming message events."""
    events = []
    obj = payload.get("object")
    if obj == "whatsapp_business_account":
        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                if value.get("messaging_product") != "whatsapp":
                    continue
                metadata = value.get("metadata") or {}
                phone_id = metadata.get("phone_number_id") or ""
                own_number = metadata.get("display_phone_number") or ""
                for msg in value.get("messages") or []:
                    sender = msg.get("from") or ""
                    mid = msg.get("id") or ""
                    if not sender or not mid:
                        continue
                    if own_number and sender == own_number:
                        continue
                    if msg.get("type") == "reaction":
                        continue
                    events.append({
                        "platform": "whatsapp",
                        "from": sender,
                        "mid": mid,
                        "text": _whatsapp_text(msg),
                        "timestamp": int(msg.get("timestamp") or 0),
                        "phone_number_id": phone_id,
                    })
    elif obj == "instagram":
        for entry in payload.get("entry") or []:
            for item in entry.get("messaging") or []:
                message = item.get("message")
                if not isinstance(message, dict):
                    continue
                if message.get("is_echo"):
                    continue
                sender = (item.get("sender") or {}).get("id") or ""
                recipient = (item.get("recipient") or {}).get("id") or ""
                if not sender or not recipient or sender == recipient:
                    continue
                mid = message.get("mid") or f"ig-{item.get('timestamp')}-{sender}"
                ts_raw = item.get("timestamp") or 0
                ts = int(ts_raw / 1000) if ts_raw > 10_000_000_000 else int(ts_raw)
                events.append({
                    "platform": "instagram",
                    "from": sender,
                    "mid": mid,
                    "text": message.get("text") or "",
                    "timestamp": ts,
                })
    return events


def _whatsapp_text(msg: dict) -> str:
    kind = msg.get("type")
    if kind == "text":
        return (msg.get("text") or {}).get("body", "")
    if kind == "button":
        return (msg.get("button") or {}).get("text", "")
    if kind == "interactive":
        inter = msg.get("interactive") or {}
        for key in ("button_reply", "list_reply"):
            if key in inter:
                return (inter[key] or {}).get("title", "")
    return ""


def process_event(event: dict) -> None:
    settings = load_settings()
    platform = event["platform"]
    contact = event["from"]
    text = event.get("text", "")

    if platform == "whatsapp" and not settings.get("enabled_whatsapp", True):
        log_event(platform, contact, text, "skipped", "WhatsApp replies are turned off")
        return
    if platform == "instagram" and not settings.get("enabled_instagram", True):
        log_event(platform, contact, text, "skipped", "Instagram replies are turned off")
        return

    now = datetime.now().astimezone()
    if not is_away(settings, now):
        log_event(platform, contact, text, "skipped", "not in away time")
        return

    ts = int(event.get("timestamp") or 0)
    age = time.time() - ts if ts > 0 else 0
    if 0 < age > MAX_AGE_SECONDS:
        log_event(platform, contact, text, "skipped", f"message is {int(age / 60)} min old")
        return

    state = load_state()
    if event["mid"] in state.get("seen", []):
        log_event(platform, contact, text, "skipped", "duplicate message")
        return

    cooldown = settings.get("cooldown_hours", 4)
    try:
        cooldown = float(cooldown)
    except (TypeError, ValueError):
        cooldown = 4
    key = f"{platform}:{contact}"
    last = float(state.get("last_reply", {}).get(key, 0) or 0)
    remaining = cooldown * 3600 - (time.time() - last)
    if cooldown > 0 and last > 0 and remaining > 0:
        log_event(platform, contact, text, "skipped", f"already replied recently; wait {int(remaining / 60) + 1} min")
        return

    message = settings.get(f"{platform}_message", "").strip()
    if not message:
        log_event(platform, contact, text, "skipped", "reply message is empty")
        return

    try:
        if platform == "whatsapp":
            send_whatsapp(contact, message, event.get("phone_number_id", ""))
        else:
            send_instagram(contact, message)
    except SendError as exc:
        log_event(platform, contact, text, "error", str(exc))
        return

    def _mark(s):
        if event["mid"] not in s["seen"]:
            s["seen"].append(event["mid"])
        s["last_reply"][key] = time.time()

    _update_state(_mark)
    log_event(platform, contact, text, "replied", "fixed message sent")


def handle_webhook(payload: dict) -> None:
    events = extract_events(payload)
    for event in events:
        try:
            process_event(event)
        except Exception as exc:
            log_event(event.get("platform", "?"), event.get("from", "?"), event.get("text", ""), "error", f"unexpected: {exc}")


# --------------------------------------------------------------------------
# Settings from the control page
# --------------------------------------------------------------------------

def clean_settings(payload: dict, current: dict) -> dict:
    merged = dict(current)
    if payload.get("mode") in ("off", "away", "schedule"):
        merged["mode"] = payload["mode"]
    for key in ("schedule_start", "schedule_end"):
        if key in payload and _parse_hhmm(payload[key]) is not None:
            merged[key] = f"{_parse_hhmm(payload[key]) // 60:02d}:{_parse_hhmm(payload[key]) % 60:02d}"
    if "days" in payload and isinstance(payload["days"], list):
        merged["days"] = sorted({int(d) for d in payload["days"] if str(d).isdigit() and 0 <= int(d) <= 6})
    if "cooldown_hours" in payload:
        try:
            merged["cooldown_hours"] = max(0, min(float(payload["cooldown_hours"]), 168))
        except (TypeError, ValueError):
            pass
    for key in ("enabled_whatsapp", "enabled_instagram"):
        if key in payload:
            merged[key] = bool(payload[key])
    for key in ("whatsapp_message", "instagram_message"):
        if key in payload and isinstance(payload[key], str):
            text = payload[key].strip()
            if key == "instagram_message" and len(text.encode("utf-8")) > DEFAULT_IG_LIMIT:
                text = text.encode("utf-8")[:DEFAULT_IG_LIMIT].decode("utf-8", errors="ignore")
            merged[key] = text[:DEFAULT_WA_LIMIT]
    return merged


def admin_status(settings: dict) -> dict:
    now = datetime.now().astimezone()
    return {
        "away_now": is_away(settings, now),
        "local_time": now.strftime("%A, %Y-%m-%d %H:%M:%S"),
        "timezone": now.tzname() or "",
        "whatsapp_ready": bool(env("WHATSAPP_TOKEN") and env("WHATSAPP_PHONE_NUMBER_ID")),
        "instagram_ready": bool(env("IG_ACCESS_TOKEN") and env("IG_USER_ID")),
        "verify_token_set": bool(env("META_VERIFY_TOKEN")),
        "app_secret_set": bool(env("META_APP_SECRET")),
    }


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "AutoReplyBot/1.0"

    def log_message(self, fmt, *args):
        if self.command == "POST" or "/admin" in (args[0] if args else ""):
            super().log_message(fmt, *args)

    # -- helpers ----------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _raw_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 2_000_000:
            return b""
        return self.rfile.read(length)

    def _is_local(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _admin_allowed(self) -> bool:
        token = env("ADMIN_TOKEN")
        if token:
            given = self.headers.get("X-Admin-Token") or ""
            if not given:
                query = self.path.split("?", 1)[1] if "?" in self.path else ""
                for pair in query.split("&"):
                    if pair.startswith("token="):
                        given = urllib.request.unquote(pair[6:])
            return hmac.compare_digest(given, token)
        return self._is_local()

    # -- routes -----------------------------------------------------------
    def do_GET(self):
        path, _, query = self.path.partition("?")
        params = {}
        for pair in query.split("&"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                params[urllib.request.unquote(k)] = urllib.request.unquote(v)
        try:
            if path == "/webhook":
                if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == env("META_VERIFY_TOKEN") and env("META_VERIFY_TOKEN"):
                    self._send(200, (params.get("hub.challenge") or "").encode("utf-8"), "text/plain; charset=utf-8")
                else:
                    self._send(403, b"Verification failed", "text/plain; charset=utf-8")
            elif path in ("/", "/admin"):
                if not self._admin_allowed():
                    self._send(403, b"Admin page is protected. Open it with ?token=YOUR_ADMIN_TOKEN", "text/plain; charset=utf-8")
                    return
                if not ADMIN_HTML.exists():
                    self._send(500, b"autoreply.html is missing", "text/plain")
                    return
                self._send(200, ADMIN_HTML.read_bytes(), "text/html; charset=utf-8")
            elif path == "/admin/api/settings":
                if not self._admin_allowed():
                    self._send_json(403, {"error": "not allowed"})
                    return
                settings = load_settings()
                self._send_json(200, {"settings": settings, "status": admin_status(settings)})
            elif path == "/admin/api/events":
                if not self._admin_allowed():
                    self._send_json(403, {"error": "not allowed"})
                    return
                with EVENTS_LOCK:
                    events = list(EVENTS)
                self._send_json(200, {"events": events})
            elif path == "/health":
                self._send_json(200, {"ok": True})
            else:
                self._send_json(404, {"error": "Not found"})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def do_POST(self):
        path = self.path.partition("?")[0]
        try:
            if path == "/webhook":
                raw = self._raw_body()
                if not verify_signature(raw, self.headers.get("X-Hub-Signature-256", "")):
                    self._send_json(403, {"error": "bad signature"})
                    return
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    self._send_json(400, {"error": "bad json"})
                    return
                # Answer Meta right away; do the work in the background.
                threading.Thread(target=handle_webhook, args=(payload,), daemon=True).start()
                self._send_json(200, {"received": True})
            elif path == "/admin/api/settings":
                if not self._admin_allowed():
                    self._send_json(403, {"error": "not allowed"})
                    return
                payload = json.loads(self._raw_body().decode("utf-8") or "{}")
                settings = clean_settings(payload, load_settings())
                save_settings(settings)
                self._send_json(200, {"settings": settings, "status": admin_status(settings)})
            else:
                self._send_json(404, {"error": "Not found"})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})


def main() -> None:
    load_env_file()
    host = env("AUTOREPLY_HOST", "0.0.0.0")
    try:
        port = int(env("AUTOREPLY_PORT", "8787"))
    except ValueError:
        port = 8787
    server = ThreadingHTTPServer((host, port), Handler)
    print("Auto-reply bot is running.")
    print(f"  Webhook URL path: http://<this-pc>:<public-port>/webhook")
    print(f"  Control page:     http://127.0.0.1:{port}/admin")
    if env("ADMIN_TOKEN"):
        print(f"  Control page needs the token: http://127.0.0.1:{port}/admin?token=YOUR_ADMIN_TOKEN")
    if not env("META_VERIFY_TOKEN"):
        print("WARNING: META_VERIFY_TOKEN is not set. The webhook check will fail.")
    if not env("META_APP_SECRET"):
        print("WARNING: META_APP_SECRET is not set. Incoming webhooks will be rejected.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAuto-reply bot stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
