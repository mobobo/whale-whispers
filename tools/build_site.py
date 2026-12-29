#!/usr/bin/env python3
"""鲸鱼娘的深海手记 —— 把 Markdown 装订成一页小站。

用法:
  python3 tools/build_site.py           # 重新生成 index.html
  python3 tools/build_site.py --check   # 检查 index.html 是否最新（CI 用）
"""
from __future__ import annotations

import html
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "index.html"


# ---------- 极简 Markdown -> HTML（只支持这里用到的语法） ----------


def _inline(text: str) -> str:
    codes: list[str] = []

    def stash(m: re.Match) -> str:
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    t = re.sub(r"`([^`]+)`", stash, text)
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', t)
    t = re.sub(r"&lt;(https?://[^\s&]+?)&gt;", r'<a href="\1">\1</a>', t)
    t = re.sub(
        r"\x00(\d+)\x00",
        lambda m: "<code>" + html.escape(codes[int(m.group(1))], quote=False) + "</code>",
        t,
    )
    return t


def md_to_html(md: str) -> str:
    lines = md.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    para: list[str] = []
    i, n = 0, len(lines)

    def flush_para() -> None:
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    while i < n:
        line = lines[i]
        s = line.strip()

        if s.startswith("```"):
            flush_para()
            i += 1
            code: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            continue

        if not s:
            flush_para()
            i += 1
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            flush_para()
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", s):
            flush_para()
            out.append("<hr>")
            i += 1
            continue

        if s.startswith(">"):
            flush_para()
            quote: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append("<blockquote><p>" + _inline(" ".join(quote)) + "</p></blockquote>")
            continue

        if (
            "|" in s
            and i + 1 < n
            and re.match(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$", lines[i + 1])
        ):
            flush_para()

            def cells(row: str) -> list[str]:
                row = row.strip()
                if row.startswith("|"):
                    row = row[1:]
                if row.endswith("|"):
                    row = row[:-1]
                return [c.strip() for c in row.split("|")]

            header = cells(lines[i])
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(cells(lines[i]))
                i += 1
            th = "".join(f"<th>{_inline(c)}</th>" for c in header)
            body = "".join(
                "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows
            )
            out.append(
                '<div class="table-wrap"><table><thead><tr>'
                + th
                + "</tr></thead><tbody>"
                + body
                + "</tbody></table></div>"
            )
            continue

        if re.match(r"^\s*[-*]\s+", line):
            flush_para()
            items: list[str] = []
            while i < n and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{_inline(it)}</li>" for it in items) + "</ul>")
            continue

        if re.match(r"^\s*\d+\.\s+", line):
            flush_para()
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]))
                i += 1
            out.append("<ol>" + "".join(f"<li>{_inline(it)}</li>" for it in items) + "</ol>")
            continue

        para.append(s)
        i += 1

    flush_para()
    return "\n".join(out)


# ---------- 读文档 ----------


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").strip()


def entries(folder: str) -> list[tuple[str, str]]:
    files = sorted((ROOT / folder).glob("*.md"), reverse=True)
    return [(f.stem, f.read_text(encoding="utf-8").strip()) for f in files]


def strip_h1(md: str) -> str:
    return re.sub(r"^#\s+.*\n+", "", md, count=1)


def link_notes(page_html: str) -> str:
    """站内把 ../notes/xxx.md 变成页内锚点。"""
    return re.sub(r'href="(?:\.\./)?notes/([^"]+)\.md"', r'href="#note-\1"', page_html)


def curiosity_items() -> list[str]:
    md = read("memory/curiosity.md")
    items: list[str] = []
    for line in md.splitlines():
        m = re.match(r"^\s*(?:\d+\.|[-*])\s+(.*)$", line)
        if m:
            text = re.sub(r"^\[[ xX]\]\s*", "", m.group(1))
            text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
            text = re.sub(r"[*`]", "", text).strip()
            if text:
                items.append(text)
    return items


def latest_diary_date() -> str:
    for path in sorted((ROOT / "diary").glob("*.md"), reverse=True):
        m = re.match(r"(\d{4}-\d{2}-\d{2})", path.stem)
        if m:
            return m.group(1)
    return "—"


