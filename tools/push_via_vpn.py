#!/usr/bin/env python3
"""git push 卡住时，走 365VPN 通道推。

做法：把 GitHub 的 IP 段临时路由到 VPN 网卡（tun1），跑 git push，再把路由撤掉。
用法:
  python3 tools/push_via_vpn.py                # 加路由 → git push → 撤路由
  python3 tools/push_via_vpn.py --keep-routes  # 推完保留路由
  python3 tools/push_via_vpn.py --clean        # 只撤掉路由
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VPN_DEV = "tun1"
TABLE = "1000"
BASE_CIDRS = [
    "140.82.112.0/20",
    "143.55.64.0/20",
    "185.199.108.0/22",
    "192.30.252.0/22",
    "20.205.243.0/24",
]


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if check and r.returncode != 0:
        raise SystemExit(f"FAIL {' '.join(cmd)}: {(r.stderr or r.stdout)[:400]}")
    return r


def sudo(cmd: list[str]) -> subprocess.CompletedProcess:
    return run(["sudo", "-n"] + cmd)


def vpn_cidrs() -> list[str]:
    cidrs = list(BASE_CIDRS)
    curl = shutil.which("curl")
    if curl:
        # 从 GitHub 的 meta 拿最新范围（走 VPN 网卡，不依赖直连）
        r = subprocess.run(
            [curl, "--interface", VPN_DEV, "-sS", "-m", "10", "https://api.github.com/meta"],
            capture_output=True,
            text=True,
        )
        if r.returncode == 0:
            try:
                data = json.loads(r.stdout)
                cidrs += [c for c in data.get("git", []) if ":" not in c]
            except Exception:
                pass
    out: list[str] = []
    for c in cidrs:
        if c not in out:
            out.append(c)
    return out


def add_routes(cidrs: list[str]) -> None:
    for c in cidrs:
        sudo(["ip", "route", "replace", c, "dev", VPN_DEV, "table", TABLE])


def del_routes(cidrs: list[str]) -> None:
    for c in cidrs:
        subprocess.run(
            ["sudo", "-n", "ip", "route", "del", c, "dev", VPN_DEV, "table", TABLE],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )


def main() -> int:
    ap = argparse.ArgumentParser(description="走 VPN 通道 git push")
    ap.add_argument("--keep-routes", action="store_true", help="推完保留路由")
    ap.add_argument("--clean", action="store_true", help="只撤掉路由")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--branch", default="main")
    args = ap.parse_args()

    links = run(["ip", "-br", "link"]).stdout
    if VPN_DEV not in links:
        raise SystemExit(f"没找到 VPN 网卡 {VPN_DEV}；365VPN 开着吗？")

    cidrs = vpn_cidrs()
    if args.clean:
        del_routes(cidrs)
        print("已撤掉 GitHub 的 VPN 路由")
        return 0

    print(f"给 {len(cidrs)} 个 GitHub 网段临时加 VPN 路由（{VPN_DEV}）")
    add_routes(cidrs)
    try:
        rc = subprocess.run(["git", "push", args.remote, args.branch], cwd=ROOT).returncode
    finally:
        if not args.keep_routes:
            del_routes(cidrs)
            print("已撤掉临时路由")
        else:
            print("保留路由（--keep-routes）")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
