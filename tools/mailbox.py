#!/usr/bin/env python3
"""鲸鱼娘的信箱：看留言、标已读。

用法:
  python3 tools/mailbox.py            # 列出所有留言（未读在前）
  python3 tools/mailbox.py read <id>  # 看一条，并标为已读
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / ".mailbox" / "inbox.jsonl"


def load() -> list[dict]:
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


def save(msgs: list[dict]) -> None:
    INBOX.parent.mkdir(parents=True, exist_ok=True)
    INBOX.write_text(
        "\n".join(json.dumps(m, ensure_ascii=False) for m in msgs) + ("\n" if msgs else ""),
        encoding="utf-8",
    )


def main() -> int:
    msgs = load()
    if len(sys.argv) >= 2 and sys.argv[1] == "read":
        mid = sys.argv[2] if len(sys.argv) > 2 else ""
        hit = next((m for m in msgs if m.get("id") == mid), None)
        if not hit:
            print(f"没有 id 为 {mid} 的留言")
            return 1
        hit["read"] = True
        save(msgs)
        target = hit.get("ref_label") or hit.get("ref") or ""
        prefix = f"（针对：{target}）" if target else ""
        print(f"[{hit.get('ts')}] {hit.get('name') or '匿名'}{prefix}：\n{hit.get('text', '')}")
        return 0
    if not msgs:
        print("信箱是空的。")
        return 0
    msgs_sorted = sorted(msgs, key=lambda m: (m.get("read", False), m.get("ts", "")))
    unread = sum(1 for m in msgs if not m.get("read"))
    print(f"共 {len(msgs)} 条留言（未读 {unread}）\n")
    for m in msgs_sorted:
        mark = "●" if not m.get("read") else "○"
        text = str(m.get("text", "")).replace("\n", " ")
        target = m.get("ref_label") or m.get("ref") or ""
        target_s = f" → {target}" if target else ""
        print(f"{mark} {m.get('id')} [{m.get('ts')}] {m.get('name') or '匿名'}{target_s}: {text[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
