"""Spacebasic meal-booking runner (browser automation with Playwright).

Modes:
  python spacebasic.py --login    Open the Spacebasic login page in Edge. Log in
                                  once (OTP). The session is kept in a browser
                                  profile, so later runs stay logged in.
  python spacebasic.py --book     Book the meal now, using the saved session.
  python spacebasic.py --run      Stay running and book on the set days and time.
  python spacebasic.py --check    Show settings and check if the steps file is ready.

Settings come from .env:
  SPACEBASIC_URL        Login page. Default https://portal.spacebasic.com/login
  BOOK_TIME             Time to book, 24-hour format. Default 08:00
  BOOK_DAYS             Days to book. Default mon,tue,wed,thu,fri,sat
  BOOK_MEAL             Meal text used in the steps. Default Lunch
  HEADLESS              1 = run the booking window hidden, 0 = show the window
  BROWSER_CHANNEL       msedge (default on Windows) or "" for bundled Chromium

Booking steps are in data/spacebasic_steps.json, for example:
  {"steps": [
    {"action": "wait_for", "target": {"text": "Mess"}, "timeout": 20},
    {"action": "click", "target": {"text": "Mess"}},
    {"action": "click", "target": {"role": "button", "name": "Book {BOOK_MEAL}"}},
    {"action": "assert_text", "value": "Booked"},
    {"action": "screenshot", "path": "data/spacebasic_last.png"}
  ]}
Targets can use: text, selector, role+name, placeholder, label.
To click inside one section, add "within": for example
  {"within": {"text": "Lunch"}, "role": "button", "name": "Book"}
"""

import json
import os
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
PROFILE_DIR = DATA_DIR / "spacebasic_profile"
STEPS_FILE = DATA_DIR / "spacebasic_steps.json"
LOG_FILE = DATA_DIR / "spacebasic_log.txt"
ERROR_SHOT = DATA_DIR / "spacebasic_error.png"

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# --------------------------------------------------------------------------
# Config and helpers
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
    value = os.environ.get(name)
    return (value if value is not None else default).strip()


