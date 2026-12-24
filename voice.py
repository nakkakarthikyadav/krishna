"""Krishna hands-free voice assistant for Windows. Standard library only.

Say "Krishna" and then a command, for example:
  "Krishna, open WhatsApp"
  "Krishna, open Instagram"
  "Krishna, send a WhatsApp message to Ravi saying I will come at six"
  "Krishna, open youtube.com"
  "Krishna, search who won the cricket match yesterday"

Listen: Windows built-in speech recognition (PowerShell System.Speech).
Speak:  Windows built-in speech (SAPI).

Run:  pythonw voice.py     (no window; start-krishna.vbs does this)
      python voice.py      (shows the log; start-krishna.bat does this)
"""

import difflib
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PS1 = APP_DIR / "voice_listen.ps1"
HISTORY_FILE = APP_DIR / "data" / "voice_history.json"
LOG_FILE = APP_DIR / "data" / "voice_log.txt"
AGENT_LOG_FILE = APP_DIR / "data" / "agent_log.txt"
WAKE_WORDS = ("krishna", "krishnaa", "krishn", "krisna")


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


def log(text: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    line = f"[{stamp}] {text}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d ") + line + "\n")
    except Exception:
        pass


def agent_port() -> int:
    try:
        return int(os.environ.get("AGENT_PORT") or os.environ.get("PORT") or "8765")
    except ValueError:
        return 8765


def api(path: str) -> str:
    return f"http://127.0.0.1:{agent_port()}{path}"


def auth_headers() -> dict:
    headers = {}
    password = (os.environ.get("AGENT_PASSWORD") or "").strip()
    if password:
        headers["X-Agent-Password"] = password
    return headers


def allow_commands() -> bool:
    return (os.environ.get("KRISHNA_VOICE_ALLOW_COMMANDS") or "1").strip() != "0"


# --------------------------------------------------------------------------
# Server control
# --------------------------------------------------------------------------

def agent_up() -> bool:
    try:
        with urllib.request.urlopen(api("/health"), timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_agent() -> bool:
    if agent_up():
        return True
    log("Starting the Krishna server...")
    flags = 0x08000000 if platform.system() == "Windows" else 0  # no extra window
    env = dict(os.environ)
    env["AGENT_OPEN_BROWSER"] = "0"  # voice.py opens the chat page once
    out = None
    try:
        # Keep the server output in a file so we can show the error if it fails.
        AGENT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        out = AGENT_LOG_FILE.open("w", encoding="utf-8")
        subprocess.Popen(
            [sys.executable, "-u", str(APP_DIR / "agent.py")],
            cwd=str(APP_DIR),
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            env=env,
        )
    except Exception as exc:
        log(f"Could not start agent.py: {exc}")
        return False
    finally:
        if out:
            out.close()
    for _ in range(40):
        time.sleep(0.5)
        if agent_up():
            log("Server is running.")
            return True
    try:
        tail = AGENT_LOG_FILE.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
    except Exception:
        tail = []
    log("The Krishna server did not start.")
    for row in tail:
        log("agent: " + row)
    return False


# --------------------------------------------------------------------------
# Speech output (Windows SAPI)
# --------------------------------------------------------------------------

def clean_for_speech(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"```[\s\S]*?```", " code block. ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[*_#>|]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def speak(text: str) -> None:
    clean = clean_for_speech(text)
    if not clean:
        return
    log("Krishna: " + clean)
    if platform.system() != "Windows":
        print(clean)
        return
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = 1; $s.Speak($env:KRISHNA_SPEAK_TEXT)"
    )
    env = dict(os.environ)
    env["KRISHNA_SPEAK_TEXT"] = clean
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
        )
    except Exception as exc:
        log(f"Speak failed: {exc}")


# --------------------------------------------------------------------------
# Chat with the local Krishna server
# --------------------------------------------------------------------------

