#!/usr/bin/env python3
"""grok-codex: control Grok on your computer from your phone."""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import hmac
import json
import os
import re
import termios
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

GROK_HOME = Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")
SESSIONS_ROOT = GROK_HOME / "sessions"
ACTIVE_PATH = GROK_HOME / "active_sessions.json"
AUTH_DIR = Path(os.environ.get("GROK_CODEX_HOME") or Path.home() / ".grok-codex")
AUTH_FILE = AUTH_DIR / "auth.json"
STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8787

_lock = threading.Lock()
_runs: dict[str, "Run"] = {}
_token = ""
_totp_secret = ""
_session_secret = ""
_bind_host = "0.0.0.0"
_port = DEFAULT_PORT
_yolo = True
_grok_bin = ""
_lan_ip = ""
_public_url = ""
_fail_times: dict[str, list[float]] = {}
_fail_lock = threading.Lock()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def rel_time(value: str | None) -> str:
    dt = parse_ts(value)
    if not dt:
        return ""
    seconds = max(0, int((utc_now() - dt).total_seconds()))
    if seconds < 45:
        return "刚刚"
    if seconds < 3600:
        return f"{seconds // 60} 分钟前"
    if seconds < 86400:
        return f"{seconds // 3600} 小时前"
    days = seconds // 86400
    if days == 1:
        return "昨天"
    if days < 7:
        return f"{days} 天前"
    if days < 30:
        return f"{days // 7} 周前"
    return dt.astimezone().strftime("%Y-%m-%d")


def day_group(value: str | None) -> str:
    dt = parse_ts(value)
    if not dt:
        return "更早"
    local = dt.astimezone()
    today = datetime.now().date()
    delta = (today - local.date()).days
    if delta == 0:
        return "今天"
    if delta == 1:
        return "昨天"
    if delta < 7:
        return "近 7 天"
    return "更早"