def log(message: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def login_url() -> str:
    return env("SPACEBASIC_URL", "https://portal.spacebasic.com/login")


def book_time() -> str:
    raw = env("BOOK_TIME", "08:00")
    parts = raw.split(":")
    try:
        hh, mm = int(parts[0]), int(parts[1])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    except Exception:
        pass
    return "08:00"


def book_days() -> list:
    raw = env("BOOK_DAYS", "mon,tue,wed,thu,fri,sat").lower()
    days = [DAY_NAMES.index(d.strip()) for d in raw.split(",") if d.strip() in DAY_NAMES]
    return days or [0, 1, 2, 3, 4, 5]


def headless() -> bool:
    return env("HEADLESS", "1") not in ("0", "false", "no")


def browser_channel():
    raw = env("BROWSER_CHANNEL")
    if raw:
        return raw
    return "msedge" if sys.platform == "win32" else None


def launch_context(p, headless_mode: bool):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    kwargs = {"user_data_dir": str(PROFILE_DIR), "headless": headless_mode}
    channel = browser_channel()
    if channel:
        kwargs["channel"] = channel
    kwargs["no_viewport"] = True
    return p.chromium.launch_persistent_context(**kwargs)


def load_steps() -> list:
    if not STEPS_FILE.exists():
        return []
    try:
        data = json.loads(STEPS_FILE.read_text(encoding="utf-8"))
        steps = data.get("steps") if isinstance(data, dict) else data
        return steps if isinstance(steps, list) else []
    except Exception as exc:
        raise RuntimeError(f"Cannot read {STEPS_FILE.name}: {exc}")


def substitute(value: str) -> str:
    return (
        str(value)
        .replace("{BOOK_MEAL}", env("BOOK_MEAL", "Lunch"))
        .replace("{TODAY}", datetime.now().strftime("%d %b %Y"))
    )


# --------------------------------------------------------------------------
# Step engine
# --------------------------------------------------------------------------

CONTAINER_SELECTOR = (
    "div, section, li, tr, td, article, form, main, aside, ul, table, tbody, header, footer, "
    "ion-card, ion-item, mat-card, p-card, nb-card"
)


def _make_locator(base, target: dict):
    """Build a locator from a target spec on a page or on a parent locator."""
    if "selector" in target:
        return base.locator(substitute(target["selector"]))
    if "role" in target:
        name = target.get("name")
        if isinstance(name, str):
            name = substitute(name)
        return base.get_by_role(target["role"], name=name, exact=bool(target.get("exact", False)))
    if "text" in target:
        return base.get_by_text(substitute(target["text"]), exact=bool(target.get("exact", False)))
    if "placeholder" in target:
        return base.get_by_placeholder(substitute(target["placeholder"]))
    if "label" in target:
        return base.get_by_label(substitute(target["label"]))
    raise ValueError(f"Step target is not valid: {target}")


def locate(page, target: dict):
    target = target or {}
    if "within" in target:
        inner = {k: v for k, v in target.items() if k != "within"}
        if not inner:
            raise ValueError(f"Step target needs a field next to 'within': {target}")
        # Find the smallest box that holds both the section label and the inner target.
        container = (
            page.locator(CONTAINER_SELECTOR)
            .filter(has=_make_locator(page, target["within"]))
            .filter(has=_make_locator(page, inner))
            .last
        )
        return _make_locator(container, inner)
    return _make_locator(page, target)


def run_steps(page, steps: list) -> list:
    """Run the booking steps. Returns a list of short descriptions for the log."""
    done = []
    for index, step in enumerate(steps, 1):
        action = (step or {}).get("action", "")
        target = step.get("target") or {}
        timeout_ms = int(float(step.get("timeout", 15)) * 1000)
        label = f"{index}. {action}"
        if target:
            label += f" {json.dumps(target, ensure_ascii=False)}"
        if action == "wait":
            page.wait_for_timeout(int(float(step.get("seconds", 1)) * 1000))
        elif action == "goto":
            page.goto(substitute(step.get("url") or step.get("value") or ""), timeout=timeout_ms)
        elif action == "wait_for":
            locate(page, target).first.wait_for(state="visible", timeout=timeout_ms)
        elif action == "click":
            locator = locate(page, target).first
            locator.wait_for(state="visible", timeout=timeout_ms)
            locator.click(timeout=timeout_ms)
        elif action == "fill":
            locator = locate(page, target).first
            locator.wait_for(state="visible", timeout=timeout_ms)
            locator.fill(substitute(step.get("value", "")), timeout=timeout_ms)
        elif action == "select":
            locator = locate(page, target).first
            locator.wait_for(state="visible", timeout=timeout_ms)
            locator.select_option(substitute(step.get("value", "")), timeout=timeout_ms)
        elif action == "press":
            locator = locate(page, target).first
            locator.press(substitute(step.get("key") or step.get("value") or "Enter"), timeout=timeout_ms)
        elif action == "assert_text":
            page.get_by_text(substitute(step.get("value", "")), exact=False).first.wait_for(
                state="visible", timeout=timeout_ms
            )
        elif action == "screenshot":
            path = Path(substitute(step.get("path") or str(DATA_DIR / "spacebasic_last.png")))
            if not path.is_absolute():
                path = APP_DIR / path
            path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(path), full_page=True)
            label += f" -> {path.name}"
        else:
            raise ValueError(f"Unknown step action: {action}")
        done.append(label)
    return done


# --------------------------------------------------------------------------
# Browser actions
# --------------------------------------------------------------------------

def is_login_page(url: str) -> bool:
    return not url or "login" in url.lower()


