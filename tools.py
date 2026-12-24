"""Tools for the personal AI agent. Uses only the Python standard library."""

import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_FILE = APP_DIR / "data" / "agent_data.json"
MAX_READ_BYTES = 400_000
MAX_SEARCH_FILE_BYTES = 1_000_000

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


# --------------------------------------------------------------------------
# Config / storage helpers
# --------------------------------------------------------------------------

def workdir() -> Path:
    raw = os.environ.get("AGENT_WORKDIR") or str(Path.home())
    return Path(raw).expanduser().resolve()


def _resolve(path: str) -> Path:
    """Resolve a user path.

    On the laptop Krishna can use any path on any drive (full access).
    In the cloud copy the path stays inside the allowed folder.
    """
    root = workdir()
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = root / p
    p = p.resolve()
    if _is_cloud() and p != root and root not in p.parents:
        raise ValueError(
            f"Path '{path}' is outside the allowed folder: {root}. "
            "Set AGENT_WORKDIR in .env to change that folder."
        )
    return p


def _load_data() -> dict:
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"notes": [], "reminders": []}


def _save_data(data: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _next_id(items: list) -> int:
    return max((int(i.get("id", 0)) for i in items), default=0) + 1


def _now() -> datetime:
    return datetime.now().astimezone()


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Tool implementations
# --------------------------------------------------------------------------

def t_get_current_time() -> dict:
    now = _now()
    return {
        "local_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "weekday": now.strftime("%A"),
        "iso": _iso(now),
        "timezone": now.tzname(),
    }


def t_list_files(path: str = "") -> dict:
    p = _resolve(path or ".")
    if not p.exists():
        return {"error": f"Folder not found: {path}"}
    if not p.is_dir():
        return {"error": f"Not a folder: {path}"}
    entries = []
    for child in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))[:200]:
        try:
            size = child.stat().st_size if child.is_file() else None
        except OSError:
            size = None
        entries.append({
            "name": child.name,
            "type": "folder" if child.is_dir() else "file",
            "size": size,
        })
    return {"path": str(p), "count": len(entries), "entries": entries}


def t_read_file(path: str, start_line: int = 1, max_lines: int = 200) -> dict:
    p = _resolve(path)
    if not p.exists():
        return {"error": f"File not found: {path}"}
    if not p.is_file():
        return {"error": f"Not a file: {path}"}
    if p.stat().st_size > MAX_READ_BYTES:
        return {"error": "File is too large to read (over 400 KB)."}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"error": f"Cannot read file: {exc}"}
    lines = text.splitlines()
    start_line = max(1, int(start_line or 1))
    max_lines = max(1, min(int(max_lines or 200), 1000))
    chunk = lines[start_line - 1:start_line - 1 + max_lines]
    return {
        "path": str(p),
        "total_lines": len(lines),
        "start_line": start_line,
        "content": "\n".join(chunk),
    }


def t_write_file(path: str, content: str, mode: str = "overwrite") -> dict:
    p = _resolve(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with p.open("a", encoding="utf-8") as f:
                f.write(content)
        else:
            p.write_text(content, encoding="utf-8")
    except OSError as exc:
        return {"error": f"Cannot write file: {exc}"}
    return {"ok": True, "path": str(p), "mode": mode, "bytes_written": len(content.encode("utf-8"))}


def t_find_files(pattern: str, path: str = "") -> dict:
    base = _resolve(path or ".")
    if not base.exists() or not base.is_dir():
        return {"error": f"Folder not found: {path}"}
    matches = []
    for i, p in enumerate(base.rglob(pattern)):
        if i >= 100:
            break
        matches.append({"path": str(p), "type": "folder" if p.is_dir() else "file"})
    return {"folder": str(base), "pattern": pattern, "matches": matches}


def t_search_text(query: str, path: str = "", max_results: int = 20) -> dict:
    base = _resolve(path or ".")
    if not base.exists() or not base.is_dir():
        return {"error": f"Folder not found: {path}"}
    q = query.lower()
    max_results = max(1, min(int(max_results or 20), 100))
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
    hits = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for name in files:
            p = Path(root) / name
            try:
                if p.stat().st_size > MAX_SEARCH_FILE_BYTES:
                    continue
                raw = p.read_bytes()
                if b"\x00" in raw[:2048]:
                    continue
                text = raw.decode("utf-8", errors="replace")
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), 1):
                if q in line.lower():
                    hits.append({"path": str(p), "line": lineno, "text": line.strip()[:240]})
                    if len(hits) >= max_results:
                        return {"query": query, "hits": hits}
    return {"query": query, "hits": hits}


