#!/usr/bin/env python3
"""当 `git push` 卡住时的备用推送：走 GitHub Git Data API。

背景：nuc 到 github.com 的 https 时不时会卡住，但 api.github.com 通常通。
用法:
  python3 tools/push_via_api.py            # 把本地 HEAD 推到 origin/main

前提：本地 HEAD 的父提交就是远端 main（fast-forward），且已装好并登录 `gh`。
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd: list[str], inp: str | None = None, check: bool = True) -> str:
    r = subprocess.run(cmd, input=inp, capture_output=True, text=True, cwd=ROOT)
    if check and r.returncode != 0:
        raise SystemExit(f"FAIL {' '.join(cmd)}: {r.stderr[:500]}")
    return r.stdout.strip()


def gh_api(method: str, path: str, payload: dict | None = None) -> dict:
    cmd = ["gh", "api", "--method", method, path]
    if payload is not None:
        cmd += ["--input", "-"]
    out = run(cmd, json.dumps(payload) if payload is not None else None)
    return json.loads(out) if out else {}


def main() -> int:
    remote = run(["git", "remote", "get-url", "origin"])
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+?)(?:\.git)?$", remote)
    if not m:
        raise SystemExit(f"认不出 origin：{remote}")
    repo = f"repos/{m.group(1)}/{m.group(2)}"

    head = run(["git", "rev-parse", "HEAD"])
    tree = run(["git", "rev-parse", "HEAD^{tree}"])
    parent = run(["git", "rev-parse", "HEAD^"])
    base_tree = run(["git", "rev-parse", "HEAD^^{tree}"])
    msg = run(["git", "log", "-1", "--format=%B"])
    name, email, ats, cts, tz = run(["git", "log", "-1", "--format=%an|%ae|%at|%ct|%ai"]).split("|")
    tz = tz.split()[-1]

    def iso_of(ts: str) -> str:
        out = run(["date", "-d", f"@{ts}", "+%Y-%m-%dT%H:%M:%S%z"])
        return out[:-2] + ":" + out[-2:]

    iso_a, iso_c = iso_of(ats), iso_of(cts)

    remote_head = gh_api("GET", f"{repo}/commits/main").get("sha", "")
    if remote_head == head:
        print("远端已经是这个提交了，无需推送 ✓")
        return 0
    if remote_head != parent:
        raise SystemExit(f"远端 main 是 {remote_head[:7]}，不是本地 HEAD 的父提交 {parent[:7]}；不硬推，请先 git pull。")

    files = [f for f in run(["git", "diff", "--name-only", "-z", "HEAD^", "HEAD"]).split("\0") if f]
    entries = []
    for f in files:
        content = (ROOT / f).read_bytes()
        local_sha = run(["git", "hash-object", f])
        blob = gh_api("POST", f"{repo}/git/blobs", {"content": base64.b64encode(content).decode(), "encoding": "base64"})["sha"]
        if blob != local_sha:
            raise SystemExit(f"blob 不一致：{f}")
        entries.append({"path": f, "mode": "100644", "type": "blob", "sha": blob})
        print(f"blob {f} {blob[:7]}")

    new_tree = gh_api("POST", f"{repo}/git/trees", {"base_tree": base_tree, "tree": entries})["sha"]
    if new_tree != tree:
        raise SystemExit(f"tree 不一致：{new_tree} != {tree}")
    print(f"tree {new_tree[:7]}")

    new_commit = gh_api(
        "POST",
        f"{repo}/git/commits",
        {
            "message": msg,
            "tree": new_tree,
            "parents": [parent],
            "author": {"name": name, "email": email, "date": iso_a},
            "committer": {"name": name, "email": email, "date": iso_c},
        },
    )["sha"]
    print(f"commit {new_commit[:7]}（本地 {head[:7]}）")

    gh_api("PATCH", f"{repo}/git/refs/heads/main", {"sha": new_commit, "force": False})
    print("远端 main 已更新 ✓")

    if new_commit != head:
        # GitHub API 存的提交消息没有结尾换行；本地也补出同一个提交对象，让两边对齐
        ident_a = f"{name} <{email}> {ats} {tz}"
        ident_c = f"{name} <{email}> {cts} {tz}"
        body = f"tree {new_tree}\nparent {parent}\nauthor {ident_a}\ncommitter {ident_c}\n\n{msg.rstrip(chr(10))}"
        raw = f"commit {len(body.encode())}\0".encode() + body.encode()
        if hashlib.sha1(raw).hexdigest() == new_commit:
            run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], body)
            run(["git", "update-ref", "refs/heads/main", new_commit])
            run(["git", "update-ref", "refs/remotes/origin/main", new_commit])
            print("本地分支已对齐到远端提交 ✓")
        else:
            print("注意：本地提交对象和远端不同（内容相同），下次网络好时 git fetch 对齐即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