def cmd_login() -> int:
    from playwright.sync_api import sync_playwright

    url = login_url()
    log("Opening the Spacebasic login page. Log in in the opened window (use your email and the OTP).")
    log("This window closes by itself after login is seen. Limit: 10 minutes.")
    with sync_playwright() as p:
        ctx = launch_context(p, headless_mode=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, timeout=60000)
            deadline = time.time() + 600
            ok_since = None
            while time.time() < deadline:
                try:
                    current = page.url
                except Exception:
                    current = url
                if current.startswith("http") and not is_login_page(current):
                    ok_since = ok_since or time.time()
                    if time.time() - ok_since >= 3:
                        log("Login OK. The session is saved. You can close the terminal or run --book.")
                        return 0
                else:
                    ok_since = None
                time.sleep(1)
            log("Login was not seen in 10 minutes. Run --login again.")
            return 1
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def cmd_book() -> int:
    from playwright.sync_api import sync_playwright

    steps = load_steps()
    if not steps:
        log("Booking steps are not set yet. Put the steps in data/spacebasic_steps.json (see README).")
        return 3
    page = None
    ctx = None
    try:
        with sync_playwright() as p:
            ctx = launch_context(p, headless_mode=headless())
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(login_url(), timeout=60000)
            # The site is a single-page app. With a saved login it moves to
            # the home page (module/dashboard) after the page loads. Wait up
            # to 15 seconds for that before we decide a login is needed.
            deadline = time.time() + 15
            while time.time() < deadline and is_login_page(page.url):
                page.wait_for_timeout(500)
            if is_login_page(page.url):
                log("LOGIN NEEDED: Spacebasic asked for a login or OTP. Run: python spacebasic.py --login")
                return 2
            log("Logged in. Running the booking steps.")
            done = run_steps(page, steps)
            for item in done:
                log("  done " + item)
            log("BOOKING DONE.")
            return 0
    except Exception as exc:
        log(f"BOOKING FAILED: {exc}")
        if page is not None:
            try:
                page.screenshot(path=str(ERROR_SHOT), full_page=True)
                log(f"Error screenshot saved: {ERROR_SHOT}")
            except Exception:
                pass
        return 3
    finally:
        if ctx is not None:
            try:
                ctx.close()
            except Exception:
                pass


def cmd_check() -> int:
    steps = load_steps()
    print("Spacebasic settings")
    print(f"  Login page : {login_url()}")
    print(f"  Book time  : {book_time()} on {','.join(DAY_NAMES[d] for d in book_days())}")
    print(f"  Meal text  : {env('BOOK_MEAL', 'Lunch')}")
    print(f"  Headless   : {headless()}")
    print(f"  Saved login: {'yes' if PROFILE_DIR.exists() else 'no (run --login first)'}")
    print(f"  Steps file : {'yes, ' + str(len(steps)) + ' steps' if steps else 'MISSING (data/spacebasic_steps.json)'}")
    try:
        import playwright  # noqa: F401
        print("  Playwright : installed")
    except ImportError:
        print("  Playwright : NOT installed. Run: pip install playwright")
    return 0


def is_due(now: datetime, days: list, target_time: str, last_date) -> bool:
    return (
        now.weekday() in days
        and now.strftime("%H:%M") == target_time
        and last_date != now.date()
    )


def cmd_run() -> int:
    target_time = book_time()
    days = book_days()
    log(f"Scheduler started. Booking at {target_time} on {','.join(DAY_NAMES[d] for d in days)}.")
    if not STEPS_FILE.exists():
        log("WARNING: data/spacebasic_steps.json is missing. Booking will fail until you add it.")
    last_date = None
    while True:
        now = datetime.now()
        if is_due(now, days, target_time, last_date):
            last_date = now.date()
            log("Time to book. Starting the booking now.")
            try:
                code = cmd_book()
            except Exception:
                log("BOOKING FAILED with an unexpected error:\n" + traceback.format_exc())
                code = 3
            if code == 2:
                log("Reminder: run --login to log in again (OTP). Booking for today was skipped.")
            elif code == 0:
                log("Booking finished OK.")
        time.sleep(min(15, max(1, 60 - datetime.now().second)))


def install_help() -> int:
    print("Playwright is not installed.")
    print("On Windows, open a terminal in this folder and run:")
    print("  pip install playwright")
    print("Then run this script again. It uses your installed Microsoft Edge, so no browser download is needed.")
    return 1


def main() -> int:
    load_env_file()
    if "--login" not in sys.argv and "--check" not in sys.argv:
        try:
            import playwright  # noqa: F401
        except ImportError:
            return install_help()
    if "--login" in sys.argv:
        return cmd_login()
    if "--book" in sys.argv or "--now" in sys.argv:
        return cmd_book()
    if "--check" in sys.argv:
        return cmd_check()
    if "--run" in sys.argv:
        return cmd_run()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