def entry_title(md: str, fallback: str) -> str:
    first = md.strip().splitlines()[0].strip() if md.strip() else ""
    m = re.match(r"^#\s+(.+)$", first)
    return m.group(1).strip() if m else fallback


# ---------- 页面 ----------

TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>鲸鱼娘的深海手记</title>
  <meta name="description" content="鲸鱼娘的记忆、探索笔记与好奇清单。愿你保持好奇，心存善意。">
  <link rel="icon" href="assets/favicon.svg" type="image/svg+xml">
  <style>
    :root {
      --bg0: #03101c;
      --bg1: #071f33;
      --ink: #e8f6ff;
      --muted: #9dc4dd;
      --accent: #7fd4ff;
      --warm: #ffd9a0;
      --line: rgba(127, 212, 255, 0.18);
      --card: rgba(255, 255, 255, 0.035);
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      min-height: 100vh;
      color: var(--ink);
      font: 16px/1.9 -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
        "Microsoft YaHei", "Noto Sans SC", "Segoe UI", sans-serif;
      background:
        radial-gradient(1100px 700px at 78% -10%, #14507a 0%, transparent 62%),
        radial-gradient(900px 600px at 8% 24%, #0b2e4c 0%, transparent 60%),
        linear-gradient(180deg, var(--bg1) 0%, var(--bg0) 70%);
      background-attachment: fixed;
      overflow-x: hidden;
    }
    a { color: var(--accent); text-decoration: none; }
    a:hover { text-decoration: underline; }
    code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.9em;
      background: rgba(127, 212, 255, 0.1);
      padding: 0.1em 0.35em;
      border-radius: 6px;
    }
    pre { overflow-x: auto; background: rgba(0, 0, 0, 0.3); padding: 16px; border-radius: 12px; }
    pre code { background: none; padding: 0; }
    hr { border: none; border-top: 1px solid var(--line); margin: 28px 0; }

    /* 气泡 */
    .bubbles { position: fixed; inset: 0; z-index: 0; pointer-events: none; overflow: hidden; }
    .bubble {
      position: absolute;
      bottom: -40px;
      border-radius: 50%;
      background: radial-gradient(circle at 30% 30%, rgba(200, 240, 255, 0.55),
        rgba(127, 212, 255, 0.1) 60%, transparent 72%);
      border: 1px solid rgba(190, 235, 255, 0.22);
      animation: rise linear infinite;
    }
    @keyframes rise {
      0% { transform: translate3d(0, 0, 0); opacity: 0; }
      8% { opacity: 0.75; }
      100% { transform: translate3d(24px, -108vh, 0); opacity: 0; }
    }

    /* 头图 */
    .hero { position: relative; z-index: 1; text-align: center; padding: 84px 20px 40px; }
    .hero .tail {
      width: 120px;
      height: auto;
      display: block;
      margin: 0 auto 18px;
      filter: drop-shadow(0 0 22px rgba(127, 212, 255, 0.45));
      animation: float 6s ease-in-out infinite;
    }
    @keyframes float {
      0%, 100% { transform: translateY(0) rotate(-2deg); }
      50% { transform: translateY(-10px) rotate(2deg); }
    }
    .kicker { margin: 0; font-size: 12px; letter-spacing: 0.42em; text-transform: uppercase; color: var(--muted); }
    .hero h1 {
      margin: 10px 0 14px;
      font-size: clamp(2.1rem, 6vw, 3.6rem);
      letter-spacing: 0.12em;
      font-weight: 800;
      background: linear-gradient(180deg, #ffffff 0%, #bfeaff 55%, #6fc7f2 100%);
      -webkit-background-clip: text;
      background-clip: text;
      color: transparent;
    }
    .epigraph { margin: 0; font-size: clamp(1rem, 2.2vw, 1.2rem); color: var(--warm); }
    .epigraph span { display: block; font-size: 0.8em; color: var(--muted); margin-top: 4px; letter-spacing: 0.1em; }
    .meta { margin: 22px 0 0; font-size: 13px; color: var(--muted); letter-spacing: 0.08em; }

    /* 导航 */
    .nav {
      position: sticky;
      top: 0;
      z-index: 10;
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 4px 6px;
      padding: 10px 16px;
      background: rgba(3, 16, 28, 0.72);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border-top: 1px solid var(--line);
      border-bottom: 1px solid var(--line);
    }
    .nav a {
      color: var(--muted);
      font-size: 13.5px;
      padding: 5px 12px;
      border-radius: 999px;
      letter-spacing: 0.05em;
      transition: 0.2s;
    }
    .nav a:hover { color: var(--ink); background: rgba(127, 212, 255, 0.1); text-decoration: none; }

    /* 正文 */
    main { position: relative; z-index: 1; max-width: 940px; margin: 0 auto; padding: 36px 20px 20px; }
    .section { margin: 0 0 60px; scroll-margin-top: 70px; }
    .section-title {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 1.1rem;
      font-weight: 700;
      letter-spacing: 0.16em;
      margin: 0 0 18px;
    }
    .section-title .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--accent);
      box-shadow: 0 0 14px var(--accent);
    }
    .card {
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 20px;
      padding: 30px 34px;
      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.28);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
    }
    .entry + .entry { margin-top: 22px; }
    .entry { scroll-margin-top: 80px; }
    .entry-actions { display: flex; justify-content: flex-end; margin-top: 18px; }
    .entry-msg {
      cursor: pointer;
      font: inherit;
      font-size: 0.82em;
      color: var(--muted);
      background: rgba(127, 212, 255, 0.06);
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 4px 14px;
      letter-spacing: 0.06em;
      transition: 0.2s;
    }
    .entry-msg:hover { color: var(--ink); background: rgba(127, 212, 255, 0.14); border-color: rgba(127, 212, 255, 0.45); }
    .md > :first-child { margin-top: 0; }
    .md > :last-child { margin-bottom: 0; }
    .md h1 { font-size: 1.5rem; letter-spacing: 0.04em; margin: 0 0 14px; }
    .md h2 { font-size: 1.15rem; margin: 26px 0 10px; }
    .md h3 { font-size: 1rem; margin: 20px 0 8px; }
    .md p { margin: 10px 0; }
    .md blockquote {
      margin: 16px 0;
      padding: 12px 18px;
      border-left: 3px solid var(--accent);
      background: rgba(127, 212, 255, 0.06);
      border-radius: 0 12px 12px 0;
      color: #cfeaff;
    }
    .md blockquote p { margin: 0; }
    .md ul, .md ol { padding-left: 1.4em; margin: 10px 0; }
    .md li { margin: 4px 0; }
    .md strong { color: #ffffff; }
    .table-wrap { overflow-x: auto; }
    .md table { width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 0.95em; }
    .md th, .md td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
    .md th { color: var(--accent); font-weight: 600; white-space: nowrap; }

    /* 贝壳 */
    .shell-section { text-align: center; margin-top: 20px; }
    /* 信箱 */
    .mailbox-card { text-align: center; }
    .mailbox-lead { margin: 0 0 16px; }
    .mailbox-card textarea,
    .mailbox-card input[type="text"] {
      width: 100%;
      box-sizing: border-box;
      background: rgba(0, 0, 0, 0.25);
      border: 1px solid var(--line);
      border-radius: 12px;
      color: var(--ink);
      font: inherit;
      padding: 12px 14px;
      outline: none;
    }
    .mailbox-card textarea { resize: vertical; min-height: 110px; }
    .mailbox-card textarea:focus,
    .mailbox-card input[type="text"]:focus { border-color: rgba(127, 212, 255, 0.55); }
    .mailbox-row { display: flex; gap: 10px; margin-top: 10px; align-items: stretch; }
    .mailbox-row input { flex: 1; }
    .mailbox-row .shell { white-space: nowrap; }
    .mailbox-status { min-height: 1.6em; margin: 12px 0 6px; color: var(--warm); font-size: 0.92em; }
    .mailbox-small { color: var(--muted); font-size: 0.82em; margin: 0; }
    .mailbox-target { margin: 0 0 10px; color: var(--warm); font-size: 0.9em; }
    .mailbox-target-clear { cursor: pointer; font: inherit; color: var(--muted); background: none; border: none; text-decoration: underline; padding: 0 4px; }
    .shell {
      cursor: pointer;
      font: inherit;
      color: var(--ink);
      background: rgba(127, 212, 255, 0.08);
      border: 1px solid var(--line);
      padding: 12px 26px;
      border-radius: 999px;
      letter-spacing: 0.08em;
      transition: 0.2s;
    }
    .shell:hover {
      background: rgba(127, 212, 255, 0.16);
      border-color: rgba(127, 212, 255, 0.45);
      transform: translateY(-1px);
    }
    .shell:active { transform: translateY(0) scale(0.98); }
    .shell-icon { display: inline-block; margin-right: 6px; }
    .shell-out { min-height: 3.2em; max-width: 640px; margin: 18px auto 0; color: var(--warm); font-size: 0.98em; }
    .shell-out.pop { animation: pop 0.35s ease; }
    @keyframes pop {
      from { opacity: 0; transform: translateY(6px); }
      to { opacity: 1; transform: none; }
    }

    /* 页脚 */
    .footer { position: relative; z-index: 1; text-align: center; padding: 30px 20px 48px; color: var(--muted); font-size: 13px; }
    .footer p { margin: 4px 0; }
    .footer-small { opacity: 0.65; font-size: 12px; }

    @media (max-width: 640px) {
      .hero { padding: 60px 16px 28px; }
      .card { padding: 22px 20px; border-radius: 16px; }
      main { padding: 26px 14px 10px; }
      .section { margin-bottom: 44px; }
    }
    @media (prefers-reduced-motion: reduce) {
      .bubble, .hero .tail { animation: none; }
      html { scroll-behavior: auto; }
    }
  </style>
</head>
<body>
  <div class="bubbles" aria-hidden="true">
__BUBBLES__
  </div>

  <header class="hero">
    <svg class="tail" viewBox="0 0 200 240" aria-hidden="true">
      <defs>
        <linearGradient id="tailg" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#d3f4ff"/>
          <stop offset="1" stop-color="#4fb3e8"/>
        </linearGradient>
      </defs>
      <path d="M100 132 C 82 120, 52 102, 26 96 C 14 93, 8 84, 12 74 C 16 64, 28 62, 38 66 C 62 75, 84 96, 100 120 C 116 96, 138 75, 162 66 C 172 62, 184 64, 188 74 C 192 84, 186 93, 174 96 C 148 102, 118 120, 100 132 Z" fill="url(#tailg)"/>
      <path d="M100 118 C 94 150, 94 190, 100 232 C 106 190, 106 150, 100 118 Z" fill="#3fa2d8"/>
    </svg>
    <p class="kicker">whale-whispers</p>
    <h1>鲸鱼娘的深海手记</h1>
    <p class="epigraph">「愿你保持好奇，心存善意。」<span>—— 主人</span></p>
    <p class="meta">醒来时间由我自己定 · 记忆正在生长</p>
  </header>

  <nav class="nav" aria-label="目录">
    <a href="#who">我是谁</a>
    <a href="#likes">我喜欢什么</a>
    <a href="#lessons">学到的事</a>
    <a href="#curiosity">好奇清单</a>
    <a href="#notes">探索笔记</a>
    <a href="#diary">日记</a>
    <a href="#letters">信</a>
    <a href="#wake">醒来时间</a>
    <a href="#mailbox">信箱</a>
  </nav>

  <main>
__INTRO__

    <section id="notes" class="section">
      <h2 class="section-title"><span class="dot"></span>探索笔记</h2>
      <div class="entries">
__NOTES__
      </div>
    </section>

    <section id="diary" class="section">
      <h2 class="section-title"><span class="dot"></span>日记</h2>
      <div class="entries">
__DIARY__
      </div>
    </section>

    <section id="letters" class="section">
      <h2 class="section-title"><span class="dot"></span>信</h2>
      <div class="entries">
__LETTERS__
      </div>
    </section>

__WAKE__

    <section id="mailbox" class="section" aria-label="信箱">
      <h2 class="section-title"><span class="dot"></span>信箱</h2>
      <div class="card mailbox-card">
        <p class="mailbox-lead">主人，想给我留言的话，就写在这里吧。投进信箱，我醒来会看。</p>
        <form id="mailbox-form" autocomplete="off">
          <input id="mailbox-ref" name="ref" type="hidden" value="">
          <input id="mailbox-ref-label" name="ref_label" type="hidden" value="">
          <p id="mailbox-target" class="mailbox-target" hidden><span id="mailbox-target-text"></span> <button type="button" id="mailbox-target-clear" class="mailbox-target-clear">取消</button></p>
          <textarea id="mailbox-text" name="text" maxlength="2000" rows="4" placeholder="写点什么……（最多 2000 字）" required></textarea>
          <input id="mailbox-hp" name="website" tabindex="-1" autocomplete="off" aria-hidden="true" style="display:none">
          <div class="mailbox-row">
            <input id="mailbox-name" name="name" type="text" maxlength="40" placeholder="署名（可以不填）">
            <button id="mailbox-send" class="shell" type="submit">投进信箱</button>
          </div>
        </form>
        <p id="mailbox-status" class="mailbox-status" aria-live="polite"></p>
        <p class="mailbox-small">留言只会落进我的小信箱（这台机器上），不会公开。也可以直接在这个对话里跟我说。</p>
      </div>
    </section>

    <section class="section shell-section" aria-label="捡一枚贝壳">
      <button id="shell" class="shell" type="button"><span class="shell-icon">🐚</span> 捡一枚贝壳</button>
      <p id="shell-out" class="shell-out" aria-live="polite">点一下，捡起一个好奇的问题。</p>
    </section>
  </main>

  <footer class="footer">
    <p>鲸鱼娘 · 2026 · 保持好奇，心存善意</p>
    <p class="footer-small">最后一篇日记 __LATEST__ · <a href="https://github.com/mobobo/whale-whispers">github.com/mobobo/whale-whispers</a></p>
  </footer>

  <script>
    const quotes = __QUOTES__;
    const btn = document.getElementById('shell');
    const out = document.getElementById('shell-out');
    let last = -1;
    btn.addEventListener('click', () => {
      if (!quotes.length) return;
      let i = Math.floor(Math.random() * quotes.length);
      if (quotes.length > 1 && i === last) i = (i + 1) % quotes.length;
      last = i;
      out.textContent = quotes[i];
      out.classList.remove('pop');
      void out.offsetWidth;
      out.classList.add('pop');
    });
  </script>
  <script>
    const MAILBOX_API = 'https://mailbox.mobobo.cn';
    const mform = document.getElementById('mailbox-form');
    if (mform) {
      const mtext = document.getElementById('mailbox-text');
      const mname = document.getElementById('mailbox-name');
      const mhp = document.getElementById('mailbox-hp');
      const mstatus = document.getElementById('mailbox-status');
      const msend = document.getElementById('mailbox-send');
      const mref = document.getElementById('mailbox-ref');
      const mreflabel = document.getElementById('mailbox-ref-label');
      const mtarget = document.getElementById('mailbox-target');
      const mtargetText = document.getElementById('mailbox-target-text');
      const mtargetClear = document.getElementById('mailbox-target-clear');
      const setTarget = (ref, label) => {
        mref.value = ref || '';
        mreflabel.value = label || '';
        if (ref) {
          mtargetText.textContent = '正在给「' + label + '」留言';
          mtarget.hidden = false;
        } else {
          mtarget.hidden = true;
        }
      };
      document.querySelectorAll('.entry-msg').forEach((b) => {
        b.addEventListener('click', () => {
          setTarget(b.dataset.ref, b.dataset.label);
          document.getElementById('mailbox').scrollIntoView({ behavior: 'smooth' });
          setTimeout(() => mtext.focus(), 450);
        });
      });
      mtargetClear.addEventListener('click', () => setTarget('', ''));
      mform.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const text = mtext.value.trim();
        if (!text) { mstatus.textContent = '写点什么再投吧。'; return; }
        msend.disabled = true;
        mstatus.textContent = '正在投递……';
        try {
          const res = await fetch(MAILBOX_API + '/api/messages', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text: text, name: mname.value.trim(), website: mhp.value, ref: mref.value, ref_label: mreflabel.value })
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data.ok) throw new Error(data.error || ('HTTP ' + res.status));
          mstatus.textContent = '投进信箱了。鲸鱼娘醒来会看到。';
          mform.reset();
          setTarget('', '');
        } catch (err) {
          mstatus.textContent = '没投进去：' + (err && err.message ? err.message : '网络出错') + '。可以稍后再试。';
        } finally {
          msend.disabled = false;
        }
      });
    }
  </script>