def t_run_command(command: str, timeout: int = 60) -> dict:
    timeout = max(1, min(int(timeout or 60), 120))
    cwd = str(workdir())
    try:
        if platform.system() == "Windows":
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                capture_output=True, text=True, timeout=timeout, cwd=cwd,
                encoding="utf-8", errors="replace",
            )
        else:
            proc = subprocess.run(
                ["bash", "-lc", command],
                capture_output=True, text=True, timeout=timeout, cwd=cwd,
            )
    except subprocess.TimeoutExpired:
        return {"error": f"Command timed out after {timeout} seconds."}
    except Exception as exc:
        return {"error": f"Could not run command: {exc}"}
    return {
        "exit_code": proc.returncode,
        "stdout": proc.stdout[-6000:],
        "stderr": proc.stderr[-3000:],
    }


def _http_get(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(1_500_000)
        charset = resp.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, errors="replace")


def _strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    import html as html_mod
    text = html_mod.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _search_bing(query: str, max_results: int) -> list:
    import xml.etree.ElementTree as ET

    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    xml_text = _http_get(url, timeout=15)
    root = ET.fromstring(xml_text)
    results = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = _strip_html(item.findtext("description") or "")
        if link:
            results.append({"title": title, "url": link, "snippet": desc[:400]})
        if len(results) >= max_results:
            break
    return results


def _search_duckduckgo(query: str, max_results: int) -> list:
    import html as html_mod

    data = urllib.parse.urlencode({"q": query}).encode()
    req = urllib.request.Request(
        "https://html.duckduckgo.com/html/",
        data=data,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        page = resp.read(1_500_000).decode("utf-8", errors="replace")
    blocks = re.findall(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
        r'class="result__snippet"[^>]*>(.*?)</(?:a|div)>',
        page, flags=re.S,
    )
    results = []
    for href, title, snippet in blocks:
        link = html_mod.unescape(href)
        m = re.search(r"uddg=([^&]+)", link)
        if m:
            link = urllib.parse.unquote(m.group(1))
        results.append({
            "title": html_mod.unescape(re.sub(r"<[^>]+>", "", title)).strip(),
            "url": link,
            "snippet": html_mod.unescape(re.sub(r"<[^>]+>", "", snippet)).strip()[:400],
        })
        if len(results) >= max_results:
            break
    return results


def _search_wikipedia(query: str, max_results: int) -> list:
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "list": "search", "srsearch": query,
        "format": "json", "srlimit": max_results,
    })
    data = json.loads(_http_get(url))
    results = []
    for item in data.get("query", {}).get("search", []):
        results.append({
            "title": item["title"],
            "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(item["title"].replace(" ", "_")),
            "snippet": _strip_html(item.get("snippet", ""))[:400],
        })
    return results


def t_web_search(query: str, max_results: int = 6) -> dict:
    max_results = max(1, min(int(max_results or 6), 10))
    errors = []
    for name, fn in (
        ("bing", _search_bing),
        ("duckduckgo", _search_duckduckgo),
        ("wikipedia", _search_wikipedia),
    ):
        try:
            results = fn(query, max_results)
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            continue
        if results:
            return {"query": query, "results": results}
    return {"error": "Web search found nothing. " + "; ".join(errors[:2])}


def t_fetch_url(url: str) -> dict:
    if not re.match(r"^https?://", url or ""):
        return {"error": "URL must start with http:// or https://"}
    try:
        text = _strip_html(_http_get(url, timeout=20))
    except Exception as exc:
        return {"error": f"Could not fetch URL: {exc}"}
    return {"url": url, "text": text[:8000]}


def t_add_note(text: str) -> dict:
    data = _load_data()
    note = {"id": _next_id(data["notes"]), "text": text.strip(), "created": _iso(_now())}
    data["notes"].append(note)
    _save_data(data)
    return {"ok": True, "note": note}


def t_list_notes() -> dict:
    data = _load_data()
    return {"notes": data["notes"]}


def t_delete_note(id: int) -> dict:
    data = _load_data()
    before = len(data["notes"])
    data["notes"] = [n for n in data["notes"] if int(n.get("id", 0)) != int(id)]
    _save_data(data)
    return {"ok": len(data["notes"]) < before, "deleted_id": id}