def load_history() -> list:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_history(items: list) -> None:
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def ask(message: str, history: list) -> dict:
    payload = json.dumps({
        "message": message,
        "history": history,
        "allow_commands": allow_commands(),
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    headers.update(auth_headers())
    req = urllib.request.Request(api("/api/chat"), data=payload, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(body).get("error") or body
        except Exception:
            detail = body
        raise RuntimeError(f"Server error {exc.code}: {detail}")


def send_command(command: str, history: list):
    """Send one voice command. Returns (reply, history)."""
    try:
        data = ask(command, history)
    except Exception:
        # The server may have stopped. Start it again and retry once.
        if not ensure_agent():
            raise
        data = ask(command, history)
    new_history = data.get("history") or history
    if len(new_history) > 30:
        new_history = new_history[-30:]
    save_history(new_history)
    reply = (data.get("reply") or "").strip() or "I did that."
    return reply, new_history


# --------------------------------------------------------------------------
# Wake word loop
# --------------------------------------------------------------------------

def start_listener():
    # Errors go to stdout too, so they are logged at once and cannot block the pipe.
    return subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )


def normalize(text: str) -> str:
    low = re.sub(r"[^a-z0-9' ]", " ", text.lower())
    return re.sub(r"\s+", " ", low).strip()


def _is_wake_word(word: str) -> bool:
    if word in WAKE_WORDS:
        return True
    # Speech recognition often writes the name a little differently (for example
    # "Krishna's" or "Krishn"). Accept close matches too.
    for base in ("krishna", "krishnaa", "krisna"):
        if difflib.SequenceMatcher(None, word, base).ratio() >= 0.8:
            return True
    return False


def split_wake(text: str):
    """Return (wake_found, rest_of_command)."""
    words = normalize(text).split()
    for i, word in enumerate(words):
        if _is_wake_word(word):
            return True, " ".join(words[i + 1:])
    return False, ""


def open_chat_page() -> None:
    """Open the chat page in Chrome or Edge when they exist, because they support voice input."""
    url = api("/")
    if platform.system() == "Windows":
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        ]
        for exe in candidates:
            if exe and os.path.exists(exe):
                try:
                    subprocess.Popen([exe, url])
                    return
                except Exception:
                    pass
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return
        except Exception:
            pass
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main() -> int:
    load_env_file()
    if platform.system() != "Windows":
        print("The Krishna wake word uses Windows speech recognition.")
        print("On this system, start the web page instead: python agent.py")
        return 1
    if not PS1.exists():
        print("voice_listen.ps1 is missing from this folder.")
        return 1
    if not ensure_agent():
        print("Could not start the Krishna server. Run start-krishna.bat once to see the error.")
        return 1

    log(f"Chat page: {api('/')}")
    open_chat_page()
    log("Krishna voice is listening. Say: Krishna, open WhatsApp.  Press Ctrl+C to stop.")
    history = load_history()
    armed = False
    last_spoken = 0.0

    try:
        while True:
            proc = start_listener()
            try:
                for raw in proc.stdout:
                    line = raw.strip()
                    if not line:
                        continue
                    if line.startswith("READY|"):
                        log("Microphone is ready. " + line[6:].strip())
                        continue
                    if line.startswith("INFO|"):
                        log("listener: " + line[5:].strip())
                        continue
                    if not line.startswith("REC|"):
                        log("listener: " + line)
                        continue
                    text = line[4:].strip()
                    if not text:
                        continue
                    # Ignore words that come back from Krishna's own voice.
                    if time.monotonic() - last_spoken < 1.5:
                        continue

                    found, command = split_wake(text)
                    if not found:
                        if armed:
                            armed = False
                            command = normalize(text)
                            found = bool(command)
                    if not found:
                        continue
                    command = re.sub(r"^(please|hey|ok|okay|hi)\s+", "", command).strip()
                    if not command:
                        armed = True
                        last_spoken = time.monotonic()
                        speak("Yes?")
                        last_spoken = time.monotonic()
                        continue

                    log("You: " + command)
                    try:
                        reply, history = send_command(command, history)
                    except Exception as exc:
                        log(f"Error: {exc}")
                        last_spoken = time.monotonic()
                        speak("Sorry, I could not reach my brain. Check the internet and the Gemini key.")
                        last_spoken = time.monotonic()
                        continue
                    # Mark the time before and after speaking, so Krishna's own voice is ignored.
                    last_spoken = time.monotonic()
                    speak(reply)
                    last_spoken = time.monotonic()
            finally:
                if proc.poll() is None:
                    proc.terminate()
            rc = proc.wait()
            log(f"Listener stopped (code {rc}).")
            if rc != 0:
                log(
                    "Speech recognition did not start. Check the message above. "
                    "Make sure a microphone is connected and Windows Speech is installed "
                    "(Settings > Time and language > Speech). Also allow desktop apps to use the microphone "
                    "(Settings > Privacy & security > Microphone). "
                    "Or open the chat page in Chrome or Edge and turn on 'Hands-free (say Krishna)'. "
                    "Trying again in 5 seconds..."
                )
            time.sleep(5)
    except KeyboardInterrupt:
        print("\nKrishna voice stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
