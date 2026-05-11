"""Optional browser-harness screenshot backend.

This adapter keeps browser-harness isolated from the rest of Pipi. It launches or
reuses a dedicated Chrome CDP endpoint, asks browser-harness to navigate and
capture a viewport, then rejects common bot/challenge pages so they do not enter
the material pack as false positives.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen


DEFAULT_CDP_URL = "http://127.0.0.1:9222"
BLOCKED_MARKERS = (
    "cloudflare",
    "just a moment",
    "verify you are human",
    "checking your browser",
    "\u8bf7\u9a8c\u8bc1\u60a8\u662f\u771f\u4eba",
    "\u8bf7\u7a0d\u5019",
)


def _chrome_executable() -> str | None:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "google-chrome",
        "chromium",
        "chromium-browser",
        "msedge",
    ]
    for candidate in candidates:
        if candidate.startswith("/") and Path(candidate).exists():
            return candidate
        if not candidate.startswith("/"):
            try:
                proc = subprocess.run(
                    ["which", candidate],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
            except Exception:
                continue
            path = proc.stdout.strip()
            if proc.returncode == 0 and path:
                return path
    return None


def _cdp_ready(cdp_url: str) -> bool:
    try:
        with urlopen(cdp_url.rstrip("/") + "/json/version", timeout=1.0) as response:
            return response.status == 200
    except Exception:
        return False


def ensure_cdp_browser(
    *,
    cdp_url: str = DEFAULT_CDP_URL,
    profile_dir: str | Path | None = None,
    headless: bool = True,
    startup_timeout: float = 8.0,
) -> tuple[bool, str | None]:
    """Ensure a Chrome DevTools endpoint is reachable."""
    if _cdp_ready(cdp_url):
        return True, None

    chrome = _chrome_executable()
    if not chrome:
        return False, "Chrome/Chromium executable not found"

    port = cdp_url.rstrip("/").rsplit(":", 1)[-1]
    if "/" in port:
        port = port.split("/", 1)[0]
    profile = Path(profile_dir or "/tmp/pipi-browser-harness-profile")
    profile.mkdir(parents=True, exist_ok=True)
    log_path = Path("/tmp/pipi-browser-harness-chrome.log")

    args = [
        chrome,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu",
        "--window-size=1280,1600",
    ]
    if headless:
        args.append("--headless=new")
    args.append("about:blank")

    try:
        log = log_path.open("ab")
        proc = subprocess.Popen(args, stdout=log, stderr=log)
        Path("/tmp/pipi-browser-harness-chrome.pid").write_text(str(proc.pid), encoding="utf-8")
    except Exception as exc:
        return False, f"Chrome launch failed: {exc}"

    deadline = time.time() + startup_timeout
    while time.time() < deadline:
        if _cdp_ready(cdp_url):
            return True, None
        time.sleep(0.25)
    return False, f"Chrome CDP endpoint not ready: {cdp_url}"


def _blocked_page(title: str, body_text: str) -> bool:
    text = f"{title}\n{body_text}".lower()
    return any(marker in text for marker in BLOCKED_MARKERS)


def capture_with_browser_harness(
    url: str,
    out_path: Path,
    *,
    viewport_w: int = 1280,
    viewport_h: int = 1600,
    cdp_url: str = DEFAULT_CDP_URL,
    headless: bool = True,
    timeout: int = 35,
    wait_seconds: float = 4.0,
) -> tuple[bool, dict]:
    """Capture a URL through browser-harness and return (ok, metadata)."""
    ready, error = ensure_cdp_browser(cdp_url=cdp_url, headless=headless)
    if not ready:
        return False, {"backend": "browser-harness", "error": error}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    script = f"""
import json, time
cdp("Emulation.setDeviceMetricsOverride", width={int(viewport_w)}, height={int(viewport_h)}, deviceScaleFactor=1, mobile=False)
new_tab({json.dumps(url)})
time.sleep({float(wait_seconds)})
try:
    js("document.querySelectorAll('[data-testid=\\\"cookieBar\\\"], .gdpr-banner, [aria-label*=\\\"Cookie\\\"], [class*=\\\"cookie\\\" i]').forEach(e => e.remove())")
except Exception:
    pass
info = page_info()
body = ""
try:
    body = js("(document.body && document.body.innerText || '').slice(0, 1200)")
except Exception:
    pass
path = capture_screenshot({json.dumps(str(out_path))}, full=False)
print(json.dumps({{"info": info, "body": body, "path": path}}, ensure_ascii=False))
"""
    env = os.environ.copy()
    env.setdefault("BU_CDP_URL", cdp_url)
    env.setdefault("BU_NAME", "pipi-material-scout")
    cmd = [sys.executable, "-m", "browser_harness.run", "-c", script]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    except Exception as exc:
        return False, {"backend": "browser-harness", "error": str(exc)}

    metadata = {
        "backend": "browser-harness",
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-1200:],
        "stderr_tail": proc.stderr[-1200:],
    }
    if proc.returncode != 0:
        metadata["error"] = (proc.stderr or proc.stdout)[-800:]
        return False, metadata

    payload = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    if payload:
        info = payload.get("info") or {}
        metadata.update({
            "title": info.get("title"),
            "final_url": info.get("url"),
            "body_preview": (payload.get("body") or "")[:300],
        })
        if _blocked_page(str(info.get("title") or ""), str(payload.get("body") or "")):
            metadata["error"] = "blocked_or_challenge_page"
            try:
                out_path.unlink(missing_ok=True)
            except Exception:
                pass
            return False, metadata

    if not out_path.exists() or out_path.stat().st_size < 5000:
        metadata["error"] = "screenshot_missing_or_too_small"
        try:
            out_path.unlink(missing_ok=True)
        except Exception:
            pass
        return False, metadata

    return True, metadata