def t_add_reminder(text: str, due: str) -> dict:
    """due: ISO 8601 date/time in local time, e.g. 2026-12-22T18:30:00."""
    try:
        dt = datetime.fromisoformat(due.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.astimezone()
    except Exception:
        return {"error": "Could not read the date/time. Use ISO format like 2026-12-22T18:30:00."}
    data = _load_data()
    rem = {
        "id": _next_id(data["reminders"]),
        "text": text.strip(),
        "due": _iso(dt.astimezone()),
        "done": False,
    }
    data["reminders"].append(rem)
    _save_data(data)
    return {"ok": True, "reminder": rem, "now": _iso(_now())}


def t_list_reminders(include_done: bool = False) -> dict:
    data = _load_data()
    items = data["reminders"]
    if not include_done:
        items = [r for r in items if not r.get("done")]
    return {"now": _iso(_now()), "reminders": items}


def t_delete_reminder(id: int) -> dict:
    data = _load_data()
    before = len(data["reminders"])
    data["reminders"] = [r for r in data["reminders"] if int(r.get("id", 0)) != int(id)]
    _save_data(data)
    return {"ok": len(data["reminders"]) < before, "deleted_id": id}


# --------------------------------------------------------------------------
# Spacebasic booking tools
# --------------------------------------------------------------------------

def _tail_file(path: Path, lines: int = 12) -> str:
    if not path.exists():
        return ""
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def t_spacebasic_status() -> dict:
    import spacebasic as sb

    steps_error = ""
    try:
        steps = sb.load_steps()
    except Exception as exc:
        steps = []
        steps_error = str(exc)
    info = {
        "login_page": sb.login_url(),
        "book_time": sb.book_time(),
        "book_days": [sb.DAY_NAMES[d] for d in sb.book_days()],
        "meal_text": os.environ.get("BOOK_MEAL", "Lunch").strip() or "Lunch",
        "saved_login": sb.PROFILE_DIR.exists(),
        "steps_count": len(steps),
        "playwright_installed": importlib.util.find_spec("playwright") is not None,
        "last_log_lines": _tail_file(sb.LOG_FILE, 8),
    }
    if steps_error:
        info["steps_error"] = steps_error
    if sb.ERROR_SHOT.exists():
        info["error_screenshot"] = str(sb.ERROR_SHOT)
    return info


def t_spacebasic_book(timeout: int = 240) -> dict:
    """Run the saved booking steps now, using the saved Spacebasic login."""
    timeout = max(60, min(int(timeout or 240), 600))
    script = APP_DIR / "spacebasic.py"
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--book"],
            cwd=str(APP_DIR), capture_output=True, text=True,
            timeout=timeout, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": f"Booking took longer than {timeout} seconds and was stopped. Check data/spacebasic_log.txt.",
        }
    except Exception as exc:
        return {"ok": False, "error": f"Could not start booking: {exc}"}
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    result = {
        "ok": False,
        "exit_code": proc.returncode,
        "output_tail": output[-1500:],
        "log_tail": _tail_file(APP_DIR / "data" / "spacebasic_log.txt", 12),
    }
    if proc.returncode == 0:
        result["ok"] = True
        result["message"] = "Booking steps finished and the 'Booked' text was seen."
    elif proc.returncode == 2:
        result["needs_login"] = True
        result["message"] = (
            "Spacebasic needs a login. Ask the user to run start-spacebasic-login.bat on the laptop "
            "and log in with the OTP, then try again."
        )
    else:
        shot = APP_DIR / "data" / "spacebasic_error.png"
        if shot.exists():
            result["error_screenshot"] = str(shot)
        result["message"] = "Booking failed. Read log_tail, and look at data/spacebasic_error.png."
    return result


# --------------------------------------------------------------------------
# WhatsApp / Instagram auto-reply tools
# --------------------------------------------------------------------------

def _autoreply_port() -> int:
    try:
        return int(os.environ.get("AUTOREPLY_PORT", "8787") or 8787)
    except ValueError:
        return 8787


