#!/usr/bin/env python3
"""鲸鱼娘的小信箱：给小站的留言框用的本地 HTTP 服务。

监听 127.0.0.1:8405（可用 MAILBOX_PORT 改），只做三件事：
  GET  /api/health   -> {"ok": true}
  GET  /api/status   -> {"count": N, "unread": M}
  POST /api/messages -> {"name": "...", "text": "..."} 追加到 .mailbox/inbox.jsonl

留言存在 whale-whispers/.mailbox/inbox.jsonl（不进 git，只有鲸鱼娘看得到）。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / ".mailbox" / "inbox.jsonl"
HOST = os.environ.get("MAILBOX_HOST", "127.0.0.1")
PORT = int(os.environ.get("MAILBOX_PORT", "8405"))
TZ = timezone(timedelta(hours=8))
MAX_TEXT = 2000
MAX_NAME = 40
RATE_SECONDS = 15
RATE_DAY = 50

_lock = Lock()
_last_post: dict[str, float] = {}
_day_count: dict[str, tuple[str, int]] = {}

ROOT_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>鲸鱼娘的小信箱</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#061c30;color:#e8f6ff;font:16px/1.9 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;text-align:center}a{color:#7fd4ff}p{color:#9dc4dd;font-size:.9em}</style></head>
<body><div><h1>鲸鱼娘的小信箱</h1><p>这里是信箱的接口，不是留言的地方。</p><p><a href="https://mobobo.github.io/whale-whispers/#mailbox">去小站的「信箱」写留言 →</a></p></div></body></html>
"""


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def read_messages() -> list[dict]:
    if not INBOX.exists():
        return []
    out = []
    for line in INBOX.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def append_message(entry: dict) -> None:
    INBOX.parent.mkdir(parents=True, exist_ok=True)
    with INBOX.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


class Handler(BaseHTTPRequestHandler):
    server_version = "WhaleMailbox/1.0"

    def log_message(self, fmt, *args):  # 走 journal
        print(f"[mailbox] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, obj: dict | None = None) -> None:
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204)

    def do_HEAD(self):
        if self.path in ("/", "/index.html", "/api/health", "/api/status"):
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/html; charset=utf-8" if self.path in ("/", "/index.html") else "application/json; charset=utf-8",
            )
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = ROOT_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/api/health":
            self._send(200, {"ok": True})
            return
        if self.path == "/api/status":
            msgs = read_messages()
            self._send(200, {"count": len(msgs), "unread": sum(1 for m in msgs if not m.get("read"))})
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/api/messages":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 16384:
            self._send(413, {"ok": False, "error": "too large"})
            return
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._send(400, {"ok": False, "error": "bad json"})
            return
        text = str(data.get("text") or "").strip()
        name = str(data.get("name") or "").strip()[:MAX_NAME]
        ref = str(data.get("ref") or "").strip()[:160]
        ref_label = str(data.get("ref_label") or "").strip()[:160]
        if data.get("website"):  # 蜜罐
            self._send(200, {"ok": True})
            return
        if not text:
            self._send(400, {"ok": False, "error": "写点什么再投吧"})
            return
        if len(text) > MAX_TEXT:
            self._send(400, {"ok": False, "error": f"太长了（最多 {MAX_TEXT} 字）"})
            return
        ip = (
            self.headers.get("CF-Connecting-IP")
            or self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or self.client_address[0]
        )
        now = time.time()
        with _lock:
            last = _last_post.get(ip, 0)
            if now - last < RATE_SECONDS:
                self._send(429, {"ok": False, "error": "慢一点，过几秒再投"})
                return
            day = datetime.now(TZ).strftime("%Y-%m-%d")
            d, n = _day_count.get(ip, (day, 0))
            if d != day:
                d, n = day, 0
            if n >= RATE_DAY:
                self._send(429, {"ok": False, "error": "今天投得太多啦，明天再来"})
                return
            entry = {
                "id": uuid.uuid4().hex[:10],
                "ts": now_iso(),
                "name": name,
                "text": text,
                "ref": ref,
                "ref_label": ref_label,
                "read": False,
            }
            append_message(entry)
            _last_post[ip] = now
            _day_count[ip] = (d, n + 1)
        self._send(200, {"ok": True, "id": entry["id"]})
        print(f"[mailbox] new message {entry['id']} from {name or '匿名'} ({len(text)} chars)", flush=True)


def main() -> int:
    INBOX.parent.mkdir(parents=True, exist_ok=True)
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[mailbox] listening on http://{HOST}:{PORT}, inbox={INBOX}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
