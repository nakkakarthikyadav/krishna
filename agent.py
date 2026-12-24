"""Krishna - personal AI agent server. Python standard library only.

Run:  python agent.py
Then open http://127.0.0.1:8765 in your browser.
For hands-free voice use on Windows, run voice.py (or start-krishna.bat).
"""

import json
import os
import platform
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import tools as agent_tools  # noqa: E402

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"]
MAX_TOOL_ROUNDS = 8
MAX_HISTORY_ITEMS = 30


# --------------------------------------------------------------------------
# Configuration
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


def api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def api_url(model: str) -> str:
    return f"{GEMINI_BASE}/models/{model}:generateContent"


LOCAL_CLIENTS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def allow_remote() -> bool:
    return (os.environ.get("AGENT_ALLOW_REMOTE") or "").strip() == "1"


def access_password() -> str:
    return (os.environ.get("AGENT_PASSWORD") or "").strip()


def is_cloud() -> bool:
    return (os.environ.get("KRISHNA_CLOUD") or "").strip() == "1"


# --------------------------------------------------------------------------
# Gemini API
# --------------------------------------------------------------------------

class GeminiError(Exception):
    pass


def _gemini_post(model: str, body: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        api_url(model),
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key(),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = err.get("error", {}).get("message", "")
        except Exception:
            pass
        raise GeminiError(f"Gemini API error {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise GeminiError(f"Cannot reach the Gemini API: {exc.reason}") from exc


_model_cache = {"resolved": False, "models": [], "preferred": ""}
# Models that failed (no quota, removed) are skipped for a while so later
# answers do not wait on the same error again.
_MODEL_COOLDOWN = {}
THINKING = {"supported": None}  # None = not tried yet, True = turned off ok, False = not supported


def available_models() -> list:
    if _model_cache["resolved"]:
        return _model_cache["models"]
    models = []
    configured = (os.environ.get("GEMINI_MODEL") or "").strip()
    if configured:
        models.append(configured)
    try:
        req = urllib.request.Request(
            f"{GEMINI_BASE}/models?pageSize=100",
            headers={"x-goog-api-key": api_key()},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = [
            m["name"].split("/", 1)[1]
            for m in data.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        ]
        skip_words = ("image", "tts", "audio", "embedding", "learnlm", "veo", "imagen")
        flash = [n for n in names if "flash" in n and not any(w in n for w in skip_words)]
        # Prefer stable flash models, newest first. Preview models go last because they are often busy.
        flash.sort(key=lambda n: (("preview" in n or "exp" in n), not n.startswith("gemini-3"), "lite" in n, n), reverse=False)
        for name in flash:
            if name not in models:
                models.append(name)
    except Exception:
        pass
    if not models:
        models = list(FALLBACK_MODELS)
    _model_cache["models"] = models
    _model_cache["resolved"] = True
    return models


def _is_rate_limit(msg: str) -> bool:
    low = msg.lower()
    return " 429" in msg or "quota" in low or "rate limit" in low or "resource_exhausted" in low


def _is_busy(msg: str) -> bool:
    low = msg.lower()
    return " 503" in msg or "high demand" in low or "overloaded" in low or "unavailable" in low


def _build_body(contents: list, system_text: str, thinking_off: bool) -> dict:
    gen = {"temperature": 0.6}
    if thinking_off:
        # Turning off the model's long "thinking" step makes answers much faster.
        gen["thinkingConfig"] = {"thinkingBudget": 0}
    return {
        "system_instruction": {"parts": [{"text": system_text}]},
        "contents": contents,
        "tools": [{"function_declarations": agent_tools.TOOL_DECLARATIONS}],
        "tool_config": {"function_calling_config": {"mode": "AUTO"}},
        "generation_config": gen,
    }


def generate(contents: list, system_text: str) -> dict:
    models = list(available_models())
    preferred = _model_cache["preferred"]
    if preferred and preferred in models:
        models.remove(preferred)
        models.insert(0, preferred)
    now = time.time()
    ready = [m for m in models if _MODEL_COOLDOWN.get(m, 0) <= now]
    if ready:
        models = ready
    last_error = None
    quota_error = None
    busy_error = None
    for model in models:
        thinking_off = THINKING["supported"] is not False
        try:
            reply = _gemini_post(model, _build_body(contents, system_text, thinking_off))
            THINKING["supported"] = True if thinking_off else False
            _model_cache["preferred"] = model
            return reply
        except GeminiError as exc:
            last_error = exc
            msg = str(exc)
            low = msg.lower()
            if thinking_off and ("thinking" in low or "thinkingconfig" in low):
                # This model does not take thinkingConfig. Send the call again without it.
                THINKING["supported"] = False
                try:
                    reply = _gemini_post(model, _build_body(contents, system_text, False))
                    _model_cache["preferred"] = model
                    return reply
                except GeminiError as exc2:
                    last_error = exc2
                    exc = exc2
                    msg = str(exc)
                    low = msg.lower()
            # Try the next model when this one is missing or not usable.
            if " 404" in msg or "not found" in low or "not supported" in low:
                _MODEL_COOLDOWN[model] = now + 6 * 3600
                continue
            # Free-tier quotas are separate for each model. If this model is out of
            # quota for today, try the next one before you give up.
            if _is_rate_limit(msg):
                quota_error = quota_error or exc
                _MODEL_COOLDOWN[model] = now + 600
                continue
            # A busy server (503) is often only a problem for one model. Try the next one.
            if _is_busy(msg):
                busy_error = busy_error or exc
                _MODEL_COOLDOWN[model] = now + 60
                continue
            raise
    if quota_error is not None:
        raise GeminiError(
            "All Gemini models have reached the free limit for now. "
            "Wait for the limit to reset, or use a new API key. " + str(quota_error)
        )
    if busy_error is not None:
        raise GeminiError(
            "All Gemini models are busy right now. Please try again in a minute. " + str(busy_error)
        )
    raise last_error or GeminiError("No usable Gemini model found.")


# --------------------------------------------------------------------------
# Agent loop
# --------------------------------------------------------------------------

def system_prompt() -> str:
    now = datetime.now().astimezone()
    sysname = platform.system()
    workdir = agent_tools.workdir()
    cloud = is_cloud()
    if cloud:
        where = (
            "You are running in the CLOUD copy (Render). You cannot control the user's laptop here: "
            "open_app, open_url, send_whatsapp_message, contacts and run_command do not work. "
            "If the user asks you to open an app or use the laptop, answer: 'This is the cloud copy. "
            "Open http://localhost:8765 on your laptop to let me control it.'\n"
        )
    else:
        where = (
            "You are running ON the user's laptop with full access. You can open any app or website, "
            "send WhatsApp messages, read and write any file on any drive, and run PowerShell commands. "
            "NEVER say you cannot control the laptop. Always call the tool first (open_app, open_url, "
            "run_command, and so on), then tell the user what happened. Check the tool result.\n"
        )
    return (
        "You are Krishna, the user's personal AI voice assistant. "
        "You help with questions, files, coding, notes, reminders, apps, websites and daily tasks. "
        "You can also book the user's Spacebasic lunch and control the user's WhatsApp and Instagram auto-reply bot.\n"
        + where
        + f"System: {sysname} {platform.release()} ({platform.machine()}). Home folder: {workdir}\n"
        f"Local date and time right now: {now.strftime('%A, %Y-%m-%d %H:%M:%S %Z')}\n\n"
        "Rules:\n"
        "- Use a tool when it gives a real answer. Do not guess about the user's laptop or files.\n"
        "- File tools use full absolute paths (for example C:\\Users\\Name\\Desktop\\file.txt).\n"
        "- For anything without its own tool (open a file or folder, volume, brightness, screenshot, lock "
        "screen, install an app, start or stop a program), run a PowerShell command with run_command.\n"
        "- Open apps and websites: open_app for apps like WhatsApp, Instagram, Chrome, Notepad or Spotify; "
        "open_url for websites.\n"
        "- WhatsApp message: send_whatsapp_message with the contact name and text. If the contact is not "
        "saved, ask for the phone number with the country code, save it with add_contact, then send.\n"
        "- Looking something up: web_search, then fetch_url to read a page if needed.\n"
        "- Spacebasic: spacebasic_book only when the user asks to book now or to test it. If a login is "
        "needed, tell the user to run start-spacebasic-login.bat on the laptop.\n"
        "- WhatsApp and Instagram auto-reply: call auto_reply_status first. Change settings only when asked. "
        "send_message works only for a person who wrote to the user in the last 24 hours.\n"
        "- Before you delete or overwrite something, be sure the user asked for it.\n"
        "- Reply in the user's language. Keep answers short: one or two sentences when spoken. "
        "Avoid long tables and markdown when plain words are enough."
    )


def trim_history(contents: list) -> list:
    contents = list(contents or [])
    if len(contents) > MAX_HISTORY_ITEMS:
        contents = contents[-MAX_HISTORY_ITEMS:]
    # The history must start with a plain user message, not a tool result.
    while contents:
        first = contents[0]
        parts = first.get("parts", [])
        if first.get("role") == "user" and any("text" in p for p in parts):
            break
        contents.pop(0)
    return contents


def chat(message: str, history: list, allow_commands: bool) -> dict:
    if not api_key():
        raise GeminiError("GEMINI_API_KEY is not set. Put your key in the .env file, then start the agent again.")
    contents = trim_history(history)
    contents.append({"role": "user", "parts": [{"text": message}]})
    system_text = system_prompt()
    tool_log = []
    final_text = ""
    started = time.time()
    rounds = 0

    for _ in range(MAX_TOOL_ROUNDS):
        rounds += 1
        data = generate(contents, system_text)
        candidates = data.get("candidates") or []
        if not candidates:
            feedback = (data.get("promptFeedback") or {}).get("blockReason")
            raise GeminiError(f"The model gave no answer. Reason: {feedback or 'unknown'}.")
        candidate = candidates[0]
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        if not parts:
            finish = candidate.get("finishReason", "unknown")
            raise GeminiError(f"The model stopped without an answer (finish reason: {finish}).")

        # Keep the model turn exactly as received (includes thought signatures).
        contents.append({"role": "model", "parts": parts})

        calls = [p["functionCall"] for p in parts if "functionCall" in p]
        texts = [p.get("text", "") for p in parts if "text" in p and not p.get("thought")]

        if not calls:
            final_text = "\n".join(t for t in texts if t).strip()
            break

        response_parts = []
        for call in calls:
            name = call.get("name", "")
            args = call.get("args") or {}
            result = agent_tools.run_tool(name, args, allow_commands=allow_commands)
            tool_log.append({"name": name, "args": args, "result": result})
            fn_response = {"name": name, "response": {"result": result}}
            if call.get("id"):
                fn_response["id"] = call["id"]
            response_parts.append({"functionResponse": fn_response})
        contents.append({"role": "user", "parts": response_parts})
    else:
        final_text = "I stopped after several tool steps. Please ask again in smaller parts."

    print(
        f"[chat] {time.time() - started:.1f}s, model={_model_cache['preferred'] or '?'}, "
        f"gemini_calls={rounds}, tools={len(tool_log)}",
        flush=True,
    )
    return {
        "reply": final_text,
        "history": trim_history(contents),
        "tool_log": tool_log,
        "model": _model_cache["preferred"] or (available_models()[0] if available_models() else ""),
    }


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------

INDEX_HTML = APP_DIR / "static" / "index.html"


class Handler(BaseHTTPRequestHandler):
    server_version = "Krishna/2.0"

    def log_message(self, fmt, *args):  # Quieter logs
        if "/api/" in (args[0] if args else "") or self.command == "POST":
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

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 2_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    # -- routes -----------------------------------------------------------
    def _local_allowed(self) -> bool:
        """The agent answers this laptop only, unless AGENT_ALLOW_REMOTE=1 is set."""
        return allow_remote() or self.client_address[0] in LOCAL_CLIENTS

    def _authorized(self) -> bool:
        """When AGENT_PASSWORD is set, API calls must send it in X-Agent-Password.

        A call from this laptop itself (127.0.0.1) never needs the password.
        The password protects the Render page and other remote clients only.
        """
        password = access_password()
        if not password:
            return True
        if self.client_address[0] in LOCAL_CLIENTS:
            return True
        sent = (self.headers.get("X-Agent-Password") or "").strip()
        if not sent:
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            for pair in query.split("&"):
                if pair.startswith("password="):
                    sent = urllib.parse.unquote(pair.split("=", 1)[1])
        return sent == password

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send_json(200, {"ok": True, "name": "Krishna"})
            return
        if not self._local_allowed():
            self._send_json(403, {"error": "This agent answers on this laptop only."})
            return
        if path.startswith("/api/") and not self._authorized():
            self._send_json(401, {"error": "Password needed."})
            return
        try:
            if path in ("/", "/index.html"):
                if not INDEX_HTML.exists():
                    self._send(500, b"index.html is missing", "text/plain")
                    return
                self._send(200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/status":
                self._send_json(200, {
                    "name": "Krishna",
                    "has_key": bool(api_key()),
                    "model": available_models()[0] if api_key() else "",
                    "workdir": str(agent_tools.workdir()),
                    "platform": f"{platform.system()} {platform.machine()}",
                    "local_only": not allow_remote(),
                    "cloud": is_cloud(),
                })
            elif path == "/api/reminders":
                data = agent_tools._load_data()
                self._send_json(200, {
                    "now": agent_tools._iso(datetime.now().astimezone()),
                    "reminders": [r for r in data["reminders"] if not r.get("done")],
                })
            elif path == "/api/reminders/done":
                payload = self._read_json()
                data = agent_tools._load_data()
                rid = int(payload.get("id", 0))
                for r in data["reminders"]:
                    if int(r.get("id", 0)) == rid:
                        r["done"] = True
                agent_tools._save_data(data)
                self._send_json(200, {"ok": True})
            else:
                self._send_json(404, {"error": "Not found"})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def do_POST(self):
        if not self._local_allowed():
            self._send_json(403, {"error": "This agent answers on this laptop only."})
            return
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/") and not self._authorized():
            self._send_json(401, {"error": "Password needed."})
            return
        try:
            if path == "/api/chat":
                payload = self._read_json()
                message = str(payload.get("message") or "").strip()
                if not message:
                    self._send_json(400, {"error": "Message is empty."})
                    return
                result = chat(
                    message,
                    payload.get("history") or [],
                    bool(payload.get("allow_commands")) and not is_cloud(),
                )
                self._send_json(200, result)
            elif path == "/api/reminders/done":
                self.do_GET()
            else:
                self._send_json(404, {"error": "Not found"})
        except GeminiError as exc:
            self._send_json(502, {"error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"error": f"Server error: {exc}"})


def main() -> None:
    load_env_file()
    # Render sets PORT and needs the server on 0.0.0.0. On the laptop the server stays on 127.0.0.1.
    render_port = (os.environ.get("PORT") or "").strip()
    host = os.environ.get("AGENT_HOST") or ("0.0.0.0" if render_port else "127.0.0.1")
    try:
        port = int(os.environ.get("AGENT_PORT") or render_port or "8765")
    except ValueError:
        port = 8765
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        print(f"Could not start the Krishna server on port {port}: {exc}")
        print("Port " + str(port) + " may be used by another program, or another Krishna is already running.")
        print("Close the other window, or set AGENT_PORT=8766 in the .env file and start again.")
        sys.exit(1)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}"
    print("Krishna is running.")
    print(f"Open this address in your browser: {url}")
    print(f"Home folder: {agent_tools.workdir()}")
    if not api_key():
        print("WARNING: GEMINI_API_KEY is not set. Add it to the .env file.")
    print("Press Ctrl+C to stop.")
    should_open = os.environ.get("AGENT_OPEN_BROWSER")
    if should_open is None:
        should_open = platform.system() == "Windows"
    if should_open == "1":
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAgent stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