def find_grok() -> str:
    env = os.environ.get("GROK_BIN")
    if env and Path(env).exists():
        return env
    candidates = [
        GROK_HOME / "bin" / "grok",
        Path.home() / ".local" / "bin" / "grok",
        Path("/usr/local/bin/grok"),
        Path("/opt/homebrew/bin/grok"),
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    which = subprocess.run(["which", "grok"], capture_output=True, text=True)
    if which.returncode == 0 and which.stdout.strip():
        return which.stdout.strip()
    return "grok"


def _usable_lan(ip: str) -> bool:
    if not ip or ip.startswith("127.") or ip.startswith("169.254."):
        return False
    # Clash/Surge fake-ip and similar tunnels
    if ip.startswith("198.18.") or ip.startswith("198.19."):
        return False
    return True


def lan_ip() -> str:
    for iface in ("en0", "en1", "en2", "eth0", "wlan0"):
        try:
            out = subprocess.run(
                ["ipconfig", "getifaddr", iface],
                capture_output=True,
                text=True,
            )
            ip = out.stdout.strip()
            if out.returncode == 0 and _usable_lan(ip):
                return ip
        except OSError:
            continue
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        if _usable_lan(ip):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def _new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code(secret: str, for_time: float | None = None) -> str:
    pad = "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(secret + pad, casefold=True)
    counter = int((for_time if for_time is not None else time.time()) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def totp_ok(secret: str, code: str) -> bool:
    got = re.sub(r"\D", "", code or "")
    if len(got) != 6:
        return False
    now = time.time()
    for delta in (-1, 0, 1):
        if hmac.compare_digest(totp_code(secret, now + delta * 30), got):
            return True
    return False


def totp_uri(secret: str) -> str:
    host = socket.gethostname().split(".")[0]
    label = urllib.parse.quote(f"grok-codex:{host}", safe=":")
    params = urllib.parse.urlencode(
        {
            "secret": secret,
            "issuer": "grok-codex",
            "algorithm": "SHA1",
            "digits": 6,
            "period": 30,
        }
    )
    return f"otpauth://totp/{label}?{params}"


def save_auth(data: dict[str, str]) -> None:
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    AUTH_FILE.write_text(json.dumps(data, indent=2) + "\n")
    try:
        os.chmod(AUTH_FILE, 0o600)
    except OSError:
        pass


def load_auth(rotate_token: bool = False, reset_2fa: bool = False) -> dict[str, str]:
    data: dict[str, str] = {}
    if not AUTH_FILE.exists():
        for legacy in (
            Path.home() / ".grokcodex" / "auth.json",
            Path.home() / ".grok-remote" / "auth.json",
        ):
            if legacy.exists():
                AUTH_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(legacy, AUTH_FILE)
                break
    if AUTH_FILE.exists():
        try:
            raw = json.loads(AUTH_FILE.read_text())
            if isinstance(raw, dict):
                data = {k: str(v) for k, v in raw.items() if isinstance(v, str)}
        except (OSError, json.JSONDecodeError):
            data = {}
    if rotate_token or len(data.get("token") or "") < 16:
        data["token"] = secrets.token_urlsafe(24)
    if reset_2fa or len(data.get("totp_secret") or "") < 16:
        data["totp_secret"] = _new_totp_secret()
        data["session_secret"] = secrets.token_urlsafe(32)
    if len(data.get("session_secret") or "") < 16:
        data["session_secret"] = secrets.token_urlsafe(32)
    save_auth(data)
    return data


def make_session(ttl: int) -> str:
    payload = f"{int(time.time()) + ttl}.{secrets.token_urlsafe(16)}"
    sig = hmac.new(_session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def session_ok(value: str | None) -> bool:
    if not value or not _session_secret:
        return False
    parts = value.split(".")
    if len(parts) != 3:
        return False
    payload = f"{parts[0]}.{parts[1]}"
    expect = hmac.new(_session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, parts[2]):
        return False
    try:
        return int(parts[0]) > time.time()
    except ValueError:
        return False


def login_allowed(ip: str) -> tuple[bool, str]:
    now = time.time()
    with _fail_lock:
        times = [t for t in _fail_times.get(ip, []) if now - t < 300]
        _fail_times[ip] = times
        if len(times) >= 8:
            return False, "尝试过多，请 5 分钟后再试"
    return True, ""


def login_fail(ip: str) -> None:
    with _fail_lock:
        _fail_times.setdefault(ip, []).append(time.time())


def pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def controlling_tty(pid: int) -> Path | None:
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "tty="],
            capture_output=True,
            text=True,
        )
        name = out.stdout.strip()
        if name and name not in {"??", "?", "ttys???"}:
            path = Path(name) if name.startswith("/") else Path("/dev") / name
            if path.exists():
                return path
    except OSError:
        pass
    try:
        out = subprocess.run(
            ["lsof", "-p", str(pid), "-a", "-d", "0", "-Fn"],
            capture_output=True,
            text=True,
        )
        for line in out.stdout.splitlines():
            if line.startswith("n/dev/"):
                path = Path(line[1:].split()[0])
                if path.exists():
                    return path
    except OSError:
        pass
    return None


def _tty_in(fd: int, data: bytes) -> None:
    """TIOCSTI only works on a pty we own. On the Grok Terminal tty it is EACCES."""
    try:
        for i in range(len(data)):
            fcntl.ioctl(fd, termios.TIOCSTI, data[i : i + 1])
        return
    except OSError:
        os.write(fd, data)


def _pid_comm(pid: int) -> str:
    try:
        return subprocess.check_output(
            ["ps", "-p", str(pid), "-o", "comm="], text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _pid_ppid(pid: int) -> int | None:
    try:
        raw = subprocess.check_output(
            ["ps", "-p", str(pid), "-o", "ppid="], text=True
        ).strip()
        return int(raw) if raw else None
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def ancestor_named(pid: int, names: tuple[str, ...]) -> str | None:
    cur = pid
    for _ in range(10):
        comm = _pid_comm(cur)
        base = Path(comm).name
        if base in names or comm in names:
            return base or comm
        parent = _pid_ppid(cur)
        if not parent or parent in {0, 1} or parent == cur:
            return None
        cur = parent
    return None


def inject_via_terminal(tty: Path, text: str) -> None:
    """Send text+Enter through Terminal's PTY master (`do script in tab`).

    Writing to /dev/ttys* only paints the screen. TIOCSTI is EACCES on
    another process's tty. Terminal.app `do script in tab` writes the
    master side, which is what Grok actually reads.
    """
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    tty_key = tty.name
    script = f'''
set msg to do shell script "printf %s {b64} | base64 -D"
tell application "Terminal"
  repeat with w in windows
    repeat with t in tabs of w
      try
        if (tty of t as string) contains "{tty_key}" then
          do script msg in t
          return
        end if
      end try
    end repeat
  end repeat
  error "no Terminal tab for {tty_key}"
end tell
'''
    proc = subprocess.run(
        ["osascript"],
        input=script,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "osascript failed").strip()
        raise RuntimeError(f"没法写入 Terminal 标签页: {err}")


def inject_into_tui(pid: int, text: str) -> None:
    """Submit a prompt into the live Grok TUI as real keystrokes."""
    tty = controlling_tty(pid)
    if not tty:
        raise RuntimeError("找不到电脑 TUI 的终端")
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    if ancestor_named(pid, ("Terminal",)):
        inject_via_terminal(tty, body)
        return
    flags = os.O_RDWR | getattr(os, "O_NOCTTY", 0)
    fd = os.open(str(tty), flags)
    try:
        _tty_in(fd, ("\x1b[200~" + body + "\x1b[201~").encode("utf-8"))
        time.sleep(0.08)
        _tty_in(fd, b"\r")
        time.sleep(0.04)
        _tty_in(fd, b"\x1b[13;2~")
        _tty_in(fd, b"\x1b[13;5~")
        _tty_in(fd, b"\x0f")
    finally:
        os.close(fd)


def load_active() -> dict[str, dict[str, Any]]:
    if not ACTIVE_PATH.exists():
        return {}
    try:
        rows = json.loads(ACTIVE_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    live: dict[str, dict[str, Any]] = {}
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            sid = row.get("session_id")
            if not sid:
                continue
            if pid_alive(row.get("pid")):
                live[sid] = row
    return live


def group_cwd(group_dir: Path) -> str:
    marker = group_dir / ".cwd"
    if marker.exists():
        try:
            text = marker.read_text().strip()
            if text:
                return text
        except OSError:
            pass
    return urllib.parse.unquote(group_dir.name)


def read_summary(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    info = data.get("info") if isinstance(data.get("info"), dict) else {}
    sid = info.get("id") or path.parent.name
    cwd = info.get("cwd") or group_cwd(path.parent.parent)
    title = (
        data.get("generated_title")
        or data.get("session_summary")
        or data.get("last_turn_summary")
        or "未命名会话"
    )
    preview = (
        data.get("last_turn_summary")
        or data.get("last_recap")
        or data.get("session_summary")
        or ""
    )
    if isinstance(preview, str) and len(preview) > 160:
        preview = preview[:160].rstrip() + "…"
    updated = data.get("last_active_at") or data.get("updated_at") or data.get("created_at")
    return {
        "id": sid,
        "title": str(title).strip() or "未命名会话",
        "preview": str(preview).strip(),
        "cwd": cwd,
        "cwd_name": Path(cwd).name or cwd,
        "created_at": data.get("created_at"),
        "updated_at": updated,
        "relative_time": rel_time(updated),
        "group": day_group(updated),
        "model": data.get("current_model_id") or "",
        "agent": data.get("agent_name") or "",
        "messages": data.get("num_chat_messages") or data.get("num_messages") or 0,
        "parent_id": data.get("parent_session_id"),
        "path": str(path.parent),
    }


def list_sessions() -> list[dict[str, Any]]:
    if not SESSIONS_ROOT.exists():
        return []
    live = load_active()
    items: list[dict[str, Any]] = []
    for summary in SESSIONS_ROOT.glob("*/*/summary.json"):
        row = read_summary(summary)
        if row:
            items.append(row)
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for row in items:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        active = live.get(row["id"])
        row["live"] = bool(active)
        row["pid"] = active.get("pid") if active else None
        unique.append(row)
    unique.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    return unique


def session_dir(session_id: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-fA-F-]{16,80}", session_id):
        return None
    matches = list(SESSIONS_ROOT.glob(f"*/{session_id}"))
    if not matches:
        matches = list(SESSIONS_ROOT.glob(f"*/*/{session_id}"))
    return matches[0] if matches else None


def session_detail(session_id: str) -> dict[str, Any] | None:
    path = session_dir(session_id)
    if not path:
        return None
    summary = read_summary(path / "summary.json")
    if not summary:
        return None
    live = load_active()
    active = live.get(session_id)
    summary["live"] = bool(active)
    summary["pid"] = active.get("pid") if active else None
    updates = path / "updates.jsonl"
    summary["updates_path"] = str(updates)
    summary["updates_size"] = updates.stat().st_size if updates.exists() else 0
    running = any(
        run.session_id == session_id and run.alive for run in list(_runs.values())
    )
    summary["running"] = running
    return summary


def _update_kind(payload: dict[str, Any]) -> str:
    update = payload.get("update") or {}
    if isinstance(update, dict) and update.get("sessionUpdate"):
        return str(update["sessionUpdate"])
    return str(payload.get("sessionUpdate") or "")


def _text_of(update: dict[str, Any]) -> str:
    content = update.get("content")
    if isinstance(content, dict):
        text = content.get("text")
        if isinstance(text, str):
            return text
    if isinstance(content, str):
        return content
    return ""


def _tool_info(update: dict[str, Any]) -> dict[str, Any]:
    meta = update.get("_meta") if isinstance(update.get("_meta"), dict) else {}
    tool = meta.get("x.ai/tool") if isinstance(meta.get("x.ai/tool"), dict) else {}
    raw = update.get("rawInput") if isinstance(update.get("rawInput"), dict) else {}
    name = (
        tool.get("name")
        or update.get("title")
        or raw.get("name")
        or "tool"
    )
    title = update.get("title") or tool.get("label") or name
    status = update.get("status") or "in_progress"
    detail = ""
    for key in ("target_file", "path", "command", "query", "url", "pattern"):
        val = raw.get(key)
        if isinstance(val, str) and val:
            detail = val
            break
    if not detail:
        loc = update.get("locations")
        if isinstance(loc, list) and loc and isinstance(loc[0], dict):
            detail = str(loc[0].get("path") or "")
    return {
        "id": update.get("toolCallId") or "",
        "name": str(name),
        "title": str(title),
        "status": str(status),
        "detail": detail,
    }


def fold_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    tools: dict[str, dict[str, Any]] = {}

    def flush() -> None:
        nonlocal current
        if current:
            items.append(current)
            current = None

    for event in events:
        params = event.get("params") if isinstance(event.get("params"), dict) else event
        update = params.get("update") if isinstance(params.get("update"), dict) else params
        kind = _update_kind(params if isinstance(params, dict) else event)
        if kind in {"user_message_chunk", "agent_message_chunk", "agent_thought_chunk"}:
            mapped = {
                "user_message_chunk": "user",
                "agent_message_chunk": "assistant",
                "agent_thought_chunk": "thought",
            }[kind]
            text = _text_of(update)
            if current and current.get("kind") == mapped:
                current["text"] += text
            else:
                flush()
                current = {"id": f"m-{len(items)}", "kind": mapped, "text": text}
        elif kind == "tool_call":
            flush()
            info = _tool_info(update)
            item = {
                "id": info["id"] or f"t-{len(items)}",
                "kind": "tool",
                "text": info["title"],
                "tool": info,
            }
            tools[info["id"]] = item
            items.append(item)
        elif kind == "tool_call_update":
            info = _tool_info(update)
            existing = tools.get(info["id"])
            if existing:
                existing["tool"].update({k: v for k, v in info.items() if v})
                existing["text"] = existing["tool"].get("title") or existing["text"]
            else:
                flush()
                item = {
                    "id": info["id"] or f"t-{len(items)}",
                    "kind": "tool",
                    "text": info["title"],
                    "tool": info,
                }
                tools[info["id"]] = item
                items.append(item)
        elif kind in {"text", "thought", "tool_call", "tool_call_update"}:
            # streaming-json (headless) uses type, not sessionUpdate
            pass
    flush()
    return items


def read_jsonl_tail(path: Path, max_bytes: int, before: int | None) -> tuple[list[dict[str, Any]], int, int | None]:
    if not path.exists():
        return [], 0, None
    size = path.stat().st_size
    end = size if before is None else max(0, min(before, size))
    start = max(0, end - max_bytes)
    with path.open("rb") as fh:
        fh.seek(start)
        blob = fh.read(end - start)
    if start > 0:
        nl = blob.find(b"\n")
        if nl >= 0:
            start += nl + 1
            blob = blob[nl + 1 :]
    events: list[dict[str, Any]] = []
    for line in blob.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    next_before = start if start > 0 else None
    return events, size, next_before


def transcript(session_id: str, before: int | None = None, max_bytes: int = 1_500_000) -> dict[str, Any] | None:
    detail = session_detail(session_id)
    if not detail:
        return None
    path = Path(detail["updates_path"])
    events, size, next_before = read_jsonl_tail(path, max_bytes, before)
    items = fold_events(events)
    # keep the last slice if we over-folded a huge tail
    if len(items) > 180:
        items = items[-180:]
    if before is None and not any(i.get("kind") == "user" for i in items) and path.exists():
        with path.open("rb") as fh:
            blob = fh.read(180_000)
        nl = blob.rfind(b"\n")
        if nl > 0:
            blob = blob[:nl]
        head: list[dict[str, Any]] = []
        for line in blob.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                head.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        users = [i for i in fold_events(head) if i.get("kind") == "user"]
        if users:
            items = users[:2] + items
    return {
        "session": detail,
        "items": items,
        "file_size": size,
        "next_before": next_before,
        "cursor": size,
    }


def sync_since(session_id: str, since: int) -> dict[str, Any] | None:
    detail = session_detail(session_id)
    if not detail:
        return None
    path = Path(detail["updates_path"])
    if not path.exists():
        return {"session": detail, "items": [], "file_size": 0, "cursor": 0}
    size = path.stat().st_size
    if since < 0:
        since = 0
    if since > size:
        since = 0
    if since == size:
        return {"session": detail, "items": [], "file_size": size, "cursor": since}
    with path.open("rb") as fh:
        fh.seek(since)
        blob = fh.read()
    last_nl = blob.rfind(b"\n")
    if last_nl < 0:
        return {"session": detail, "items": [], "file_size": size, "cursor": since}
    complete = blob[: last_nl + 1]
    cursor = since + len(complete)
    events: list[dict[str, Any]] = []
    for line in complete.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {
        "session": detail,
        "items": fold_events(events),
        "file_size": size,
        "cursor": cursor,
    }


def recent_cwds(limit: int = 12) -> list[dict[str, str]]:
    seen: list[dict[str, str]] = []
    used: set[str] = set()
    for row in list_sessions():
        cwd = row.get("cwd") or ""
        if not cwd or cwd in used:
            continue
        used.add(cwd)
        seen.append({"path": cwd, "name": Path(cwd).name or cwd})
        if len(seen) >= limit:
            break
    home = str(Path.home())
    if home not in used:
        seen.append({"path": home, "name": Path.home().name})
    return seen


class Run:
    def __init__(self, prompt: str, cwd: str, session_id: str | None) -> None:
        self.id = str(uuid.uuid4())
        self.prompt = prompt
        self.cwd = cwd
        self.session_id = session_id
        self.proc: subprocess.Popen[str] | None = None
        self.alive = True
        self.events: list[dict[str, Any]] = []
        self.cv = threading.Condition()
        self.exit_code: int | None = None
        self.error: str | None = None

    def push(self, event: dict[str, Any]) -> None:
        with self.cv:
            self.events.append(event)
            self.cv.notify_all()

    def start(self) -> None:
        cmd = [
            _grok_bin,
            "-p",
            self.prompt,
            "--cwd",
            self.cwd,
            "--output-format",
            "streaming-json",
            "--no-auto-update",
        ]
        if _yolo:
            cmd.append("--always-approve")
        if self.session_id:
            cmd.extend(["--resume", self.session_id])
        env = os.environ.copy()
        env.setdefault("GROK_DISABLE_AUTOUPDATER", "1")
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
        except OSError as exc:
            self.alive = False
            self.error = str(exc)
            self.push({"type": "error", "message": f"无法启动 grok: {exc}"})
            self.push({"type": "end", "ok": False})
            return
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    event = {"type": "log", "data": line}
                if event.get("sessionId") and not self.session_id:
                    self.session_id = event["sessionId"]
                if event.get("type") == "end" and event.get("sessionId"):
                    self.session_id = event["sessionId"]
                self.push(event)
        finally:
            code = self.proc.wait()
            self.exit_code = code
            self.alive = False
            if code not in (0, None) and not self.error:
                self.error = f"grok 退出码 {code}"
            self.push(
                {
                    "type": "end",
                    "ok": code == 0,
                    "sessionId": self.session_id,
                    "exitCode": code,
                    "error": self.error,
                }
            )

    def _read_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        buf: list[str] = []
        for line in self.proc.stderr:
            text = line.rstrip()
            if not text:
                continue
            buf.append(text)
            if len(buf) > 30:
                buf = buf[-30:]
            self.push({"type": "log", "data": text})
        if self.proc.returncode not in (0, None) and buf:
            self.error = "\n".join(buf[-8:])

    def cancel(self) -> None:
        proc = self.proc
        if not proc or proc.poll() is not None:
            return
        try:
            proc.send_signal(signal.SIGINT)
        except OSError:
            pass
        threading.Timer(2.0, self._kill).start()

    def _kill(self) -> None:
        proc = self.proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


def start_run(prompt: str, cwd: str, session_id: str | None) -> Run:
    run = Run(prompt, cwd, session_id)
    with _lock:
        _runs[run.id] = run
    run.start()
    return run


def get_run(run_id: str) -> Run | None:
    with _lock:
        return _runs.get(run_id)


class Handler(BaseHTTPRequestHandler):
    server_version = "grok-codex/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _json(self, code: int, payload: Any, cookies: list[str] | None = None) -> None:
        blob = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(blob)))
        self.send_header("Cache-Control", "no-store")
        for cookie in cookies or []:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(blob)

    def _bytes(self, code: int, data: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def cookies(self) -> dict[str, str]:
        out: dict[str, str] = {}
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            name, _, value = part.strip().partition("=")
            if name:
                out[name] = urllib.parse.unquote(value)
        return out

    def via_tunnel(self) -> bool:
        return bool(
            self.headers.get("CF-Connecting-IP")
            or self.headers.get("Cf-Connecting-Ip")
            or self.headers.get("X-Forwarded-Proto")
        )

    def is_local_browser(self) -> bool:
        if self.via_tunnel():
            return False
        return self.client_address[0] in {"127.0.0.1", "::1"}

    def client_ip(self) -> str:
        cf = self.headers.get("CF-Connecting-IP") or self.headers.get("Cf-Connecting-Ip")
        if cf:
            return cf.strip()
        forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return forwarded or self.client_address[0]

    def pairing_token_ok(self, extra: str | None = None) -> bool:
        candidates = [extra]
        auth = self.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            candidates.append(auth.split(" ", 1)[1].strip())
        candidates.append(self.cookies().get("gr_token"))
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        candidates.append((qs.get("k") or [None])[0])
        for got in candidates:
            if got and hmac.compare_digest(got, _token):
                return True
        return False

    def session_valid(self) -> bool:
        return session_ok(self.cookies().get("gr_sess"))

    def token_ok(self) -> bool:
        if self.is_local_browser():
            return True
        return self.session_valid()

    def require_auth(self) -> bool:
        if self.token_ok():
            return True
        self._json(401, {"error": "unauthorized", "need": "totp"})
        return False

    def _cookie(self, name: str, value: str, max_age: int) -> str:
        parts = [
            f"{name}={urllib.parse.quote(value)}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip()
        if proto == "https" or self.via_tunnel():
            parts.append("Secure")
        return "; ".join(parts)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in {"/", "/index.html"}:
            return self.serve_static("index.html", "text/html; charset=utf-8")
        if path == "/manifest.webmanifest":
            return self.serve_static("manifest.webmanifest", "application/manifest+json")
        if path == "/sw.js":
            return self.serve_static("sw.js", "text/javascript; charset=utf-8")
        if path.startswith("/static/"):
            name = path[len("/static/") :]
            return self.serve_static(name)

        if path == "/api/meta":
            return self._json(
                200,
                {
                    "ok": True,
                    "lan": _lan_ip,
                    "port": _port,
                    "host": socket.gethostname(),
                    "yolo": _yolo,
                    "authed": self.token_ok(),
                    "local": self.is_local_browser(),
                    "totp": True,
                    "public_url": _public_url or "",
                },
            )

        if path == "/api/pair-url":
            # pairing secrets only from the Mac browser, never via the tunnel
            if self.is_local_browser():
                phone = phone_url()
                return self._json(
                    200,
                    {
                        "url": phone,
                        "lan": _lan_ip,
                        "port": _port,
                        "public_url": _public_url or "",
                        "totp_uri": totp_uri(_totp_secret),
                        "totp_secret": _totp_secret,
                    },
                )
            return self._json(403, {"error": "local only"})

        if path == "/api/sessions":
            if not self.require_auth():
                return
            q = (qs.get("q") or [""])[0].strip().lower()
            rows = list_sessions()
            if q:
                rows = [
                    r
                    for r in rows
                    if q in (r.get("title") or "").lower()
                    or q in (r.get("preview") or "").lower()
                    or q in (r.get("cwd") or "").lower()
                    or q in (r.get("id") or "").lower()
                ]
            return self._json(200, {"sessions": rows, "cwds": recent_cwds()})

        if path.startswith("/api/sessions/") and path.endswith("/transcript"):
            if not self.require_auth():
                return
            sid = path.split("/")[3]
            before = qs.get("before")
            before_n = int(before[0]) if before and before[0].isdigit() else None
            data = transcript(sid, before=before_n)
            if not data:
                return self._json(404, {"error": "session not found"})
            return self._json(200, data)

        if path.startswith("/api/sessions/") and path.endswith("/sync"):
            if not self.require_auth():
                return
            sid = path.split("/")[3]
            raw_since = (qs.get("since") or ["0"])[0]
            since_n = int(raw_since) if raw_since.isdigit() else 0
            data = sync_since(sid, since_n)
            if not data:
                return self._json(404, {"error": "session not found"})
            return self._json(200, data)

        if path.startswith("/api/sessions/") and path.endswith("/live"):
            if not self.require_auth():
                return
            sid = path.split("/")[3]
            return self.stream_file_tail(sid, qs)

        if path.startswith("/api/runs/") and path.endswith("/events"):
            if not self.require_auth():
                return
            run_id = path.split("/")[3]
            return self.stream_run(run_id)

        if path.startswith("/api/sessions/") and path.count("/") == 3:
            if not self.require_auth():
                return
            sid = path.rsplit("/", 1)[-1]
            data = session_detail(sid)
            if not data:
                return self._json(404, {"error": "session not found"})
            return self._json(200, data)

        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/login":
            return self.handle_login()
        if path == "/api/logout":
            return self._json(
                200,
                {"ok": True},
                cookies=[
                    self._cookie("gr_sess", "", 0),
                    self._cookie("gr_token", "", 0),
                ],
            )
        if not self.require_auth():
            return
        body = self._read_json()

        if path == "/api/sessions" or path == "/api/prompt":
            prompt = str(body.get("prompt") or "").strip()
            if not prompt:
                return self._json(400, {"error": "prompt required"})
            session_id = body.get("session_id")
            cwd = str(body.get("cwd") or "").strip()
            if session_id:
                detail = session_detail(str(session_id))
                if not detail:
                    return self._json(404, {"error": "session not found"})
                cwd = cwd or detail["cwd"]
                session_id = detail["id"]
                if detail.get("live") and detail.get("pid"):
                    try:
                        inject_into_tui(int(detail["pid"]), prompt)
                    except (OSError, RuntimeError) as exc:
                        return self._json(
                            500,
                            {
                                "error": f"没法写进电脑 TUI: {exc}",
                                "live": True,
                                "session_id": session_id,
                            },
                        )
                    return self._json(
                        200,
                        {
                            "injected": True,
                            "session_id": session_id,
                            "cwd": cwd or detail["cwd"],
                        },
                    )
            cwd = cwd or str(Path.home())
            if not Path(cwd).is_dir():
                return self._json(400, {"error": f"cwd 不存在: {cwd}"})
            run = start_run(prompt, cwd, session_id)
            return self._json(
                200,
                {"run_id": run.id, "session_id": run.session_id, "cwd": cwd},
            )

        if path.startswith("/api/runs/") and path.endswith("/cancel"):
            run_id = path.split("/")[3]
            run = get_run(run_id)
            if not run:
                return self._json(404, {"error": "run not found"})
            run.cancel()
            return self._json(200, {"ok": True})

        self._json(404, {"error": "not found"})

    def handle_login(self) -> None:
        body = self._read_json()
        ip = self.client_ip()
        allowed, reason = login_allowed(ip)
        if not allowed:
            return self._json(429, {"error": reason, "need": "totp"})
        if self.is_local_browser():
            ttl = 7 * 24 * 3600
            return self._json(
                200,
                {"ok": True, "local": True},
                cookies=[self._cookie("gr_sess", make_session(ttl), ttl)],
            )
        k = str(body.get("k") or "")
        if not self.pairing_token_ok(k):
            login_fail(ip)
            return self._json(401, {"error": "链接无效，请用电脑上最新的配对链接", "need": "totp"})
        if not totp_ok(_totp_secret, str(body.get("code") or "")):
            login_fail(ip)
            return self._json(401, {"error": "验证码不对或已过期", "need": "totp"})
        remember = bool(body.get("remember"))
        ttl = 7 * 24 * 3600 if remember else 12 * 3600
        cookies = [
            self._cookie("gr_sess", make_session(ttl), ttl),
            self._cookie("gr_token", _token, ttl),
        ]
        return self._json(200, {"ok": True, "ttl": ttl}, cookies=cookies)

    def serve_static(self, name: str, content_type: str | None = None) -> None:
        safe = Path(name).name
        path = STATIC_DIR / safe
        if not path.exists() or not path.is_file():
            return self._json(404, {"error": "missing static file"})
        data = path.read_bytes()
        types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".webmanifest": "application/manifest+json",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".json": "application/json",
        }
        ctype = content_type or types.get(path.suffix, "application/octet-stream")
        self._bytes(200, data, ctype)

    def _sse_headers(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _sse(self, event: dict[str, Any]) -> bool:
        try:
            blob = f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")
            self.wfile.write(blob)
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False

    def stream_run(self, run_id: str) -> None:
        run = get_run(run_id)
        if not run:
            return self._json(404, {"error": "run not found"})
        self._sse_headers()
        idx = 0
        while True:
            with run.cv:
                while idx >= len(run.events) and run.alive:
                    run.cv.wait(timeout=15)
                    if idx >= len(run.events):
                        if not self._sse({"type": "ping"}):
                            return
                batch = list(run.events)[idx:]
                idx = len(run.events)
                done = not run.alive and idx >= len(run.events)
            for event in batch:
                if not self._sse(event):
                    return
            if done:
                return

    def stream_file_tail(self, session_id: str, qs: dict[str, list[str]]) -> None:
        detail = session_detail(session_id)
        if not detail:
            return self._json(404, {"error": "session not found"})
        path = Path(detail["updates_path"])
        since = 0
        raw = (qs.get("since") or ["0"])[0]
        if raw.isdigit():
            since = int(raw)
        self._sse_headers()
        last_ping = time.time()
        while True:
            if path.exists():
                size = path.stat().st_size
                if size > since:
                    with path.open("rb") as fh:
                        fh.seek(since)
                        chunk = fh.read(size - since)
                    text = chunk.decode("utf-8", errors="replace")
                    if since > 0 and not chunk.startswith(b"{") and "\n" in text:
                        text = text.split("\n", 1)[-1]
                    events = []
                    for line in text.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            events.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
                    folded = fold_events(events)
                    if folded and not self._sse(
                        {"type": "append", "items": folded, "file_size": size}
                    ):
                        return
                    since = size
            if time.time() - last_ping > 12:
                if not self._sse({"type": "ping"}):
                    return
                last_ping = time.time()
            time.sleep(0.7)


def phone_url() -> str:
    if _public_url:
        return f"{_public_url}/?k={urllib.parse.quote(_token)}"
    return f"http://{_lan_ip}:{_port}/?k={urllib.parse.quote(_token)}"


def find_cloudflared() -> str | None:
    env = os.environ.get("CLOUDFLARED_BIN")
    if env and Path(env).exists():
        return env
    which = subprocess.run(["which", "cloudflared"], capture_output=True, text=True)
    if which.returncode == 0 and which.stdout.strip():
        return which.stdout.strip()
    for path in (
        Path("/opt/homebrew/bin/cloudflared"),
        Path("/usr/local/bin/cloudflared"),
        Path.home() / "bin" / "cloudflared",
    ):
        if path.exists():
            return str(path)
    return None


def start_cloudflare_tunnel(port: int) -> tuple[subprocess.Popen[str], str]:
    binary = find_cloudflared()
    if not binary:
        raise RuntimeError(
            "没有 cloudflared。先执行: brew install cloudflared"
        )
    proc = subprocess.Popen(
        [
            binary,
            "tunnel",
            "--url",
            f"http://127.0.0.1:{port}",
            "--no-autoupdate",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    url = ""
    deadline = time.time() + 30
    leftover: list[str] = []

    def drain() -> None:
        assert proc.stdout
        for line in proc.stdout:
            leftover.append(line)

    assert proc.stdout
    while time.time() < deadline:
        if proc.poll() is not None:
            rest = proc.stdout.read() or ""
            raise RuntimeError(f"cloudflared 退出: {rest[-800:]}")
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.05)
            continue
        match = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
        if match:
            url = match.group(0).rstrip("/")
            break
    if not url:
        proc.terminate()
        raise RuntimeError("cloudflared 没有给出公网地址，请重试")
    threading.Thread(target=drain, daemon=True).start()
    return proc, url


def print_banner(remote: str, local_url: str) -> None:
    line = "─" * 54
    print()
    print(line)
    print("  grok-codex")
    print(f"  本机:   {local_url}")
    print(f"  手机:   {remote}")
    print("  4G / 任何网络打开上面的链接")
    print("  手机还要输入 Google Authenticator 动态码才有权操控这台电脑")
    print("  Keep this process running. Your computer must stay awake.")
    print("  手机发消息会在电脑上跑 grok --always-approve")
    print(line)
    print()


def main() -> int:
    global _token, _totp_secret, _session_secret, _bind_host, _port, _yolo, _grok_bin, _lan_ip, _public_url
    parser = argparse.ArgumentParser(
        description="grok-codex: control Grok on this computer from your phone"
    )
    parser.add_argument("--host", default=None, help="监听地址，默认公网模式为 127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--rotate-token", action="store_true")
    parser.add_argument("--reset-2fa", action="store_true", help="重新生成验证器密钥，旧动态码立刻失效")
    parser.add_argument("--no-open", action="store_true", help="不要自动打开配对页")
    parser.add_argument(
        "--local",
        action="store_true",
        help="只走局域网，不创建公网隧道",
    )
    parser.add_argument(
        "--ask",
        action="store_true",
        help="不要自动批准工具（手机端将无法点批准，一般不要开）",
    )
    args = parser.parse_args()

    remote = not args.local
    _bind_host = args.host or ("127.0.0.1" if remote else "0.0.0.0")
    _port = args.port
    _yolo = not args.ask
    auth = load_auth(rotate_token=args.rotate_token, reset_2fa=args.reset_2fa)
    _token = auth["token"]
    _totp_secret = auth["totp_secret"]
    _session_secret = auth["session_secret"]
    _grok_bin = find_grok()
    _lan_ip = lan_ip()

    if not STATIC_DIR.exists():
        print(f"缺少静态文件目录: {STATIC_DIR}", file=sys.stderr)
        return 1

    httpd = ThreadingHTTPServer((_bind_host, _port), Handler)
    httpd.daemon_threads = True
    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()
    tunnel_proc: subprocess.Popen[str] | None = None
    local_url = f"http://127.0.0.1:{_port}/"

    sys.stdout.reconfigure(line_buffering=True)
    if remote:
        print("正在创建公网隧道（手机用 4G 也能打开）…", flush=True)
        try:
            tunnel_proc, _public_url = start_cloudflare_tunnel(_port)
        except RuntimeError as exc:
            print(f"公网隧道失败: {exc}", file=sys.stderr)
            httpd.shutdown()
            return 1
        AUTH_DIR.mkdir(parents=True, exist_ok=True)
        (AUTH_DIR / "last_url.txt").write_text(phone_url() + "\n")

    print_banner(phone_url(), local_url)

    if not args.no_open:
        pair = f"http://127.0.0.1:{_port}/?k={urllib.parse.quote(_token)}#pair"
        try:
            subprocess.Popen(["open", pair], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    try:
        while True:
            time.sleep(1)
            if tunnel_proc and tunnel_proc.poll() is not None:
                print("公网隧道断了，正在退出", file=sys.stderr)
                break
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        if tunnel_proc and tunnel_proc.poll() is None:
            tunnel_proc.terminate()
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
