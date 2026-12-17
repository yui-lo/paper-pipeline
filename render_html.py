#!/usr/bin/env python3
"""Self-contained static HTML dashboard renderer for paper-pipeline (stdlib only).

Features:
- KaTeX math rendering ($...$ and $$...$$) with offline Unicode fallback
- Recently Read strip + per-paper personal "Mastered / Read" tracker (localStorage)
- Interactive zoomable/pannable SVG Mindmap with 3 switchable lenses (Topic / Feedback Loop / Verdict)
- Split reader, full comparison matrix, and HF/arXiv inbox queue
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path
from typing import Any, Dict, List


def strip_frontmatter(md_text: str) -> str:
    lines = md_text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return "\n".join(lines[i + 1 :]).lstrip()
    return md_text


def render_inline_md(text: str) -> str:
    # 1. Protect math spans ($...$ and $$...$$) BEFORE markdown/HTML transformations
    math_tokens: List[str] = []

    def stash_math(m: re.Match[str]) -> str:
        raw = m.group(0)
        idx = len(math_tokens)
        is_block = raw.startswith("$$") and raw.endswith("$$") and len(raw) > 4
        if is_block:
            inner = html.escape(raw[2:-2].strip())
            math_tokens.append(f'<span class="math-block" data-tex="{inner}">$${inner}$$</span>')
        else:
            inner = html.escape(raw[1:-1].strip())
            math_tokens.append(f'<span class="math-inline" data-tex="{inner}">\\({inner}\\)</span>')
        return f"@@MATH_{idx}@@"

    # Match $$...$$ first, then single $...$ (avoiding currency like $9K or $0.17 followed by space)
    protected = re.sub(
        r"\$\$(.+?)\$\$|\$(?!\s)(?!\d+(?:\.\d+)?[KkMmBb]?\b)(.+?)(?<!\s)\$",
        stash_math,
        text,
    )

    # 2. Escape HTML for non-math text
    s = html.escape(protected)

    # 3. Highlight [论文未披露] badge
    s = s.replace("`[论文未披露]`", '<span class="badge badge-warn">论文未披露</span>')
    s = s.replace("[论文未披露]", '<span class="badge badge-warn">论文未披露</span>')

    # 4. Inline code
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)

    # 5. Links [label](url)
    s = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" target="_blank" rel="noopener">\1</a>',
        s,
    )
    # Auto-link bare https:// URLs
    s = re.sub(
        r'(?<!["\'>=])(https?://[^\s<)]+)',
        r'<a href="\1" target="_blank" rel="noopener">\1</a>',
        s,
    )

    # 6. Bold + Italic
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)

    # 7. Restore protected math spans
    for idx, tok in enumerate(math_tokens):
        s = s.replace(f"@@MATH_{idx}@@", tok)

    return s


def md_to_html(md_text: str) -> str:
    """Clean, dependency-free Markdown to HTML converter tailored for audit cards."""
    body = strip_frontmatter(md_text)
    lines = body.splitlines()
    out: List[str] = []
    in_ul = False
    in_ol = False
    in_quote = False
    in_code = False

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def close_quote() -> None:
        nonlocal in_quote
        if in_quote:
            out.append("</blockquote>")
            in_quote = False

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            close_lists()
            close_quote()
            if not in_code:
                out.append("<pre><code>")
                in_code = True
            else:
                out.append("</code></pre>")
                in_code = False
            continue

        if in_code:
            out.append(html.escape(line))
            continue

        if not stripped:
            close_lists()
            close_quote()
            continue

        if stripped in {"---", "***", "___"}:
            close_lists()
            close_quote()
            out.append("<hr/>")
            continue

        m_h = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m_h:
            close_lists()
            close_quote()
            level = len(m_h.group(1))
            title_txt = m_h.group(2).strip()
            if level == 1:
                continue
            out.append(f"<h{level}>{render_inline_md(title_txt)}</h{level}>")
            continue

        if stripped.startswith(">"):
            close_lists()
            if not in_quote:
                out.append("<blockquote>")
                in_quote = True
            qtext = stripped.lstrip(">").strip()
            if qtext:
                out.append(f"<p>{render_inline_md(qtext)}</p>")
            continue
        else:
            close_quote()

        m_ul = re.match(r"^(\s*)[-*]\s+(.*)$", raw)
        if m_ul:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            indent = len(m_ul.group(1))
            content = m_ul.group(2).strip()
            cls = ' class="sub-item"' if indent >= 2 else ""
            if content.startswith("[x] ") or content.startswith("[X] "):
                out.append(f'<li{cls}><span class="chk chk-on">✓</span> {render_inline_md(content[4:])}</li>')
            elif content.startswith("[ ] "):
                out.append(f'<li{cls}><span class="chk chk-off">✗</span> {render_inline_md(content[4:])}</li>')
            else:
                out.append(f"<li{cls}>{render_inline_md(content)}</li>")
            continue

        m_ol = re.match(r"^(\s*)\d+\.\s+(.*)$", raw)
        if m_ol:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            indent = len(m_ol.group(1))
            content = m_ol.group(2).strip()
            cls = ' class="sub-item"' if indent >= 2 else ""
            out.append(f"<li{cls}>{render_inline_md(content)}</li>")
            continue

        close_lists()
        out.append(f"<p>{render_inline_md(stripped)}</p>")

    close_lists()
    close_quote()
    if in_code:
        out.append("</code></pre>")
    return "\n".join(out)


def build_html_dashboard(root: Path, records: List[Dict[str, Any]]) -> Path:
    enriched: List[Dict[str, Any]] = []
    for r in records:
        item = dict(r)
        note_rel = r.get("note_path", "")
        rendered_html = ""
        if note_rel:
            note_file = root / note_rel
            if note_file.exists():
                rendered_html = md_to_html(note_file.read_text(encoding="utf-8"))
        item["body_html"] = rendered_html
        enriched.append(item)

    payload = {
        "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "papers": enriched,
    }
    json_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html_doc = HTML_TEMPLATE.replace("__DATA_JSON__", json_str)
    out_path = root / "index.html"
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Paper Pipeline — Research Taste & Critical Reading</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" crossorigin="anonymous" />
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js" crossorigin="anonymous"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js" crossorigin="anonymous"></script>
<style>
  :root {
    --bg: #f7f8fa;
    --surface: #ffffff;
    --surface-2: #f1f3f7;
    --border: #e3e6ee;
    --text: #181c25;
    --muted: #646e82;
    --accent: #2563eb;
    --accent-soft: #eff4ff;
    --green: #0f766e;
    --green-bg: #e6f7f5;
    --amber: #b45309;
    --amber-bg: #fef3c7;
    --red: #b91c1c;
    --red-bg: #fee2e2;
    --purple: #6d28d9;
    --purple-bg: #f3e8ff;
    --shadow: 0 2px 10px rgba(16, 24, 40, 0.05);
  }
  [data-theme="dark"] {
    --bg: #0e1117;
    --surface: #161b22;
    --surface-2: #1f2630;
    --border: #2a3241;
    --text: #e6edf3;
    --muted: #8b949e;
    --accent: #60a5fa;
    --accent-soft: #17253d;
    --green: #34d399;
    --green-bg: #0c2d25;
    --amber: #fbbf24;
    --amber-bg: #31230a;
    --red: #f87171;
    --red-bg: #361518;
    --purple: #c084fc;
    --purple-bg: #29183e;
    --shadow: 0 2px 14px rgba(0, 0, 0, 0.35);
  }
  * { box-sizing: border-box; }
  html, body { min-height: 100vh; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    line-height: 1.65;
    display: flex;
    flex-direction: column;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }

  .topbar {
    position: sticky; top: 0; z-index: 20;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    padding: 13px 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
  .brand { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
  .brand h1 { margin: 0; font-size: 18px; font-weight: 700; letter-spacing: -0.01em; }
  .brand .sub { font-size: 12px; color: var(--muted); }
  .top-actions { display: flex; align-items: center; gap: 10px; }
  .btn {
    border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
    padding: 6px 12px; border-radius: 8px; font-size: 12px; cursor: pointer; font-weight: 500;
    transition: all 0.15s;
  }
  .btn:hover { border-color: var(--accent); }
  .btn-mastered {
    background: var(--green-bg); color: var(--green); border-color: var(--green);
  }
  .btn-primary {
    background: var(--accent); color: #fff; border-color: var(--accent);
  }

  .container {
    width: 100%; max-width: none; margin: 0; padding: 14px 20px 18px;
    flex: 1; display: flex; flex-direction: column;
  }

  .stats-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 10px; margin-bottom: 14px;
  }
  .stat-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 11px 14px; box-shadow: var(--shadow);
  }
  .stat-label { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .stat-val { font-size: 21px; font-weight: 700; margin-top: 2px; }

  /* Recently Read Strip */
  .recent-strip {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 10px 14px; margin-bottom: 16px; box-shadow: var(--shadow);
  }
  .recent-header {
    display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px;
  }
  .recent-title { font-size: 12px; font-weight: 700; color: var(--muted); letter-spacing: 0.02em; }
  .recent-pills {
    display: flex; gap: 8px; overflow-x: auto; padding-bottom: 2px;
  }
  .recent-pill {
    flex: 0 0 auto; max-width: 300px;
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px;
    padding: 7px 11px; cursor: pointer; transition: border-color 0.15s;
  }
  .recent-pill:hover { border-color: var(--accent); }
  .recent-pill-top {
    display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--muted); margin-bottom: 2px;
  }
  .recent-pill-name {
    font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }

  .tabs {
    display: flex; gap: 8px; margin-bottom: 14px; border-bottom: 1px solid var(--border);
    padding-bottom: 10px; align-items: center; justify-content: space-between; flex-wrap: wrap;
  }
  .tab-group { display: flex; gap: 8px; flex-wrap: wrap; }
  .tab {
    padding: 7px 14px; border-radius: 8px; border: 1px solid transparent;
    background: transparent; color: var(--muted); cursor: pointer; font-size: 13px; font-weight: 600;
  }
  .tab.active {
    background: var(--accent-soft); color: var(--accent); border-color: var(--accent);
  }

  .filters {
    display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; align-items: center;
  }
  .input, .select {
    background: var(--surface); border: 1px solid var(--border); color: var(--text);
    padding: 8px 12px; border-radius: 8px; font-size: 13px;
  }
  .input { min-width: 220px; flex: 1; max-width: 380px; }

  .workspace {
    flex: 1;
    display: grid;
    grid-template-columns: minmax(340px, 420px) 1fr;
    gap: 16px;
    align-items: stretch;
  }
  @media (max-width: 1024px) {
    .workspace { grid-template-columns: 1fr; }
  }

  .paper-list {
    display: flex; flex-direction: column; gap: 10px;
    position: sticky; top: 64px; align-self: start;
    max-height: calc(100vh - 80px); overflow-y: auto; padding-right: 4px;
  }
  .paper-item {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 13px 15px; cursor: pointer; transition: border-color 0.15s;
    box-shadow: var(--shadow);
  }
  .paper-item:hover { border-color: var(--accent); }
  .paper-item.selected {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .paper-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
  .paper-title { font-weight: 700; font-size: 14px; line-height: 1.4; margin: 0; }
  .score-pill {
    flex-shrink: 0; font-size: 12.5px; font-weight: 800; padding: 3px 9px;
    border-radius: 999px; background: var(--accent-soft); color: var(--accent);
  }
  .paper-meta {
    display: flex; flex-wrap: wrap; gap: 6px; margin-top: 7px; align-items: center;
    font-size: 11px; color: var(--muted);
  }
  .paper-one-liner {
    margin: 8px 0 0; font-size: 12.5px; color: var(--text); opacity: 0.9; line-height: 1.5;
  }

  .badge {
    display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px;
    font-size: 11px; font-weight: 600; line-height: 1.4;
  }
  .badge-click { cursor: pointer; transition: filter 0.12s, transform 0.1s; }
  .badge-click:hover { filter: brightness(0.92); transform: translateY(-1px); }
  .badge-active { outline: 2px solid var(--accent); outline-offset: 1px; }
  .inbox-bar {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    margin-bottom: 12px; flex-wrap: wrap;
  }
  .pill-btn {
    padding: 5px 11px; border-radius: 999px; border: 1px solid var(--border);
    background: var(--surface); color: var(--muted); font-size: 12px; font-weight: 600; cursor: pointer;
  }
  .pill-btn.active { background: var(--accent-soft); color: var(--accent); border-color: var(--accent); }
  .row-actions { display: flex; gap: 5px; flex-wrap: wrap; }
  .mini-btn {
    padding: 3px 8px; border-radius: 6px; border: 1px solid var(--border);
    background: var(--surface-2); color: var(--text); font-size: 11px; cursor: pointer; font-weight: 600;
  }
  .mini-btn:hover { border-color: var(--accent); }
  .mini-btn.ok { background: var(--green-bg); color: var(--green); border-color: var(--green); }
  .mini-btn.skip { background: var(--red-bg); color: var(--red); border-color: var(--red); }
  .badge-steal { background: var(--green-bg); color: var(--green); }
  .badge-track { background: var(--accent-soft); color: var(--accent); }
  .badge-probe { background: var(--purple-bg); color: var(--purple); }
  .badge-pass { background: var(--surface-2); color: var(--muted); }
  .badge-oracle { background: var(--green-bg); color: var(--green); }
  .badge-judge { background: var(--amber-bg); color: var(--amber); }
  .badge-warn { background: var(--red-bg); color: var(--red); margin: 0 2px; }
  .badge-topic { background: var(--surface-2); color: var(--text); }
  .badge-read { background: var(--green-bg); color: var(--green); border: 1px solid var(--green); }
  .badge-recent { background: var(--accent-soft); color: var(--accent); }
  .badge-new { background: var(--red-bg); color: var(--red); font-weight: 800; }

  .reader {
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 24px 32px; box-shadow: var(--shadow);
    min-height: calc(100vh - 280px);
  }
  .reader-empty { color: var(--muted); text-align: center; padding: 60px 20px; }
  .reader-header {
    border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 18px;
  }
  .reader-title-row {
    display: flex; justify-content: space-between; align-items: flex-start; gap: 12px;
  }
  .reader-header h2 { margin: 0 0 8px; font-size: 20px; line-height: 1.35; }
  .reader-actions { display: flex; gap: 8px; flex-shrink: 0; }
  .reader-scores {
    display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; align-items: center;
  }
  .metric-chip {
    background: var(--surface-2); border: 1px solid var(--border);
    border-radius: 8px; padding: 4px 10px; font-size: 12px;
  }
  .metric-chip b { color: var(--accent); }
  .tldr-box {
    margin-top: 12px; padding: 13px 16px; border-left: 4px solid var(--accent);
    background: var(--accent-soft); border-radius: 0 10px 10px 0; font-size: 14px; line-height: 1.7;
  }
  .tldr-label {
    font-size: 11.5px; font-weight: 800; color: var(--accent); letter-spacing: 0.03em;
    margin-bottom: 4px; display: block;
  }
  .one-liner-box {
    margin-top: 10px; padding: 8px 12px; border: 1px solid var(--border);
    background: var(--surface-2); border-radius: 8px; font-size: 12.5px; color: var(--muted);
  }

  .reader-body h2 {
    font-size: 16px; margin: 22px 0 10px; padding-bottom: 5px;
    border-bottom: 1px solid var(--border); color: var(--text);
  }
  .reader-body h3 { font-size: 14.5px; margin: 16px 0 6px; }
  .reader-body p { margin: 8px 0; font-size: 14px; }
  .reader-body ul, .reader-body ol { margin: 6px 0 12px; padding-left: 22px; font-size: 14px; }
  .reader-body li { margin: 5px 0; }
  .reader-body li.sub-item { margin-left: 18px; list-style-type: circle; font-size: 13.5px; }
  .reader-body blockquote {
    margin: 10px 0; padding: 8px 14px; border-left: 3px solid var(--border);
    background: var(--surface-2); border-radius: 0 8px 8px 0; color: var(--muted);
  }
  .reader-body blockquote p { margin: 4px 0; font-size: 13.5px; }
  .reader-body code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 12.5px; background: var(--surface-2); padding: 1px 5px; border-radius: 5px;
  }
  .reader-body hr { border: 0; border-top: 1px solid var(--border); margin: 18px 0; }
  .math-inline { font-family: "Times New Roman", Georgia, serif; padding: 0 2px; }
  .math-block { display: block; text-align: center; margin: 12px 0; overflow-x: auto; }
  .chk {
    display: inline-flex; width: 17px; height: 17px; align-items: center; justify-content: center;
    border-radius: 4px; font-size: 11px; font-weight: 800; margin-right: 4px;
  }
  .chk-on { background: var(--green-bg); color: var(--green); }
  .chk-off { background: var(--red-bg); color: var(--red); }

  /* Mindmap View */
  .mindmap-shell {
    flex: 1;
    display: grid; grid-template-columns: 1fr 380px; gap: 16px; align-items: stretch;
  }
  @media (max-width: 1100px) {
    .mindmap-shell { grid-template-columns: 1fr; }
  }
  .mindmap-stage {
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    box-shadow: var(--shadow); overflow: hidden; position: relative;
    display: flex; flex-direction: column; min-height: calc(100vh - 260px);
  }
  .mindmap-toolbar {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding: 10px 14px; border-bottom: 1px solid var(--border); background: var(--surface-2);
    flex-wrap: wrap;
  }
  .lens-group { display: flex; gap: 6px; flex-wrap: wrap; }
  .lens-btn {
    padding: 5px 11px; border-radius: 7px; border: 1px solid var(--border);
    background: var(--surface); color: var(--muted); font-size: 12px; font-weight: 600; cursor: pointer;
  }
  .lens-btn.active { background: var(--accent-soft); color: var(--accent); border-color: var(--accent); }
  .mindmap-svg-wrap {
    flex: 1; width: 100%; min-height: calc(100vh - 310px); cursor: grab; user-select: none; overflow: hidden;
    background-image: radial-gradient(var(--border) 1px, transparent 1px);
    background-size: 22px 22px;
  }
  .mindmap-svg-wrap:active { cursor: grabbing; }
  .mindmap-side {
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 18px 20px; box-shadow: var(--shadow); min-height: calc(100vh - 260px); overflow-y: auto;
  }

  .table-wrap {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    overflow-x: auto; box-shadow: var(--shadow); min-height: calc(100vh - 310px);
  }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { padding: 11px 14px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
  th { background: var(--surface-2); font-size: 12px; color: var(--muted); font-weight: 600; }
  tr:last-child td { border-bottom: none; }
  .hidden { display: none !important; }
</style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <h1>Paper Pipeline</h1>
      <span class="sub">Research Taste &amp; Critical Reading · 更新于 <span id="updatedAt"></span></span>
    </div>
    <div class="top-actions">
      <button class="btn" id="themeToggle">切换深/浅色</button>
    </div>
  </header>

  <main class="container">
    <section class="stats-grid" id="statsGrid"></section>

    <!-- Recently Read / Memory Refresh Strip -->
    <section class="recent-strip" id="recentStrip">
      <div class="recent-header">
        <span class="recent-title">🕒 近期阅读过（确保这些核心判断我都记在脑子里）</span>
        <span class="sub" id="masteredSummary" style="font-size:12px;color:var(--muted)"></span>
      </div>
      <div class="recent-pills" id="recentPills"></div>
    </section>

    <div class="tabs">
      <div class="tab-group">
        <button class="tab active" data-tab="audited">深度裁决库 (<span id="cntAudited">0</span>)</button>
        <button class="tab" data-tab="mindmap">🧠 知识脑图 (Mindmap)</button>
        <button class="tab" data-tab="matrix">纯对比矩阵表</button>
      </div>
    </div>

    <div class="filters" id="filterBar">
      <input class="input" id="searchInput" placeholder="搜索标题、ID、一句话锐评、正文关键词..." />
      <select class="select" id="topicFilter"><option value="">全部专题 (Topic)</option></select>
      <select class="select" id="verdictFilter">
        <option value="">全部裁决 (Verdict)</option>
        <option value="STEAL_IDEA">STEAL_IDEA</option>
        <option value="TRACK">TRACK</option>
        <option value="CODE_PROBE">CODE_PROBE</option>
        <option value="PASS">PASS</option>
      </select>
      <select class="select" id="readStateFilter">
        <option value="">全部阅读状态</option>
        <option value="mastered">✓ 已读</option>
        <option value="unread">未读</option>
      </select>
      <select class="select" id="sortSelect">
        <option value="latest_added">按最新收录排序（默认）</option>
        <option value="overall_score">按综合评分排序</option>
        <option value="potential">按长期潜力排序</option>
        <option value="evidence_rigor">按结果严谨度排序</option>
      </select>
    </div>

    <!-- Tab 1: Split Reader -->
    <section id="tab-audited" class="workspace">
      <div class="paper-list" id="paperList"></div>
      <article class="reader" id="readerPanel">
        <div class="reader-empty">点击左侧任意论文，即可直接在此阅读完整的 6 维批判裁决卡。</div>
      </article>
    </section>

    <!-- Tab 2: Interactive Knowledge Mindmap -->
    <section id="tab-mindmap" class="hidden">
      <div class="mindmap-shell">
        <div class="mindmap-stage">
          <div class="mindmap-toolbar">
            <div class="lens-group">
              <button class="lens-btn active" data-lens="topic">按研究专题 (Topic)</button>
              <button class="lens-btn" data-lens="feedback_loop">按验证闭环 (Oracle vs Judge)</button>
              <button class="lens-btn" data-lens="verdict">按裁决行动 (Taste)</button>
            </div>
            <div style="display:flex;gap:6px;align-items:center">
              <button class="btn" id="mmZoomIn">+</button>
              <button class="btn" id="mmZoomOut">−</button>
              <button class="btn" id="mmReset">重置视图</button>
            </div>
          </div>
          <div class="mindmap-svg-wrap" id="mmWrap">
            <svg id="mmSvg" width="100%" height="100%"></svg>
          </div>
        </div>
        <aside class="mindmap-side" id="mmSide">
          <div class="reader-empty" style="padding:36px 12px">点击脑图中的任意论文节点，在此快速回顾核心结论，或一键跳转完整 6 维精读。</div>
        </aside>
      </div>
    </section>

    <!-- Tab 3: Full Comparison Matrix Table -->
    <section id="tab-matrix" class="hidden">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>状态</th><th>ID</th><th>论文标题</th><th>专题</th><th>贡献层级</th>
              <th>反馈闭环</th><th>严谨</th><th>潜力</th><th>总分</th><th>裁决</th><th>一句话锐评</th>
            </tr>
          </thead>
          <tbody id="matrixBody"></tbody>
        </table>
      </div>
    </section>
  </main>

<script>
const DATA = __DATA_JSON__;
const papers = DATA.papers || [];
let selectedId = null;
let currentLens = "topic";
let inboxStageFilter = "ACTIVE";
let loopFilter = "";
let mmState = { x: 0, y: 0, scale: 1, dragging: false, sx: 0, sy: 0 };
const IS_LIVE_SERVER = window.location.protocol.startsWith("http");

// Personal state stored in localStorage (and synced to disk automatically under `./paper serve`):
// { [paperId]: { mastered: bool, lastOpened: "YYYY-MM-DD HH:MM", stageOverride?: "RAW"|"TRIAGED"|"SKIP" } }
const TRACK_KEY = "paper_pipeline_read_tracker_v1";
function loadTracker() {
  try { return JSON.parse(localStorage.getItem(TRACK_KEY) || "{}"); } catch { return {}; }
}
function saveTracker(obj) {
  try { localStorage.setItem(TRACK_KEY, JSON.stringify(obj)); } catch {}
}
let tracker = loadTracker();

function effectiveStage(paper) {
  if (paper.stage === "AUDITED" || paper.stage === "PROBED") return paper.stage;
  return tracker[paper.id]?.stageOverride || paper.stage || "RAW";
}
function syncToServer(payload) {
  if (!IS_LIVE_SERVER) return;
  fetch("/api/update", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  }).catch(() => {});
}
function setInboxStage(id, newStage) {
  tracker[id] = { ...(tracker[id] || {}), stageOverride: newStage, lastOpened: nowStamp() };
  saveTracker(tracker);
  const p = papers.find(x => x.id === id);
  if (p) p.stage = newStage;
  syncToServer({ id, stage: newStage });
  renderStats();
  renderAll();
}

function nowStamp() {
  const d = new Date();
  const pad = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function isMastered(id) {
  const p = papers.find(x => x.id === id);
  if (tracker[id] && typeof tracker[id].mastered === "boolean") return tracker[id].mastered;
  return Boolean(p?.read_done);
}
function lastOpened(id) { return tracker[id]?.lastOpened || ""; }
function markOpened(id) {
  if (!id) return;
  tracker[id] = { ...(tracker[id] || {}), lastOpened: nowStamp() };
  saveTracker(tracker);
}
function toggleMastered(id) {
  const cur = isMastered(id);
  tracker[id] = { ...(tracker[id] || {}), mastered: !cur, lastOpened: nowStamp() };
  saveTracker(tracker);
  syncToServer({ id, read_done: !cur });
  renderRecentStrip();
  renderStats();
  renderAll();
  renderMindmap();
}

function applyBadgeFilter(kind, value) {
  if (kind === "topic") {
    const el = document.getElementById("topicFilter");
    el.value = el.value === value ? "" : value;
  } else if (kind === "verdict") {
    const el = document.getElementById("verdictFilter");
    el.value = el.value === value ? "" : value;
  } else if (kind === "loop") {
    loopFilter = loopFilter === value ? "" : value;
  }
  switchTab("audited");
  renderAll();
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

function verdictBadge(v) {
  const map = { STEAL_IDEA: "badge-steal", TRACK: "badge-track", CODE_PROBE: "badge-probe", PASS: "badge-pass" };
  const active = document.getElementById("verdictFilter")?.value === v ? " badge-active" : "";
  return `<span class="badge badge-click ${map[v] || "badge-pass"}${active}" data-fkind="verdict" data-fval="${esc(v || "")}" title="点击按此裁决筛选">${esc(v || "UNDECIDED")}</span>`;
}

function loopBadge(l) {
  const cls = l === "hard_oracle" ? "badge-oracle" : (l === "llm_judge" ? "badge-judge" : "badge-topic");
  const active = loopFilter === l ? " badge-active" : "";
  return `<span class="badge badge-click ${cls}${active}" data-fkind="loop" data-fval="${esc(l || "")}" title="点击按此验证闭环筛选">${esc(l || "-")}</span>`;
}

function topicBadge(t) {
  const active = document.getElementById("topicFilter")?.value === t ? " badge-active" : "";
  return `<span class="badge badge-click badge-topic${active}" data-fkind="topic" data-fval="${esc(t || "")}" title="点击按此专题筛选">${esc(t || "-")}</span>`;
}

// Offline graceful math fallback if KaTeX CDN is unavailable
function unicodeFallbackMath(tex) {
  const rep = [
    [/\\mathcal\{([A-Za-z])\}/g, "$1"],
    [/\\mathrm\{([^}]+)\}/g, "$1"],
    [/\\text\{([^}]+)\}/g, "$1"],
    [/\\frac\{([^}]+)\}\{([^}]+)\}/g, "($1)/($2)"],
    [/\\epsilon/g, "ε"], [/\\rho/g, "ρ"], [/\\sigma/g, "σ"], [/\\alpha/g, "α"],
    [/\\beta/g, "β"], [/\\theta/g, "θ"], [/\\psi/g, "ψ"], [/\\lambda/g, "λ"],
    [/\\Delta/g, "Δ"], [/\\le/g, "≤"], [/\\leq/g, "≤"], [/\\ge/g, "≥"], [/\\geq/g, "≥"],
    [/\\lesssim/g, "≲"], [/\\gg/g, "≫"], [/\\times/g, "×"], [/\\pm/g, "±"],
    [/\\to/g, "→"], [/\\rightarrow/g, "→"], [/\\approx/g, "≈"], [/\\neq/g, "≠"],
    [/\\_\{([^}]+)\}/g, "_$1"], [/\{([^}]+)\}/g, "$1"]
  ];
  let out = tex;
  for (const [pat, val] of rep) out = out.replace(pat, val);
  return out;
}

function typesetMath(el) {
  if (!el) return;
  if (typeof window.renderMathInElement === "function") {
    try {
      window.renderMathInElement(el, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "\\(", right: "\\)", display: false },
          { left: "$", right: "$", display: false }
        ],
        throwOnError: false
      });
      return;
    } catch (e) {}
  }
  // Fallback when offline or before KaTeX finishes loading
  el.querySelectorAll(".math-inline, .math-block").forEach(node => {
    const tex = node.getAttribute("data-tex");
    if (tex) node.textContent = unicodeFallbackMath(tex);
  });
}

function initTheme() {
  const saved = localStorage.getItem("paper_pipeline_theme");
  if (saved) document.documentElement.setAttribute("data-theme", saved);
  document.getElementById("themeToggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("paper_pipeline_theme", next);
    renderMindmap();
  });
}

function renderStats() {
  document.getElementById("updatedAt").textContent = DATA.updated_at || "";
  const audited = papers.filter(p => p.stage === "AUDITED" || p.stage === "PROBED");
  document.getElementById("cntAudited").textContent = audited.length;

  const masteredCnt = audited.filter(p => isMastered(p.id)).length;
  const steal = audited.filter(p => p.verdict === "STEAL_IDEA").length;
  const track = audited.filter(p => p.verdict === "TRACK").length;
  const hardOracle = audited.filter(p => p.feedback_loop === "hard_oracle").length;
  const avgScore = audited.length
    ? (audited.reduce((a, b) => a + Number(b.overall_score || 0), 0) / audited.length).toFixed(2)
    : "-";

  document.getElementById("masteredSummary").textContent =
    `已读 ${masteredCnt} / ${audited.length} 篇`;

  const cards = [
    ["已深度解剖", audited.length],
    ["已读进度", `${masteredCnt} / ${audited.length}`],
    ["STEAL / TRACK", `${steal} / ${track}`],
    ["硬核 Oracle", audited.length ? `${hardOracle}/${audited.length}` : "-"],
    ["平均品味分", avgScore]
  ];
  document.getElementById("statsGrid").innerHTML = cards.map(([k, v]) => `
    <div class="stat-card">
      <div class="stat-label">${k}</div>
      <div class="stat-val">${v}</div>
    </div>
  `).join("");

  const sel = document.getElementById("topicFilter");
  if (sel.options.length <= 1) {
    const topics = [...new Set(audited.map(p => p.topic).filter(Boolean))].sort();
    topics.forEach(t => {
      const opt = document.createElement("option");
      opt.value = t; opt.textContent = t;
      sel.appendChild(opt);
    });
  }
}

function renderRecentStrip() {
  const audited = papers.filter(p => p.stage === "AUDITED" || p.stage === "PROBED");
  const sorted = [...audited].sort((a, b) => {
    const la = lastOpened(a.id) || (a.date_read || "");
    const lb = lastOpened(b.id) || (b.date_read || "");
    return lb.localeCompare(la);
  });
  const el = document.getElementById("recentPills");
  if (!sorted.length) {
    el.innerHTML = `<span style="font-size:12px;color:var(--muted)">暂无已读论文</span>`;
    return;
  }
  el.innerHTML = sorted.slice(0, 8).map(p => {
    const opened = lastOpened(p.id);
    const stamp = opened ? `刚看过 ${opened.slice(5)}` : `解剖于 ${p.date_read || "-"}`;
    const mTag = isMastered(p.id)
      ? `<span class="badge badge-read">✓ 已读</span>`
      : `<span class="badge badge-recent">近期看过</span>`;
    return `
      <div class="recent-pill" data-jump="${esc(p.id)}" title="${esc(p.one_liner || p.title)}">
        <div class="recent-pill-top">
          ${mTag}
          <span>${esc(p.id)}</span>
          <span>· ${esc(stamp)}</span>
        </div>
        <div class="recent-pill-name">${esc(p.title)}</div>
      </div>
    `;
  }).join("");

  el.querySelectorAll("[data-jump]").forEach(node => {
    node.addEventListener("click", () => {
      selectedId = node.getAttribute("data-jump");
      markOpened(selectedId);
      switchTab("audited");
      renderRecentStrip();
      renderAll();
    });
  });
}

function getFilteredAudited() {
  const q = document.getElementById("searchInput").value.trim().toLowerCase();
  const topic = document.getElementById("topicFilter").value;
  const verdict = document.getElementById("verdictFilter").value;
  const readState = document.getElementById("readStateFilter").value;
  const sortKey = document.getElementById("sortSelect").value;

  const indexed = papers.map((p, idx) => ({ ...p, _idx: idx }));
  return indexed
    .filter(p => p.stage === "AUDITED" || p.stage === "PROBED")
    .filter(p => !topic || p.topic === topic)
    .filter(p => !verdict || p.verdict === verdict)
    .filter(p => !loopFilter || p.feedback_loop === loopFilter)
    .filter(p => !readState || (readState === "mastered" ? isMastered(p.id) : !isMastered(p.id)))
    .filter(p => {
      if (!q) return true;
      const hay = `${p.id} ${p.title} ${p.one_liner} ${p.authors} ${p.body_html}`.toLowerCase();
      return hay.includes(q);
    })
    .sort((a, b) => {
      if (sortKey === "latest_added") {
        const dA = String(a.date_read || a.added_at || "");
        const dB = String(b.date_read || b.added_at || "");
        if (dB !== dA) return dB.localeCompare(dA);
        return b._idx - a._idx;
      }
      return Number(b[sortKey] || 0) - Number(a[sortKey] || 0);
    });
}

function renderReader(paper) {
  const panel = document.getElementById("readerPanel");
  if (!paper) {
    panel.innerHTML = `<div class="reader-empty">暂无匹配的深度裁决卡。</div>`;
    return;
  }
  const linkHtml = paper.url
    ? `<a href="${esc(paper.url)}" target="_blank" rel="noopener">打开原文 ↗</a>`
    : "";
  const mastered = isMastered(paper.id);
  const opened = lastOpened(paper.id);

  const tldrText = paper.tldr || paper.one_liner || "";

  panel.innerHTML = `
    <div class="reader-header">
      <div class="reader-title-row">
        <h2>${esc(paper.title)}</h2>
        <div class="reader-actions">
          <button class="btn ${mastered ? "btn-mastered" : ""}" id="btnToggleMastered">
            ${mastered ? "✓ 已读" : "○ 标记已读"}
          </button>
        </div>
      </div>
      <div class="paper-meta">
        <code>${esc(paper.id)}</code>
        <span>·</span>
        <span>${esc(paper.authors || "Unknown authors")}</span>
        <span>·</span>
        <span>发表 ${esc(paper.published || "-")}</span>
        <span>·</span>
        <span>解剖 ${esc(paper.date_read || "-")}</span>
        ${opened ? `<span>· 最近打开 ${esc(opened)}</span>` : ""}
        ${linkHtml ? `<span>·</span>${linkHtml}` : ""}
      </div>
      <div class="reader-scores">
        ${verdictBadge(paper.verdict)}
        ${loopBadge(paper.feedback_loop)}
        ${topicBadge(paper.topic)}
        <span class="badge badge-topic">层级: ${esc(paper.contribution_tier || "-")}</span>
        <span class="metric-chip">总分 <b>${esc(paper.overall_score || 0)}/5</b></span>
        <span class="metric-chip">结果严谨 <b>${esc(paper.evidence_rigor || 0)}/5</b></span>
        <span class="metric-chip">潜力 <b>${esc(paper.potential || 0)}/5</b></span>
      </div>
      ${tldrText ? `<div class="tldr-box"><span class="tldr-label">⚡ 30秒一段话总结（没时间看完就看这段）</span>${esc(tldrText)}</div>` : ""}
      ${paper.tldr && paper.one_liner ? `<div class="one-liner-box"><b>一句话锐评：</b>${esc(paper.one_liner)}</div>` : ""}
    </div>
    <div class="reader-body">
      ${paper.body_html || "<p>尚未生成正文内容。</p>"}
    </div>
  `;
  document.getElementById("btnToggleMastered").addEventListener("click", () => toggleMastered(paper.id));
  typesetMath(panel);
}

function renderAll() {
  const list = getFilteredAudited();
  if (!list.find(p => p.id === selectedId)) {
    selectedId = list.length ? list[0].id : null;
  }

  const latestDate = list.reduce((mx, p) => {
    const d = String(p.date_read || p.added_at || "");
    return d > mx ? d : mx;
  }, "");

  const listEl = document.getElementById("paperList");
  if (!list.length) {
    listEl.innerHTML = `<div class="reader-empty">当前筛选条件下没有论文。</div>`;
  } else {
    listEl.innerHTML = list.map(p => {
      const isNew = latestDate && String(p.date_read || p.added_at || "") === latestDate;
      const newBadge = isNew ? `<span class="badge badge-new">NEW</span>` : "";
      const mBadge = isMastered(p.id)
        ? `<span class="badge badge-read">✓ 已读</span>`
        : (lastOpened(p.id) ? `<span class="badge badge-recent">近期看过</span>` : "");
      return `
        <div class="paper-item ${p.id === selectedId ? "selected" : ""}" data-id="${esc(p.id)}">
          <div class="paper-head">
            <h3 class="paper-title">${esc(p.title)}</h3>
            <span class="score-pill">${esc(p.overall_score || 0)}/5</span>
          </div>
          <div class="paper-meta">
            ${newBadge}
            <code>${esc(p.id)}</code>
            <span>${esc(p.date_read || p.added_at || "")}</span>
            ${mBadge}
            ${verdictBadge(p.verdict)}
            ${loopBadge(p.feedback_loop)}
            ${topicBadge(p.topic)}
            <span>严谨 ${esc(p.evidence_rigor || 0)} · 潜力 ${esc(p.potential || 0)}</span>
          </div>
          ${p.one_liner ? `<p class="paper-one-liner">${esc(p.one_liner)}</p>` : ""}
        </div>
      `;
    }).join("");

    listEl.querySelectorAll(".paper-item").forEach(el => {
      el.addEventListener("click", () => {
        selectedId = el.getAttribute("data-id");
        markOpened(selectedId);
        renderRecentStrip();
        renderAll();
      });
    });
  }

  renderReader(list.find(p => p.id === selectedId));

  // Matrix table
  document.getElementById("matrixBody").innerHTML = list.map(p => `
    <tr style="cursor:pointer" data-open="${esc(p.id)}">
      <td>${isMastered(p.id) ? '<span class="badge badge-read">✓ 已读</span>' : '<span class="badge badge-pass">未读</span>'}</td>
      <td><code>${esc(p.id)}</code></td>
      <td><strong>${esc(p.title)}</strong></td>
      <td><span class="badge badge-topic">${esc(p.topic || "-")}</span></td>
      <td>${esc(p.contribution_tier || "-")}</td>
      <td>${loopBadge(p.feedback_loop)}</td>
      <td>${esc(p.evidence_rigor || 0)}</td>
      <td>${esc(p.potential || 0)}</td>
      <td><strong>${esc(p.overall_score || 0)}</strong></td>
      <td>${verdictBadge(p.verdict)}</td>
      <td>${esc(p.one_liner || "")}</td>
    </tr>
  `).join("") || `<tr><td colspan="11" style="text-align:center;color:var(--muted)">暂无数据</td></tr>`;

  document.querySelectorAll("[data-open]").forEach(tr => {
    tr.addEventListener("click", () => {
      selectedId = tr.getAttribute("data-open");
      markOpened(selectedId);
      switchTab("audited");
      renderRecentStrip();
      renderAll();
    });
  });

  // Wire all clickable filter badges across list / reader / matrix
  document.querySelectorAll("[data-fkind]").forEach(el => {
    el.addEventListener("click", e => {
      e.stopPropagation();
      const k = el.getAttribute("data-fkind");
      const v = el.getAttribute("data-fval");
      if (k && v) applyBadgeFilter(k, v);
    });
  });
}

// === Interactive SVG Mindmap ===
const LENS_META = {
  topic: {
    root: "研究知识版图 (Topics)",
    label: v => ({ autoresearch: "Autoresearch", ai4s: "AI4Science", rsi: "RSI 自进化", "long-horizon": "长程任务 (Long-Horizon)", benchmark: "评测基准 (Benchmark)", llm: "LLM", agent: "Agent" }[v] || v || "未分类"),
    color: v => ({ autoresearch: "#2563eb", ai4s: "#0f766e", rsi: "#7c3aed", "long-horizon": "#e11d48", benchmark: "#0284c7", llm: "#d97706", agent: "#db2777" }[v] || "#475569")
  },
  feedback_loop: {
    root: "验证闭环图谱 (Oracle)",
    label: v => ({ hard_oracle: "硬核物理/执行 Oracle", surrogate: "代理模型 Surrogate", llm_judge: "纸面 LLM-as-a-Judge", static_bench: "静态 Benchmark", none: "无闭环" }[v] || v || "未标"),
    color: v => ({ hard_oracle: "#0f766e", surrogate: "#2563eb", llm_judge: "#d97706", static_bench: "#64748b" }[v] || "#475569")
  },
  verdict: {
    root: "Research Taste 裁决图",
    label: v => ({ STEAL_IDEA: "STEAL_IDEA (偷核心思想)", TRACK: "TRACK (重点追踪)", CODE_PROBE: "CODE_PROBE (代码实证)", PASS: "PASS (归档)" }[v] || v || "未裁决"),
    color: v => ({ STEAL_IDEA: "#0f766e", TRACK: "#2563eb", CODE_PROBE: "#7c3aed", PASS: "#64748b" }[v] || "#475569")
  }
};

function shortLabel(str, maxLen) {
  return str.length > maxLen ? str.slice(0, maxLen - 1) + "…" : str;
}

function renderMindmapSide(paper) {
  const side = document.getElementById("mmSide");
  if (!paper) {
    side.innerHTML = `<div class="reader-empty" style="padding:36px 12px">点击左侧脑图中的任意论文节点，在此快速回顾核心结论与裁决。</div>`;
    return;
  }
  const mastered = isMastered(paper.id);
  const tldrText = paper.tldr || paper.one_liner || "";
  side.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px">
      <code>${esc(paper.id)}</code>
      <button class="btn ${mastered ? "btn-mastered" : ""}" id="mmToggleMastered">
        ${mastered ? "✓ 已读" : "○ 标记已读"}
      </button>
    </div>
    <h3 style="margin:0 0 8px;font-size:15.5px;line-height:1.4">${esc(paper.title)}</h3>
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px">
      ${verdictBadge(paper.verdict)}
      ${loopBadge(paper.feedback_loop)}
      <span class="badge badge-topic">${esc(paper.topic)}</span>
      <span class="metric-chip">总分 <b>${esc(paper.overall_score)}/5</b></span>
    </div>
    <div class="tldr-box" style="margin-bottom:12px"><span class="tldr-label">⚡ 30秒一段话总结</span>${esc(tldrText)}</div>
    <div style="font-size:12.5px;color:var(--muted);margin-bottom:14px">
      严谨度 <b>${esc(paper.evidence_rigor)}/5</b> · 长期潜力 <b>${esc(paper.potential)}/5</b> · 贡献层级 <b>${esc(paper.contribution_tier || "-")}</b>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn btn-primary" id="mmOpenFull">进入完整 6 维精读 →</button>
      ${paper.url ? `<a class="btn" href="${esc(paper.url)}" target="_blank" rel="noopener">原文 ↗</a>` : ""}
    </div>
  `;
  document.getElementById("mmToggleMastered").addEventListener("click", () => toggleMastered(paper.id));
  document.getElementById("mmOpenFull").addEventListener("click", () => {
    selectedId = paper.id;
    markOpened(paper.id);
    switchTab("audited");
    renderRecentStrip();
    renderAll();
  });
}

function renderMindmap() {
  const svg = document.getElementById("mmSvg");
  const audited = papers.filter(p => p.stage === "AUDITED" || p.stage === "PROBED");
  const meta = LENS_META[currentLens] || LENS_META.topic;
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const textCol = dark ? "#e6edf3" : "#181c25";
  const subCol = dark ? "#8b949e" : "#646e82";
  const cardBg = dark ? "#161b22" : "#ffffff";
  const cardBorder = dark ? "#2a3241" : "#d8dee9";

  // Group audited papers by lens key
  const groupsMap = new Map();
  audited.forEach(p => {
    const k = String(p[currentLens] || "other");
    if (!groupsMap.has(k)) groupsMap.set(k, []);
    groupsMap.get(k).push(p);
  });
  const groups = [...groupsMap.entries()].sort((a, b) => b[1].length - a[1].length);

  // Horizontal tree layout: Root (left) -> Branch groups (mid) -> Paper leaves (right)
  const leafGap = 76;
  const groupPad = 36;
  let totalH = 0;
  const layout = groups.map(([key, items]) => {
    items.sort((a, b) => Number(b.overall_score || 0) - Number(a.overall_score || 0));
    const h = Math.max(1, items.length) * leafGap;
    const g = { key, items, yStart: totalH, h, cy: totalH + h / 2 };
    totalH += h + groupPad;
    return g;
  });
  totalH = Math.max(totalH - groupPad, 240);

  const rootX = 110, rootY = totalH / 2 + 40;
  const midX = 360;
  const leafX = 630;
  const offsetY = 40;

  let edges = "";
  let nodes = "";

  // Root node
  nodes += `
    <g>
      <rect x="${rootX - 95}" y="${rootY - 26}" width="190" height="52" rx="14"
            fill="${dark ? "#17253d" : "#eff4ff"}" stroke="#2563eb" stroke-width="2" />
      <text x="${rootX}" y="${rootY - 3}" text-anchor="middle" fill="${textCol}" font-size="13" font-weight="700">${esc(meta.root)}</text>
      <text x="${rootX}" y="${rootY + 15}" text-anchor="middle" fill="${subCol}" font-size="11">${audited.length} 篇已解剖论文</text>
    </g>
  `;

  layout.forEach(g => {
    const col = meta.color(g.key);
    const gy = g.cy + offsetY;
    // Cubic bezier root -> group
    const c1x = (rootX + 95 + midX - 95) / 2;
    edges += `<path d="M ${rootX + 95} ${rootY} C ${c1x} ${rootY}, ${c1x} ${gy}, ${midX - 95} ${gy}" fill="none" stroke="${col}" stroke-width="2.2" stroke-opacity="0.65"/>`;

    nodes += `
      <g>
        <rect x="${midX - 95}" y="${gy - 21}" width="190" height="42" rx="11"
              fill="${cardBg}" stroke="${col}" stroke-width="2" />
        <text x="${midX}" y="${gy - 2}" text-anchor="middle" fill="${textCol}" font-size="12.5" font-weight="700">${esc(shortLabel(meta.label(g.key), 22))}</text>
        <text x="${midX}" y="${gy + 13}" text-anchor="middle" fill="${subCol}" font-size="10.5">${g.items.length} 篇</text>
      </g>
    `;

    g.items.forEach((p, idx) => {
      const py = g.yStart + idx * leafGap + leafGap / 2 + offsetY;
      const c2x = (midX + 95 + leafX) / 2;
      const isSel = p.id === selectedId;
      const mastered = isMastered(p.id);
      edges += `<path d="M ${midX + 95} ${gy} C ${c2x} ${gy}, ${c2x} ${py}, ${leafX} ${py}" fill="none" stroke="${col}" stroke-width="${isSel ? 2.5 : 1.5}" stroke-opacity="${isSel ? 0.95 : 0.45}"/>`;

      const titleShort = shortLabel(p.title, 40);
      const oneShort = shortLabel(p.one_liner || "", 44);
      const stroke = isSel ? "#2563eb" : (mastered ? "#0f766e" : cardBorder);
      const sw = isSel ? 2.4 : (mastered ? 1.8 : 1.2);
      const statusTxt = mastered ? "✓ 已读 · " : "";

      nodes += `
        <g class="mm-leaf" data-mm-id="${esc(p.id)}" style="cursor:pointer">
          <rect x="${leafX}" y="${py - 28}" width="340" height="56" rx="10"
                fill="${cardBg}" stroke="${stroke}" stroke-width="${sw}" />
          <circle cx="${leafX + 18}" cy="${py}" r="11" fill="${col}" fill-opacity="0.16" stroke="${col}" stroke-width="1.5"/>
          <text x="${leafX + 18}" y="${py + 4}" text-anchor="middle" fill="${col}" font-size="10" font-weight="800">${esc(p.overall_score || 0)}</text>
          <text x="${leafX + 38}" y="${py - 8}" fill="${textCol}" font-size="12" font-weight="700">${esc(titleShort)}</text>
          <text x="${leafX + 38}" y="${py + 8}" fill="${subCol}" font-size="10.5">${esc(statusTxt + p.id + " · " + (p.verdict || "-") + " · " + (p.feedback_loop || "-"))}</text>
          <text x="${leafX + 38}" y="${py + 21}" fill="${subCol}" font-size="10">${esc(oneShort)}</text>
        </g>
      `;
    });
  });

  svg.innerHTML = `<g id="mmViewport" transform="translate(${mmState.x},${mmState.y}) scale(${mmState.scale})">${edges}${nodes}</g>`;

  svg.querySelectorAll(".mm-leaf").forEach(g => {
    g.addEventListener("click", e => {
      e.stopPropagation();
      selectedId = g.getAttribute("data-mm-id");
      markOpened(selectedId);
      renderRecentStrip();
      renderMindmap();
      renderMindmapSide(papers.find(p => p.id === selectedId));
    });
  });

  renderMindmapSide(papers.find(p => p.id === selectedId) || audited[0]);
}

function initMindmapControls() {
  const wrap = document.getElementById("mmWrap");
  const applyTransform = () => {
    const vp = document.getElementById("mmViewport");
    if (vp) vp.setAttribute("transform", `translate(${mmState.x},${mmState.y}) scale(${mmState.scale})`);
  };
  wrap.addEventListener("mousedown", e => {
    if (e.target.closest(".mm-leaf")) return;
    mmState.dragging = true; mmState.sx = e.clientX - mmState.x; mmState.sy = e.clientY - mmState.y;
  });
  window.addEventListener("mousemove", e => {
    if (!mmState.dragging) return;
    mmState.x = e.clientX - mmState.sx; mmState.y = e.clientY - mmState.sy;
    applyTransform();
  });
  window.addEventListener("mouseup", () => { mmState.dragging = false; });
  wrap.addEventListener("wheel", e => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 0.9;
    mmState.scale = Math.min(2.2, Math.max(0.45, mmState.scale * factor));
    applyTransform();
  }, { passive: false });

  document.getElementById("mmZoomIn").addEventListener("click", () => {
    mmState.scale = Math.min(2.2, mmState.scale * 1.15); applyTransform();
  });
  document.getElementById("mmZoomOut").addEventListener("click", () => {
    mmState.scale = Math.max(0.45, mmState.scale / 1.15); applyTransform();
  });
  document.getElementById("mmReset").addEventListener("click", () => {
    mmState = { ...mmState, x: 0, y: 0, scale: 1 }; applyTransform();
  });
  document.querySelectorAll(".lens-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      currentLens = btn.getAttribute("data-lens");
      document.querySelectorAll(".lens-btn").forEach(b => b.classList.toggle("active", b === btn));
      mmState = { ...mmState, x: 0, y: 0, scale: 1 };
      renderMindmap();
    });
  });
}

function switchTab(name) {
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  ["audited", "mindmap", "matrix"].forEach(t => {
    document.getElementById("tab-" + t).classList.toggle("hidden", t !== name);
  });
  document.getElementById("filterBar").classList.toggle("hidden", name === "mindmap");
  if (name === "mindmap") renderMindmap();
}

document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});
["searchInput", "topicFilter", "verdictFilter", "readStateFilter", "sortSelect"].forEach(id => {
  document.getElementById(id).addEventListener("input", renderAll);
  document.getElementById(id).addEventListener("change", renderAll);
});

initTheme();
initMindmapControls();
renderStats();
renderRecentStrip();
renderAll();

// Re-typeset math once deferred KaTeX finishes loading
window.addEventListener("load", () => {
  typesetMath(document.getElementById("readerPanel"));
});
</script>
</body>
</html>
"""