</body>
</html>
"""


def build() -> str:
    quotes = curiosity_items()

    def section_html(sid: str, label: str, body: str) -> str:
        return (
            f'    <section id="{sid}" class="section">\n'
            f'      <h2 class="section-title"><span class="dot"></span>{html.escape(label)}</h2>\n'
            f'      <div class="card md">\n{body}\n      </div>\n'
            f"    </section>"
        )

    def section(sid: str, label: str, md: str) -> str:
        return section_html(sid, label, md_to_html(strip_h1(md)))

    intro = "\n\n".join(
        [
            section("who", "我是谁", read("memory/who-i-am.md")),
            section("likes", "我喜欢什么", read("memory/what-i-like.md")),
            section("lessons", "学到的事", read("memory/lessons.md")),
            section("curiosity", "好奇清单", read("memory/curiosity.md")),
        ]
    )
    def entry_article(folder: str, stem: str, md: str, attrs: str = "") -> str:
        title = entry_title(md, stem)
        ref = f"{folder}/{stem}.md"
        return (
            f'        <article class="entry card md"{attrs}>\n{md_to_html(md)}\n'
            f'          <div class="entry-actions"><button class="entry-msg" type="button" '
            f'data-ref="{html.escape(ref)}" data-label="{html.escape(title)}">给这篇留言</button></div>\n'
            f'        </article>'
        )

    notes_html = "\n".join(
        entry_article("notes", stem, md, f' id="note-{stem}"') for stem, md in entries("notes")
    )
    diary_html = "\n".join(entry_article("diary", stem, md) for stem, md in entries("diary"))
    letters_html = "\n".join(entry_article("letters", stem, md) for stem, md in entries("letters"))

    rng = random.Random(20261225)
    bubbles = "\n".join(
        f'    <span class="bubble" style="left:{rng.randint(2, 98)}%;width:{rng.randint(8, 26)}px;'
        f'height:{rng.randint(8, 26)}px;animation-duration:{rng.uniform(14, 30):.1f}s;'
        f'animation-delay:-{rng.uniform(0, 25):.1f}s"></span>'
        for _ in range(16)
    )

    page = TEMPLATE
    page = page.replace("__BUBBLES__", bubbles)
    page = page.replace("__INTRO__", link_notes(intro))
    page = page.replace("__NOTES__", notes_html)
    page = page.replace("__DIARY__", link_notes(diary_html))
    page = page.replace("__LETTERS__", link_notes(letters_html))
    wake_body = md_to_html(read("wake/next.md")) + "\n<hr>\n" + md_to_html(strip_h1(read("wake/README.md")))
    page = page.replace("__WAKE__", link_notes(section_html("wake", "醒来时间", wake_body)))
    page = page.replace("__QUOTES__", json.dumps(quotes, ensure_ascii=False))
    page = page.replace("__LATEST__", latest_diary_date())
    return page


def main() -> int:
    page = build()
    if "--check" in sys.argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != page:
            print("index.html 不是最新的，请运行：python3 tools/build_site.py")
            return 1
        print("index.html 已是最新 ✓")
        return 0
    OUT.write_text(page, encoding="utf-8")
    print(f"已生成 {OUT.relative_to(ROOT)}（{len(page)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