def _autoreply_server_up() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_autoreply_port()}/health", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def _autoreply_events() -> list:
    req = urllib.request.Request(
        f"http://127.0.0.1:{_autoreply_port()}/admin/api/events",
        headers={"X-Admin-Token": (os.environ.get("ADMIN_TOKEN") or "").strip()},
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return (json.loads(resp.read().decode("utf-8")) or {}).get("events", [])[:10]
    except Exception:
        return []


def t_auto_reply_status() -> dict:
    import autoreply as ar

    settings = ar.load_settings()
    running = _autoreply_server_up()
    return {
        "settings": settings,
        "status": ar.admin_status(settings),
        "bot_server_running": running,
        "recent_events": _autoreply_events() if running else [],
        "note": "" if running else "The auto-reply bot is not running. Start start-krishna-autoreply.bat to receive messages.",
    }


def t_update_auto_reply(
    mode: str = "",
    whatsapp_message: str = "",
    instagram_message: str = "",
    schedule_start: str = "",
    schedule_end: str = "",
    days=None,
    cooldown_hours=None,
    enabled_whatsapp=None,
    enabled_instagram=None,
) -> dict:
    import autoreply as ar

    payload = {}
    if mode:
        payload["mode"] = mode
    if whatsapp_message:
        payload["whatsapp_message"] = whatsapp_message
    if instagram_message:
        payload["instagram_message"] = instagram_message
    if schedule_start:
        payload["schedule_start"] = schedule_start
    if schedule_end:
        payload["schedule_end"] = schedule_end
    if days is not None:
        payload["days"] = days
    if cooldown_hours is not None:
        payload["cooldown_hours"] = cooldown_hours
    if enabled_whatsapp is not None:
        payload["enabled_whatsapp"] = enabled_whatsapp
    if enabled_instagram is not None:
        payload["enabled_instagram"] = enabled_instagram
    if not payload:
        return {"error": "Nothing to change. Give at least one setting."}
    settings = ar.clean_settings(payload, ar.load_settings())
    ar.save_settings(settings)
    return {"ok": True, "settings": settings, "status": ar.admin_status(settings)}


def t_send_message(platform: str, to: str, text: str) -> dict:
    """Send a message to a person who wrote to you in the last 24 hours."""
    import autoreply as ar

    name = (platform or "").strip().lower()
    to = str(to or "").strip()
    text = str(text or "").strip()
    if not to:
        return {"error": "Give the person's number (WhatsApp) or Instagram user id (to)."}
    if not text:
        return {"error": "Message text is empty."}
    try:
        if name in ("whatsapp", "wa"):
            ar.send_whatsapp(to, text)
        elif name in ("instagram", "ig"):
            ar.send_instagram(to, text)
        else:
            return {"error": "Platform must be 'whatsapp' or 'instagram'."}
    except ar.SendError as exc:
        return {"error": str(exc)}
    return {"ok": True, "platform": name, "to": to}


# --------------------------------------------------------------------------
# Laptop control tools: open apps and websites, send WhatsApp messages
# --------------------------------------------------------------------------

CONTACTS_FILE = APP_DIR / "data" / "contacts.json"
APPS_FILE = APP_DIR / "data" / "apps.json"

BUILTIN_APPS = {
    "whatsapp": {"uri": "whatsapp:", "fallback": "https://web.whatsapp.com"},
    "instagram": {"uri": "instagram:", "fallback": "https://www.instagram.com"},
    "telegram": {"uri": "tg:", "fallback": "https://web.telegram.org"},
    "youtube": {"url": "https://www.youtube.com"},
    "gmail": {"url": "https://mail.google.com"},
    "google": {"url": "https://www.google.com"},
    "chrome": {"cmd": "chrome"},
    "google chrome": {"cmd": "chrome"},
    "edge": {"cmd": "msedge"},
    "microsoft edge": {"cmd": "msedge"},
    "notepad": {"cmd": "notepad"},
    "calculator": {"cmd": "calc"},
    "calc": {"cmd": "calc"},
    "explorer": {"cmd": "explorer"},
    "file explorer": {"cmd": "explorer"},
    "paint": {"cmd": "mspaint"},
    "cmd": {"cmd": "cmd"},
    "command prompt": {"cmd": "cmd"},
    "powershell": {"cmd": "powershell"},
    "settings": {"uri": "ms-settings:"},
    "camera": {"uri": "microsoft.windows.camera:"},
    "store": {"uri": "ms-windows-store:"},
    "spotify": {"uri": "spotify:"},
    "vs code": {"cmd": "code"},
    "vscode": {"cmd": "code"},
    "word": {"cmd": "winword"},
    "excel": {"cmd": "excel"},
    "powerpoint": {"cmd": "powerpnt"},
}


def _is_cloud() -> bool:
    return (os.environ.get("KRISHNA_CLOUD") or "").strip() == "1"


def _laptop_only():
    if _is_cloud():
        return {
            "error": "This action runs on the laptop only. It is turned off on the cloud (Render) copy of Krishna."
        }
    return None


def _open_target(target: str) -> None:
    """Open a URL, URI, program or shortcut with the normal desktop launcher."""
    system = platform.system()
    if system == "Windows":
        # os.startfile uses the Windows shell directly, so it is fast (no PowerShell start-up).
        try:
            os.startfile(target)  # type: ignore[attr-defined]
            return
        except OSError:
            pass
        quoted = target.replace("'", "''")
        subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", f"Start-Process '{quoted}'"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    elif system == "Darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def _has_uri_handler(scheme: str) -> bool:
    if platform.system() != "Windows":
        return True
    try:
        proc = subprocess.run(
            ["reg", "query", f"HKCR\\{scheme}", "/ve"],
            capture_output=True, text=True, timeout=10,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _clean_app_name(text: str) -> str:
    stem = re.sub(r"[^a-z0-9 ]", " ", str(text).lower())
    return re.sub(r"\s+", " ", stem).strip()


def _cache_load(name: str) -> dict:
    path = APP_DIR / "data" / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("day") == time.strftime("%Y-%m-%d"):
            return data
    except Exception:
        pass
    return {}


def _cache_save(name: str, payload: dict) -> None:
    try:
        path = APP_DIR / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = dict(payload)
        data["day"] = time.strftime("%Y-%m-%d")
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _start_menu_map() -> dict:
    """All Start Menu shortcuts, looked up by cleaned name. Cached for the day."""
    cached = _cache_load("start_menu_cache.json")
    apps = cached.get("apps")
    if isinstance(apps, dict):
        return apps
    apps = {}
    if platform.system() == "Windows":
        roots = []
        program_data = os.environ.get("ProgramData")
        app_data = os.environ.get("APPDATA")
        if program_data:
            roots.append(Path(program_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        if app_data:
            roots.append(Path(app_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        for root in roots:
            if not root.exists():
                continue
            try:
                for lnk in root.rglob("*.lnk"):
                    key = _clean_app_name(lnk.stem)
                    if key and key not in apps:
                        apps[key] = str(lnk)
            except OSError:
                continue
    _cache_save("start_menu_cache.json", {"apps": apps})
    return apps


def _find_start_menu_shortcut(name: str):
    wanted = _clean_app_name(name)
    if not wanted or platform.system() != "Windows":
        return None
    apps = _start_menu_map()
    if wanted in apps:
        return apps[wanted]
    best = None
    for key, path in apps.items():
        if wanted in key or key in wanted:
            if best is None or len(key) < len(best[0]):
                best = (key, path)
    return best[1] if best else None


def _start_apps_map() -> dict:
    """All installed apps from Get-StartApps, looked up by cleaned name. Cached for the day."""
    cached = _cache_load("start_apps_cache.json")
    apps = cached.get("apps")
    if isinstance(apps, dict):
        return apps
    apps = {}
    if platform.system() == "Windows":
        script = "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, text=True, timeout=25,
                encoding="utf-8", errors="replace",
            )
            for line in (proc.stdout or "").splitlines():
                if "|" not in line:
                    continue
                app_name, app_id = line.split("|", 1)
                key = _clean_app_name(app_name)
                if key and key not in apps:
                    apps[key] = app_id.strip()
        except Exception:
            return {}
    _cache_save("start_apps_cache.json", {"apps": apps})
    return apps


def _start_apps_id(name: str):
    """Find any installed app (Start Menu, Store apps, games) by name."""
    wanted = _clean_app_name(name)
    if not wanted or platform.system() != "Windows":
        return None
    apps = _start_apps_map()
    if wanted in apps:
        return apps[wanted]
    for key, app_id in apps.items():
        if wanted in key:
            return app_id
    return None


def t_open_app(name: str) -> dict:
    """Open an app on the laptop by name."""
    blocked = _laptop_only()
    if blocked:
        return blocked
    name = str(name or "").strip()
    if not name:
        return {"error": "Give an app name, for example WhatsApp or Instagram."}
    key = re.sub(r"\s+", " ", name.lower()).strip()

    custom = {}
    if APPS_FILE.exists():
        try:
            custom = {
                str(k).lower(): str(v)
                for k, v in json.loads(APPS_FILE.read_text(encoding="utf-8")).items()
            }
        except Exception:
            custom = {}
    if key in custom:
        try:
            _open_target(custom[key])
        except Exception as exc:
            return {"error": f"Could not open {name}: {exc}"}
        return {"ok": True, "app": name, "opened": custom[key]}

    shortcut = _find_start_menu_shortcut(name)
    if shortcut:
        try:
            _open_target(shortcut)
        except Exception as exc:
            return {"error": f"Could not open {name}: {exc}"}
        return {"ok": True, "app": name, "opened": shortcut}

    info = BUILTIN_APPS.get(key)
    if info:
        target = info.get("url") or info.get("uri") or info.get("cmd")
        try:
            _open_target(target)
        except Exception as exc:
            fallback = info.get("fallback")
            if fallback:
                _open_target(fallback)
                return {"ok": True, "app": name, "opened": fallback}
            return {"error": f"Could not open {name}: {exc}"}
        return {"ok": True, "app": name, "opened": target}

    app_id = _start_apps_id(name)
    if app_id:
        target = "shell:AppsFolder\\" + app_id
        try:
            _open_target(target)
            return {"ok": True, "app": name, "opened": target}
        except Exception:
            pass

    try:
        _open_target(name)
    except Exception as exc:
        return {"error": f"Could not open app '{name}': {exc}"}
    return {
        "ok": True,
        "app": name,
        "opened": name,
        "note": "I tried to start it by its name. If nothing opened, the app is not installed or has another name.",
    }


def t_open_url(url: str) -> dict:
    """Open a website in the default browser on the laptop."""
    blocked = _laptop_only()
    if blocked:
        return blocked
    url = str(url or "").strip()
    if not url:
        return {"error": "Give a website address."}
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    try:
        _open_target(url)
    except Exception as exc:
        return {"error": f"Could not open the website: {exc}"}
    return {"ok": True, "url": url, "opened": "in the default browser"}


def _load_contacts() -> list:
    if CONTACTS_FILE.exists():
        try:
            data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def _save_contacts(items: list) -> None:
    CONTACTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONTACTS_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def _clean_phone(phone: str) -> str:
    return re.sub(r"[^0-9]", "", str(phone or ""))


def t_add_contact(name: str, phone: str, aliases=None) -> dict:
    blocked = _laptop_only()
    if blocked:
        return blocked
    name = str(name or "").strip()
    digits = _clean_phone(phone)
    if not name:
        return {"error": "Give the contact name."}
    if len(digits) < 7 or len(digits) > 15:
        return {"error": "Phone number must have the country code and 7 to 15 digits, for example 919876543210."}
    if aliases is None:
        alias_list = []
    elif isinstance(aliases, str):
        alias_list = [a.strip() for a in aliases.split(",") if a.strip()]
    else:
        alias_list = [str(a).strip() for a in aliases if str(a).strip()]
    contacts = _load_contacts()
    contacts = [c for c in contacts if str(c.get("name", "")).lower() != name.lower()]
    entry = {"name": name, "phone": digits, "aliases": alias_list}
    contacts.append(entry)
    _save_contacts(contacts)
    return {"ok": True, "contact": entry}


def t_list_contacts() -> dict:
    contacts = _load_contacts()
    return {"count": len(contacts), "contacts": contacts}


def t_delete_contact(name: str) -> dict:
    blocked = _laptop_only()
    if blocked:
        return blocked
    key = str(name or "").strip().lower()
    contacts = _load_contacts()
    kept = [c for c in contacts if str(c.get("name", "")).lower() != key]
    _save_contacts(kept)
    return {"ok": len(kept) < len(contacts), "deleted": name}


def _resolve_contact(query: str):
    q = re.sub(r"\s+", " ", str(query or "").strip().lower())
    if not q:
        return None
    if not re.search(r"[a-z]", q):
        digits = _clean_phone(q)
        if len(digits) >= 7:
            return (q, digits)
    contacts = _load_contacts()
    for c in contacts:
        names = [c.get("name", "")] + list(c.get("aliases") or [])
        for n in names:
            if re.sub(r"\s+", " ", str(n).strip().lower()) == q:
                return (c.get("name", q), _clean_phone(c.get("phone", "")))
    for c in contacts:
        names = [c.get("name", "")] + list(c.get("aliases") or [])
        for n in names:
            if q in str(n).lower():
                return (c.get("name", q), _clean_phone(c.get("phone", "")))
    return None


def _press_enter(delay: float) -> None:
    """Wait for the chat window to open, then press Enter to send."""
    time.sleep(delay)
    if platform.system() == "Windows":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "Start-Sleep -Milliseconds 500; "
            "[System.Windows.Forms.SendKeys]::SendWait('{ENTER}')"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
        )


def t_send_whatsapp_message(contact: str, message: str, auto_send: bool = True) -> dict:
    """Open WhatsApp on the laptop for a contact and send the message."""
    blocked = _laptop_only()
    if blocked:
        return blocked
    contact = str(contact or "").strip()
    message = str(message or "").strip()
    if not contact:
        return {"error": "Give the contact name or phone number."}
    if not message:
        return {"error": "Message text is empty."}
    resolved = _resolve_contact(contact)
    if not resolved:
        names = [c.get("name", "") for c in _load_contacts()][:20]
        return {
            "error": (
                f"I do not know the phone number for '{contact}'. Ask the user for the phone number "
                "with the country code, save it with add_contact, then try again."
            ),
            "saved_contacts": names,
        }
    name, phone = resolved
    if len(phone) < 7:
        return {"error": f"The saved phone number for '{contact}' is not valid."}

    text_param = urllib.parse.quote(message, safe="")
    desktop_uri = f"whatsapp://send?phone={phone}&text={text_param}"
    web_url = f"https://web.whatsapp.com/send?phone={phone}&text={text_param}"
    use_desktop = _has_uri_handler("whatsapp")
    target = desktop_uri if use_desktop else web_url
    try:
        _open_target(target)
    except Exception as exc:
        return {"error": f"Could not open WhatsApp: {exc}"}

    sent = False
    if auto_send and use_desktop:
        try:
            # Press Enter in the background, so Krishna can answer right away.
            threading.Thread(target=_press_enter, args=(6,), daemon=True).start()
            sent = True
        except Exception:
            sent = False

    if sent:
        note = "WhatsApp opened the chat. Enter will be pressed in a few seconds to send. Check WhatsApp to be sure it went out."
    else:
        note = "WhatsApp opened with the message typed. Press Enter in WhatsApp to send it."
    return {
        "ok": True,
        "contact": name or contact,
        "phone": phone,
        "message": message,
        "opened_with": "whatsapp_desktop" if use_desktop else "whatsapp_web",
        "auto_sent": sent,
        "note": note,
    }


TOOL_FUNCS = {
    "open_app": t_open_app,
    "open_url": t_open_url,
    "send_whatsapp_message": t_send_whatsapp_message,
    "add_contact": t_add_contact,
    "list_contacts": t_list_contacts,
    "delete_contact": t_delete_contact,
    "spacebasic_status": t_spacebasic_status,
    "spacebasic_book": t_spacebasic_book,
    "auto_reply_status": t_auto_reply_status,
    "update_auto_reply": t_update_auto_reply,
    "send_message": t_send_message,
    "get_current_time": t_get_current_time,
    "list_files": t_list_files,
    "read_file": t_read_file,
    "write_file": t_write_file,
    "find_files": t_find_files,
    "search_text": t_search_text,
    "run_command": t_run_command,
    "web_search": t_web_search,
    "fetch_url": t_fetch_url,
    "add_note": t_add_note,
    "list_notes": t_list_notes,
    "delete_note": t_delete_note,
    "add_reminder": t_add_reminder,
    "list_reminders": t_list_reminders,
    "delete_reminder": t_delete_reminder,
}


def run_tool(name: str, args: dict, allow_commands: bool = False) -> object:
    args = args or {}
    if name == "run_command" and not allow_commands:
        return {
            "error": (
                "Running commands is turned off. Ask the user to turn on "
                "'Allow commands' in the chat page, then try again."
            )
        }
    func = TOOL_FUNCS.get(name)
    if func is None:
        return {"error": f"Unknown tool: {name}"}
    try:
        return func(**args)
    except TypeError as exc:
        return {"error": f"Wrong arguments for {name}: {exc}"}
    except Exception as exc:
        return {"error": f"Tool {name} failed: {exc}"}


# --------------------------------------------------------------------------
# Tool declarations for the Gemini API
# --------------------------------------------------------------------------

def _fn(name, description, props=None, required=None):
    schema = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "parameters": schema}


_STR = {"type": "string"}
_INT = {"type": "integer"}

TOOL_DECLARATIONS = [
    _fn("open_app", "Open an app on the user's laptop, for example WhatsApp, Instagram, Chrome, Notepad, Calculator or Spotify. Also tries the Start Menu shortcuts and the app name itself.",
        {"name": {**_STR, "description": "App name, for example 'WhatsApp' or 'Instagram'."}},
        ["name"]),
    _fn("open_url", "Open a website in the default browser on the user's laptop.",
        {"url": {**_STR, "description": "Website address, for example 'youtube.com' or 'https://instagram.com'."}},
        ["url"]),
    _fn("send_whatsapp_message", "Send a WhatsApp message on the user's laptop to a saved contact. It opens WhatsApp with the chat and message. Use it when the user asks to send a WhatsApp message to a contact or phone number. The contact must be saved with a phone number first (use add_contact).",
        {"contact": {**_STR, "description": "Saved contact name or phone number with country code."},
         "message": {**_STR, "description": "Message text to send."},
         "auto_send": {"type": "boolean", "description": "Press Enter to send after WhatsApp opens. Default true."}},
        ["contact", "message"]),
    _fn("add_contact", "Save a contact name and phone number (with country code, digits only) so Krishna can send WhatsApp messages to that person later.",
        {"name": {**_STR, "description": "Contact name, for example 'Ravi'."},
         "phone": {**_STR, "description": "Phone number with country code, for example 919876543210."},
         "aliases": {"type": "array", "items": {**_STR}, "description": "Other names the user may call this contact."}},
        ["name", "phone"]),
    _fn("list_contacts", "List the saved contacts that Krishna can message on WhatsApp."),
    _fn("delete_contact", "Delete a saved contact by name.",
        {"name": {**_STR, "description": "Contact name to delete."}}, ["name"]),
    _fn("get_current_time", "Get the current local date and time on the user's laptop."),
    _fn("list_files", "List files and folders in a folder. On the laptop any folder on any drive is allowed (for example 'C:\\Users\\Name\\Documents' or 'D:\\'). Path is relative to the home folder, or empty for the home folder itself.",
        {"path": {**_STR, "description": "Folder path, relative or absolute on any drive."}}),
    _fn("read_file", "Read the text of a file. On the laptop any path on any drive is allowed.",
        {"path": {**_STR, "description": "File path."},
         "start_line": {**_INT, "description": "First line to read (1-based). Default 1."},
         "max_lines": {**_INT, "description": "How many lines to read. Default 200."}},
        ["path"]),
    _fn("write_file", "Create or change a text file. On the laptop any path on any drive is allowed.",
        {"path": {**_STR, "description": "File path."},
         "content": {**_STR, "description": "Full text to write."},
         "mode": {"type": "string", "enum": ["overwrite", "append"], "description": "overwrite (default) or append."}},
        ["path", "content"]),
    _fn("find_files", "Find files and folders by name pattern (for example '*.pdf' or 'notes*') in any folder on the laptop.",
        {"pattern": {**_STR, "description": "Glob pattern for names."},
         "path": {**_STR, "description": "Folder to search in. Empty for the home folder."}},
        ["pattern"]),
    _fn("search_text", "Search for text inside files in any folder on the laptop. Skips binary and large files.",
        {"query": {**_STR, "description": "Text to find (not case sensitive)."},
         "path": {**_STR, "description": "Folder to search in. Empty for the home folder."},
         "max_results": {**_INT, "description": "Maximum hits. Default 20."}},
        ["query"]),
    _fn("run_command", "Run a PowerShell command on Windows (bash on other systems) with full access to the laptop. Use it for anything that has no other tool: open files or folders, change settings, volume, brightness, take a screenshot, lock the screen, start or stop programs, install apps, and so on. Only works when the user turned on 'Allow commands'.",
        {"command": {**_STR, "description": "Command to run."},
         "timeout": {**_INT, "description": "Timeout in seconds, at most 120."}},
        ["command"]),
    _fn("web_search", "Search the web and get titles, links and short text for the top results.",
        {"query": {**_STR, "description": "Search question or words."},
         "max_results": {**_INT, "description": "Number of results, at most 10."}},
        ["query"]),
    _fn("fetch_url", "Open a web page and return its readable text.",
        {"url": {**_STR, "description": "Full URL starting with http:// or https://"}},
        ["url"]),
    _fn("add_note", "Save a note for the user.",
        {"text": {**_STR, "description": "Note text."}}, ["text"]),
    _fn("list_notes", "List all saved notes."),
    _fn("delete_note", "Delete a saved note by id.",
        {"id": {**_INT, "description": "Note id."}}, ["id"]),
    _fn("add_reminder", "Set a reminder. The chat page shows it when it is due.",
        {"text": {**_STR, "description": "What to remind the user about."},
         "due": {**_STR, "description": "When, in ISO 8601 local time, for example 2026-12-22T18:30:00."}},
        ["text", "due"]),
    _fn("list_reminders", "List reminders. Call get_current_time first to know the time.",
        {"include_done": {"type": "boolean", "description": "Also show finished reminders."}}),
    _fn("delete_reminder", "Delete a reminder by id.",
        {"id": {**_INT, "description": "Reminder id."}}, ["id"]),
    _fn("spacebasic_status", "Show the Spacebasic lunch booking settings, if the saved login exists, and the last booking log lines. Call this before a booking or when the user asks about the booking setup."),
    _fn("spacebasic_book", "Book the Spacebasic meal now with the saved login and the saved booking steps. It opens the booking page in the browser on the laptop and returns the result. Call it when the user asks to book lunch now or to test the booking.",
        {"timeout": {**_INT, "description": "Stop after this many seconds. Default 240."}}),
    _fn("auto_reply_status", "Show the WhatsApp and Instagram auto-reply settings (mode, fixed messages, schedule, cooldown), if the keys are ready, if the bot server is running, and the recent activity."),
    _fn("update_auto_reply", "Change the WhatsApp and Instagram auto-reply settings. Give only the fields you want to change. mode: off, away (reply all the time), or schedule (reply inside the days and time). days: list of numbers, Monday=0 to Sunday=6. cooldown_hours: wait this many hours before replying to the same person again.",
        {"mode": {"type": "string", "enum": ["off", "away", "schedule"], "description": "Auto-reply mode."},
         "whatsapp_message": {**_STR, "description": "Fixed WhatsApp reply text."},
         "instagram_message": {**_STR, "description": "Fixed Instagram reply text."},
         "schedule_start": {**_STR, "description": "Schedule start, 24-hour HH:MM."},
         "schedule_end": {**_STR, "description": "Schedule end, 24-hour HH:MM."},
         "days": {"type": "array", "items": {**_INT}, "description": "Days for the schedule. Monday=0 ... Sunday=6."},
         "cooldown_hours": {"type": "number", "description": "Hours before the same person gets another reply."},
         "enabled_whatsapp": {"type": "boolean", "description": "Turn WhatsApp replies on or off."},
         "enabled_instagram": {"type": "boolean", "description": "Turn Instagram replies on or off."}}),
    _fn("send_message", "Send one WhatsApp or Instagram message with the official API. Only works for a person who wrote to you in the last 24 hours. For WhatsApp, 'to' is the phone number with country code and no plus sign. For Instagram, 'to' is the person's Instagram user id (not the username); check the recent activity list for it.",
        {"platform": {"type": "string", "enum": ["whatsapp", "instagram"], "description": "Which app to send with."},
         "to": {**_STR, "description": "Phone number (WhatsApp) or Instagram user id."},
         "text": {**_STR, "description": "Message text."}},
        ["platform", "to", "text"]),
]
