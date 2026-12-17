#!/usr/bin/env python3
"""Unified Paper Data & Critical Reading Pipeline (Karpathy-inspired, stdlib only).

Stages:
  RAW -> TRIAGED (or SKIP) -> AUDITED -> PROBED (optional)
"""
from __future__ import annotations

import argparse
import datetime as dt
import html as html_lib
import http.server
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from render_html import build_html_dashboard

ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "registry.jsonl"
SOURCES_PATH = ROOT / "sources.json"
PAPERS_DIR = ROOT / "papers"
MATRICES_DIR = ROOT / "matrices"
TEMPLATE_PATH = ROOT / "templates" / "audit_card.md"
PROMPT_PATH = ROOT / "templates" / "adversarial_reader.md"

ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org/works"
OPENALEX_ARXIV_SOURCE_ID = "S4306400194"
HF_DAILY_API = "https://huggingface.co/api/daily_papers"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def today_str() -> str:
    return dt.date.today().isoformat()


def safe_filename(paper_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", paper_id).strip("_")


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def canonical_arxiv_id(raw_id: str) -> str:
    # Accept full URL (/abs/, /pdf/, /html/) or bare ID like 2408.06292v2 -> 2408.06292
    s = raw_id.strip()
    for marker in ("/abs/", "/pdf/", "/html/"):
        if marker in s:
            s = s.split(marker, 1)[1]
            break
    s = s.removesuffix(".pdf").split("?")[0].split("#")[0].strip("/")
    return re.sub(r"v\d+$", "", s)


def load_registry() -> List[Dict[str, Any]]:
    if not REGISTRY_PATH.exists():
        return []
    records: List[Dict[str, Any]] = []
    with REGISTRY_PATH.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"[warn] skip malformed line {lineno} in {REGISTRY_PATH}: {e}", file=sys.stderr)
    return records


def save_registry(records: List[Dict[str, Any]], refresh_html: bool = True) -> None:
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REGISTRY_PATH.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if refresh_html:
        build_html_dashboard(ROOT, records)


def index_by_id(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {str(r["id"]): r for r in records}


def fetch_arxiv_entries(params: Dict[str, Any], timeout: int = 12) -> List[Dict[str, Any]]:
    url = f"{ARXIV_API}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "paper-pipeline/1.0 (personal-research-cli)"})
    last_err: Optional[Exception] = None
    xml_bytes = b""
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                xml_bytes = resp.read()
            break
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 503) and attempt == 0:
                time.sleep(3)
                continue
            raise
        except Exception as e:
            last_err = e
            raise
    if not xml_bytes and last_err:
        raise last_err

    root = ET.fromstring(xml_bytes)
    results: List[Dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        id_el = entry.find("atom:id", ATOM_NS)
        title_el = entry.find("atom:title", ATOM_NS)
        summary_el = entry.find("atom:summary", ATOM_NS)
        pub_el = entry.find("atom:published", ATOM_NS)
        if id_el is None or title_el is None:
            continue
        raw_url = clean_text(id_el.text or "")
        pid = canonical_arxiv_id(raw_url)
        authors = [
            clean_text(a.text or "")
            for a in entry.findall("atom:author/atom:name", ATOM_NS)
            if a.text
        ]
        results.append(
            {
                "id": pid,
                "title": clean_text(title_el.text or ""),
                "authors": ", ".join(authors[:5]) + (" et al." if len(authors) > 5 else ""),
                "published": clean_text(pub_el.text or "")[:10] if pub_el is not None else "",
                "url": f"https://arxiv.org/abs/{pid}",
                "abstract": clean_text(summary_el.text or "") if summary_el is not None else "",
            }
        )
    return results


def fetch_arxiv_abs_meta(pid: str, timeout: int = 12) -> Optional[Dict[str, Any]]:
    """Fast HTML meta fallback when export.arxiv.org returns 429 or times out."""
    url = f"https://arxiv.org/abs/{pid}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (paper-pipeline/1.0)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        page = resp.read().decode("utf-8", errors="ignore")

    def meta_all(name: str) -> List[str]:
        pat = rf'<meta\s+(?:name|property)="{re.escape(name)}"\s+content="([^"]*)"'
        return [clean_text(html_lib.unescape(m)) for m in re.findall(pat, page)]

    titles = meta_all("citation_title") or meta_all("og:title")
    if not titles:
        return None
    title = re.sub(r"^\[[^\]]+\]\s*", "", titles[0])
    authors = meta_all("citation_author")
    dates = meta_all("citation_date")
    pub = dates[0].replace("/", "-")[:10] if dates else ""
    descs = meta_all("og:description")
    return {
        "id": pid,
        "title": title,
        "authors": ", ".join(authors[:5]) + (" et al." if len(authors) > 5 else ""),
        "published": pub,
        "url": url,
        "abstract": descs[0] if descs else "",
    }


def reconstruct_openalex_abstract(inv: Optional[Dict[str, List[int]]]) -> str:
    if not inv:
        return ""
    pos_map: Dict[int, str] = {}
    for word, positions in inv.items():
        for p in positions:
            pos_map[p] = word
    return clean_text(" ".join(pos_map[i] for i in sorted(pos_map)))


def fetch_openalex_entries(
    query: str,
    limit: int = 8,
    sort: str = "date",
    title_only: bool = False,
    arxiv_only: bool = True,
    months: int = 0,
    timeout: int = 12,
) -> List[Dict[str, Any]]:
    filters: List[str] = []
    if arxiv_only:
        filters.append(f"locations.source.id:{OPENALEX_ARXIV_SOURCE_ID}")
    if title_only:
        filters.append(f"title.search:{query}")
    if months and months > 0:
        today = dt.date.today()
        start_d = (today - dt.timedelta(days=months * 30)).isoformat()
        filters.append(f"from_publication_date:{start_d}")
        filters.append(f"to_publication_date:{today.isoformat()}")
    params: Dict[str, Any] = {
        "per-page": limit,
        "select": "id,title,publication_date,cited_by_count,authorships,primary_location,locations,abstract_inverted_index",
    }
    if not title_only:
        params["search"] = query
    if filters:
        params["filter"] = ",".join(filters)
    if sort == "citations":
        params["sort"] = "cited_by_count:desc"
    elif sort == "relevance":
        params["sort"] = "relevance_score:desc"
    else:
        params["sort"] = "publication_date:desc"
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key

    url = f"{OPENALEX_API}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "paper-pipeline/1.0 (personal-research-cli)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    results: List[Dict[str, Any]] = []
    for w in payload.get("results", []):
        title = clean_text(w.get("title") or "")
        if not title:
            continue
        arxiv_url = ""
        fallback_url = ""
        for loc in w.get("locations") or []:
            lp = (loc or {}).get("landing_page_url") or ""
            if "arxiv.org/" in lp:
                arxiv_url = lp
                break
            if lp and not fallback_url:
                fallback_url = lp
        if arxiv_url:
            pid = canonical_arxiv_id(arxiv_url)
            final_url = f"https://arxiv.org/abs/{pid}"
        else:
            oa_id = str(w.get("id") or "").rstrip("/").split("/")[-1]
            pid = safe_filename(oa_id or title[:32])
            final_url = fallback_url or str(w.get("id") or "")

        auths = [
            clean_text(((a or {}).get("author") or {}).get("display_name") or "")
            for a in (w.get("authorships") or [])
        ]
        auths = [a for a in auths if a]
        results.append(
            {
                "id": pid,
                "title": title,
                "authors": ", ".join(auths[:5]) + (" et al." if len(auths) > 5 else ""),
                "published": str(w.get("publication_date") or "")[:10],
                "url": final_url,
                "abstract": reconstruct_openalex_abstract(w.get("abstract_inverted_index")),
                "cited_by_count": int(w.get("cited_by_count") or 0),
            }
        )
    return results


def parse_scalar(val: str) -> Any:
    s = val.strip()
    if not s:
        return ""
    if s[0] in {'"', "'"}:
        quote = s[0]
        m = re.match(rf"{quote}((?:\\.|[^{quote}])*){quote}(?:\s+#.*)?$", s)
        if m:
            return m.group(1).replace(f"\\{quote}", quote)
    # Strip trailing inline comments for unquoted scalars
    if " #" in s:
        s = s.split(" #", 1)[0].strip()
    if s.lower() in {"true", "false"}:
        return s.lower() == "true"
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def parse_frontmatter(md_text: str) -> Dict[str, Any]:
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}
    data: Dict[str, Any] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, raw_val = stripped.split(":", 1)
        data[key.strip()] = parse_scalar(raw_val)
    return data


def make_record(
    paper_id: str,
    title: str,
    topic: str,
    url: str = "",
    authors: str = "",
    published: str = "",
    source: str = "manual",
    abstract: str = "",
) -> Dict[str, Any]:
    return {
        "id": paper_id,
        "title": title,
        "authors": authors,
        "published": published,
        "url": url,
        "topic": topic,
        "source": source,
        "added_at": today_str(),
        "stage": "RAW",
        "triage_note": "",
        "note_path": "",
        "date_read": "",
        "contribution_tier": "",
        "feedback_loop": "",
        "evidence_rigor": 0,
        "potential": 0,
        "overall_score": 0,
        "verdict": "",
        "one_liner": "",
        "tldr": "",
        "abstract": abstract,
    }


def fetch_hf_daily_papers(days: int = 1, trending: bool = True, timeout: int = 15) -> List[Dict[str, Any]]:
    """Fetch HuggingFace Trending + Daily Papers (deduplicated by arXiv ID, preserving trending rank)."""
    seen: Dict[str, Dict[str, Any]] = {}
    queries: List[Tuple[str, Dict[str, Any]]] = []
    if trending:
        queries.append(("trending", {"sort": "trending", "limit": 100}))
    if days >= 1:
        queries.append(("latest", {"limit": 100}))
    if days > 1:
        # Use UTC yesterday backwards to avoid 400 Bad Request on future UTC dates
        utc_today = dt.datetime.utcnow().date()
        for offset in range(1, days):
            d_str = (utc_today - dt.timedelta(days=offset)).isoformat()
            queries.append((d_str, {"date": d_str, "limit": 100}))

    for label, params in queries:
        url = f"{HF_DAILY_API}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": "paper-pipeline/1.0 (personal-research-cli)"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                items = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"[warn] HF fetch failed for {label}: {e}", file=sys.stderr)
            continue

        for rank, entry in enumerate(items, start=1):
            p = entry.get("paper") or {}
            raw_id = str(p.get("id") or "").strip()
            if not raw_id:
                continue
            pid = canonical_arxiv_id(raw_id)
            upvotes = int(p.get("upvotes") or entry.get("upvotes") or 0)
            is_tr = label == "trending"
            if pid in seen:
                seen[pid]["upvotes"] = max(seen[pid]["upvotes"], upvotes)
                if is_tr:
                    seen[pid]["is_trending"] = True
                    seen[pid]["trending_rank"] = min(seen[pid].get("trending_rank", 9999), rank)
                continue
            auths = [
                clean_text((a or {}).get("name") or "")
                for a in (p.get("authors") or [])
                if (a or {}).get("name")
            ]
            seen[pid] = {
                "id": pid,
                "title": clean_text(p.get("title") or entry.get("title") or ""),
                "authors": ", ".join(auths[:5]) + (" et al." if len(auths) > 5 else ""),
                "published": str(p.get("publishedAt") or entry.get("publishedAt") or "")[:10],
                "url": f"https://arxiv.org/abs/{pid}",
                "hf_url": f"https://huggingface.co/papers/{pid}",
                "abstract": clean_text(p.get("summary") or entry.get("summary") or ""),
                "upvotes": upvotes,
                "is_trending": is_tr,
                "trending_rank": rank if is_tr else 9999,
                "ai_keywords": [str(k) for k in (p.get("ai_keywords") or [])],
            }
    return list(seen.values())


def cmd_ingest_hf(args: argparse.Namespace) -> None:
    cfg = json.loads(SOURCES_PATH.read_text(encoding="utf-8")) if SOURCES_PATH.exists() else {}
    hf_cfg = cfg.get("hf_daily", {})
    topic_keywords: Dict[str, List[str]] = hf_cfg.get("topic_keywords", {})
    min_upvotes = args.min_upvotes if args.min_upvotes is not None else int(hf_cfg.get("min_upvotes", 5))
    top_k = args.top if args.top is not None else int(hf_cfg.get("top_k", 15))
    min_rel = int(hf_cfg.get("min_relevance_score", 1))
    auto_pass_up = int(hf_cfg.get("trending_auto_pass_upvotes", 25))
    use_trending = not args.no_trending
    cutoff_date = (dt.date.today() - dt.timedelta(days=args.max_months * 30)).isoformat() if args.max_months > 0 else ""

    print(f"[ingest-hf] fetching HuggingFace {'Trending + ' if use_trending else ''}Daily Papers (days={args.days}, max_months={args.max_months}, min_upvotes={min_upvotes})...")
    items = fetch_hf_daily_papers(days=args.days, trending=use_trending)
    if not items:
        print("No papers returned from HuggingFace Papers.")
        return

    matched_list: List[Tuple[int, int, int, int, str, List[str], Dict[str, Any]]] = []
    for item in items:
        if item["upvotes"] < min_upvotes:
            continue
        if cutoff_date and item.get("published") and item["published"] < cutoff_date:
            continue
        title_l = item["title"].lower()
        body_l = " ".join([item["abstract"], " ".join(item["ai_keywords"])]).lower()
        hits_by_topic: Dict[str, int] = {}
        matched_kws: List[str] = []
        for topic, kws in topic_keywords.items():
            for kw in kws:
                kl = kw.lower()
                pts = 0
                if kl in title_l:
                    pts += 3
                if kl in body_l:
                    pts += 1
                if pts > 0:
                    hits_by_topic[topic] = hits_by_topic.get(topic, 0) + pts
                    if kw not in matched_kws:
                        matched_kws.append(kw)
        topic_score = sum(hits_by_topic.values())
        auto_pass = bool(item.get("is_trending")) and item["upvotes"] >= auto_pass_up
        if not args.all_topics and topic_keywords and topic_score < min_rel and not auto_pass:
            continue
        if hits_by_topic:
            primary_topic = sorted(hits_by_topic.items(), key=lambda kv: kv[1], reverse=True)[0][0]
        else:
            primary_topic = "llm"
        tr_flag = 1 if item.get("is_trending") else 0
        tr_rank = int(item.get("trending_rank", 9999))
        matched_list.append((tr_flag, -tr_rank, item["upvotes"], topic_score, primary_topic, matched_kws[:5], item))

    # Prioritize HF Trending rank (#1, #2, #3...) first, then upvotes, then topic relevance
    matched_list.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    selected = matched_list[:top_k]

    records = load_registry()
    existing = index_by_id(records)
    added = 0
    skipped = 0

    print(f"\n=== HuggingFace Trending/Daily Matched ({len(selected)} / {len(matched_list)} matched / {len(items)} fetched) ===")
    for tr_flag, _neg_rank, upvotes, _score, topic, kws, item in selected:
        pid = item["id"]
        kw_str = ", ".join(kws) if kws else "general"
        src_tag = f"🔥HF Trending #{item['trending_rank']}" if tr_flag else "HF Daily"
        note = f"{src_tag} ({upvotes}↑) | 命中: {kw_str}"
        if pid in existing:
            skipped += 1
            print(f"  = [{topic}] {pid} ({src_tag} {upvotes}↑) [已在库:{existing[pid]['stage']}] | {item['title']}")
            continue
        if args.dry_run:
            print(f"  * [{topic}] {pid} ({src_tag} {upvotes}↑ | {kw_str}) | {item['title']}")
            continue
        rec = make_record(
            paper_id=pid,
            title=item["title"],
            topic=topic,
            url=item["url"],
            authors=item["authors"],
            published=item["published"],
            source="hf-trending" if tr_flag else "hf-daily",
            abstract=item["abstract"],
        )
        rec["triage_note"] = note
        records.append(rec)
        existing[pid] = rec
        added += 1
        print(f"  + [{topic}] {pid} ({src_tag} {upvotes}↑ | {kw_str}) | {item['title']}")

    if not args.dry_run:
        save_registry(records)
        print(f"\n[done] added={added}, duplicates_skipped={skipped}, total={len(records)} (index.html 已自动刷新)")
        if args.open_browser:
            cmd_open(args)


def cmd_ingest_window(args: argparse.Namespace) -> None:
    """Ingest high-impact (citation-ranked) arXiv papers from the past 3-6 months."""
    queries = [
        ("long-horizon", "long-horizon OR context-folding OR context compression"),
        ("rsi", "recursive self-improvement OR autonomous research OR self-improving agent"),
        ("ai4s", "scientific discovery OR AI for science OR physics-verified"),
        ("agent", "coding agent OR research agent OR software engineering agent"),
    ]
    records = load_registry()
    existing = index_by_id(records)
    added = 0
    skipped = 0

    print(f"[ingest-window] mining high-impact arXiv papers from past {args.months} months (per_topic={args.per_topic})...")
    for topic, q in queries:
        try:
            entries = fetch_openalex_entries(
                query=q,
                limit=args.per_topic,
                sort="citations",
                title_only=True,
                arxiv_only=True,
                months=args.months,
            )
        except Exception as e:
            print(f"[warn] window query failed for {topic}: {e}", file=sys.stderr)
            continue

        for item in entries:
            pid = item["id"]
            cites = item.get("cited_by_count", 0)
            if pid in existing:
                skipped += 1
                continue
            if args.dry_run:
                print(f"  * [{topic}] {pid} (引用:{cites} | {item['published']}) | {item['title']}")
                continue
            rec = make_record(
                paper_id=pid,
                title=item["title"],
                topic=topic,
                url=item["url"],
                authors=item["authors"],
                published=item["published"],
                source=f"window-{args.months}m",
                abstract=item["abstract"],
            )
            rec["triage_note"] = f"🔥近{args.months}个月高影响 | 引用 {cites}"
            records.append(rec)
            existing[pid] = rec
            added += 1
            print(f"  + [{topic}] {pid} (引用:{cites} | {item['published']}) | {item['title']}")

    if not args.dry_run:
        save_registry(records)
        print(f"[done] added={added}, duplicates_skipped={skipped}, total={len(records)} (index.html 已自动刷新)")


def cmd_ingest_arxiv(args: argparse.Namespace) -> None:
    if not SOURCES_PATH.exists():
        sys.exit(f"Missing {SOURCES_PATH}")
    cfg = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    records = load_registry()
    existing = index_by_id(records)
    added = 0
    skipped = 0

    for src in cfg.get("sources", []):
        name = src["name"]
        topic = src.get("topic", "general")
        query = src["query"]
        if args.source and args.source != name:
            continue
        print(f"[ingest] querying arXiv source '{name}' (max={args.max_per_source})...")
        try:
            entries = fetch_arxiv_entries(
                {
                    "search_query": query,
                    "start": 0,
                    "max_results": args.max_per_source,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                }
            )
        except Exception as e:
            print(f"[error] failed fetching '{name}': {e}", file=sys.stderr)
            continue

        for item in entries:
            pid = item["id"]
            if pid in existing:
                skipped += 1
                continue
            rec = make_record(
                paper_id=pid,
                title=item["title"],
                topic=topic,
                url=item["url"],
                authors=item["authors"],
                published=item["published"],
                source=name,
                abstract=item["abstract"],
            )
            records.append(rec)
            existing[pid] = rec
            added += 1
            print(f"  + [{topic}] {pid} | {item['title']}")

    save_registry(records)
    print(f"[done] added={added}, duplicates_skipped={skipped}, total={len(records)}")


def cmd_add(args: argparse.Namespace) -> None:
    records = load_registry()
    existing = index_by_id(records)

    if args.arxiv:
        pid = canonical_arxiv_id(args.arxiv)
        if pid in existing:
            print(f"[skip] '{pid}' already exists in registry (stage={existing[pid]['stage']}).")
            return
        meta = None
        if not args.offline:
            try:
                entries = fetch_arxiv_entries({"id_list": pid})
                if entries:
                    meta = entries[0]
            except Exception as e:
                print(f"[warn] arXiv API unavailable ({e}); trying arxiv.org/abs HTML metadata...", file=sys.stderr)
                try:
                    meta = fetch_arxiv_abs_meta(pid)
                except Exception as e2:
                    print(f"[warn] HTML metadata fallback failed ({e2}); falling back to manual fields.", file=sys.stderr)
        if meta:
            rec = make_record(
                paper_id=pid,
                title=args.title or meta["title"],
                topic=args.topic,
                url=args.url or meta["url"],
                authors=args.authors or meta["authors"],
                published=args.published or meta["published"],
                source="arxiv-manual",
                abstract=meta["abstract"],
            )
        else:
            rec = make_record(
                paper_id=pid,
                title=args.title or f"arXiv:{pid}",
                topic=args.topic,
                url=args.url or f"https://arxiv.org/abs/{pid}",
                authors=args.authors or "",
                published=args.published or "",
                source="arxiv-manual",
            )
    else:
        if not args.id or not args.title:
            sys.exit("When --arxiv is not set, both --id and --title are required.")
        pid = safe_filename(args.id)
        if pid in existing:
            print(f"[skip] '{pid}' already exists in registry (stage={existing[pid]['stage']}).")
            return
        rec = make_record(
            paper_id=pid,
            title=args.title,
            topic=args.topic,
            url=args.url or "",
            authors=args.authors or "",
            published=args.published or "",
            source="manual",
        )

    records.append(rec)
    save_registry(records)
    print(f"[added] {rec['id']} ({rec['topic']}) | {rec['title']}")


def cmd_triage(args: argparse.Namespace) -> None:
    records = load_registry()
    if args.list_raw:
        raw = [r for r in records if r.get("stage") == "RAW"]
        if not raw:
            print("No RAW papers waiting for triage.")
            return
        print(f"=== RAW Papers Awaiting Triage ({len(raw)}) ===")
        for r in raw:
            print(f"- {r['id']} [{r['topic']}] ({r.get('published', '')}) {r['title']}")
            if r.get("url"):
                print(f"  {r['url']}")
        return

    if not args.paper_id or not args.decision:
        sys.exit("Provide <paper_id> and --decision (TRIAGED|SKIP), or use --list.")

    by_id = index_by_id(records)
    pid = canonical_arxiv_id(args.paper_id) if args.paper_id not in by_id else args.paper_id
    if pid not in by_id:
        sys.exit(f"Paper '{args.paper_id}' not found in registry.")

    rec = by_id[pid]
    rec["stage"] = args.decision
    if args.note is not None:
        rec["triage_note"] = args.note
    save_registry(records)
    print(f"[triaged] {pid} -> {args.decision} | note: {rec['triage_note']}")


def cmd_audit(args: argparse.Namespace) -> None:
    records = load_registry()
    by_id = index_by_id(records)
    pid = canonical_arxiv_id(args.paper_id) if args.paper_id not in by_id else args.paper_id
    if pid not in by_id:
        sys.exit(f"Paper '{args.paper_id}' not found in registry. Run 'add' first.")

    rec = by_id[pid]
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PAPERS_DIR / f"{safe_filename(pid)}.md"

    if out_path.exists() and not args.force:
        print(f"[exists] Audit card already exists: {out_path}")
        return

    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    esc_title = rec["title"].replace('"', "'")
    esc_authors = rec.get("authors", "").replace('"', "'")
    rendered = (
        tpl.replace("{{ID}}", str(rec["id"]))
        .replace("{{TITLE}}", esc_title)
        .replace("{{AUTHORS}}", esc_authors)
        .replace("{{PUBLISHED}}", str(rec.get("published", "")))
        .replace("{{URL}}", str(rec.get("url", "")))
        .replace("{{TOPIC}}", str(rec.get("topic", "general")))
        .replace("{{DATE_READ}}", today_str())
    )
    out_path.write_text(rendered, encoding="utf-8")

    rec["note_path"] = str(out_path.relative_to(ROOT))
    if rec.get("stage") in {"RAW", "TRIAGED", "SKIP"}:
        rec["stage"] = "AUDITED"
    rec["date_read"] = today_str()
    save_registry(records)
    print(f"[created] {out_path}")


def cmd_sync(_args: argparse.Namespace) -> None:
    records = load_registry()
    by_id = index_by_id(records)
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)

    synced = 0
    sync_fields = [
        "title",
        "authors",
        "published",
        "url",
        "topic",
        "stage",
        "date_read",
        "contribution_tier",
        "feedback_loop",
        "evidence_rigor",
        "potential",
        "overall_score",
        "verdict",
        "one_liner",
        "tldr",
    ]

    for md_file in sorted(PAPERS_DIR.glob("*.md")):
        fm = parse_frontmatter(md_file.read_text(encoding="utf-8"))
        pid = str(fm.get("id", "")).strip()
        if not pid:
            print(f"[warn] skipping {md_file.name}: missing frontmatter 'id'", file=sys.stderr)
            continue
        if pid not in by_id:
            rec = make_record(
                paper_id=pid,
                title=str(fm.get("title", md_file.stem)),
                topic=str(fm.get("topic", "general")),
                url=str(fm.get("url", "")),
                authors=str(fm.get("authors", "")),
                published=str(fm.get("published", "")),
                source="note-sync",
            )
            records.append(rec)
            by_id[pid] = rec

        rec = by_id[pid]
        for k in sync_fields:
            if k in fm and fm[k] != "":
                rec[k] = fm[k]
        rec["note_path"] = str(md_file.relative_to(ROOT))
        synced += 1

    save_registry(records)
    print(f"[synced] {synced} audit card(s) synchronized into {REGISTRY_PATH.name}")


def md_escape(s: Any) -> str:
    return str(s or "").replace("|", "\\|").replace("\n", " ").strip()


def render_matrix_md(title: str, rows: List[Dict[str, Any]]) -> str:
    sorted_rows = sorted(
        rows,
        key=lambda r: (
            float(r.get("overall_score") or 0),
            float(r.get("potential") or 0),
            float(r.get("evidence_rigor") or 0),
        ),
        reverse=True,
    )
    lines = [
        f"# {title} — 跨论文横向对比矩阵",
        "",
        f"> 自动生成于 {today_str()}（共 {len(sorted_rows)} 篇深度解剖论文）。按 `Score -> Potential -> Rigor` 降序排列。",
        "",
        "| ID | 论文标题 | 贡献层级 | 反馈闭环 | 结果严谨 | 潜力 | 总分 | 裁决 | 一句话锐评 |",
        "|---|---|---|---|---:|---:|---:|---|---|",
    ]
    for r in sorted_rows:
        note_rel = r.get("note_path", "")
        id_cell = f"[{r['id']}](../{note_rel})" if note_rel else str(r["id"])
        lines.append(
            "| {id_c} | {title} | {tier} | {loop} | {rigor} | {pot} | **{score}** | `{verdict}` | {one} |".format(
                id_c=id_cell,
                title=md_escape(r.get("title", "")),
                tier=md_escape(r.get("contribution_tier", "-")),
                loop=md_escape(r.get("feedback_loop", "-")),
                rigor=r.get("evidence_rigor", 0),
                pot=r.get("potential", 0),
                score=r.get("overall_score", 0),
                verdict=md_escape(r.get("verdict", "PENDING")),
                one=md_escape(r.get("one_liner", "")),
            )
        )
    lines.append("")
    return "\n".join(lines)


def cmd_matrix(_args: argparse.Namespace) -> None:
    records = load_registry()
    audited = [r for r in records if r.get("stage") in {"AUDITED", "PROBED"}]
    MATRICES_DIR.mkdir(parents=True, exist_ok=True)

    all_path = MATRICES_DIR / "ALL.md"
    all_path.write_text(render_matrix_md("ALL Topics", audited), encoding="utf-8")

    by_topic: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in audited:
        topic = str(r.get("topic") or "general").strip()
        by_topic[topic].append(r)

    written = [all_path.name]
    for topic, rows in sorted(by_topic.items()):
        p = MATRICES_DIR / f"{safe_filename(topic)}.md"
        p.write_text(render_matrix_md(f"Topic: {topic}", rows), encoding="utf-8")
        written.append(p.name)

    print(f"[matrix] generated {len(written)} matrix file(s) in {MATRICES_DIR}: {', '.join(written)}")


def looks_like_arxiv(token: str) -> bool:
    t = token.strip()
    if "arxiv.org/" in t.lower():
        return True
    return bool(re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", t))


def parse_selection(expr: str, max_n: int) -> List[int]:
    s = expr.strip().lower()
    if not s or s in {"q", "quit", "n", "no"}:
        return []
    if s == "all":
        return list(range(1, max_n + 1))
    picked: List[int] = []
    for part in re.split(r"[,\s]+", s):
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            if bounds[0].isdigit() and bounds[1].isdigit():
                a, b = int(bounds[0]), int(bounds[1])
                for idx in range(min(a, b), max(a, b) + 1):
                    if 1 <= idx <= max_n and idx not in picked:
                        picked.append(idx)
        elif part.isdigit():
            idx = int(part)
            if 1 <= idx <= max_n and idx not in picked:
                picked.append(idx)
    return picked


def cmd_search(args: argparse.Namespace) -> None:
    raw_q = " ".join(args.query).strip()
    if not raw_q:
        sys.exit("Please provide a search query, e.g.: paper search 'autonomous research'")

    native_arxiv_syntax = any(tok in raw_q for tok in ("ti:", "abs:", "cat:", "au:", "all:"))
    engine = args.engine
    if native_arxiv_syntax and engine == "auto":
        engine = "arxiv"

    entries: List[Dict[str, Any]] = []
    used_engine = engine

    if engine == "arxiv":
        if native_arxiv_syntax:
            arxiv_query = raw_q
        elif args.title_only:
            arxiv_query = f'ti:"{raw_q}"'
        else:
            terms = [t for t in raw_q.split() if t]
            arxiv_query = " AND ".join(f"all:{t}" for t in terms) if len(terms) > 1 else f"all:{raw_q}"
        sort_by = "relevance" if args.sort == "relevance" else "submittedDate"
        print(f"[search:arxiv] query={arxiv_query!r} (sort={args.sort}, limit={args.limit})...")
        try:
            entries = fetch_arxiv_entries(
                {
                    "search_query": arxiv_query,
                    "start": 0,
                    "max_results": args.limit,
                    "sortBy": sort_by,
                    "sortOrder": "descending",
                }
            )
        except Exception as e:
            print(f"[warn] arXiv API failed ({e}); falling back to OpenAlex arXiv index...", file=sys.stderr)
            used_engine = "openalex"
            entries = fetch_openalex_entries(
                query=raw_q,
                limit=args.limit,
                sort=args.sort,
                title_only=args.title_only,
                arxiv_only=not args.all_venues,
            )
    else:
        used_engine = "openalex"
        scope_label = "all-venues" if args.all_venues else "arXiv"
        win_label = f", last {args.months}m" if args.months else ""
        print(f"[search:openalex/{scope_label}] query={raw_q!r} (sort={args.sort}, limit={args.limit}{win_label})...")
        try:
            entries = fetch_openalex_entries(
                query=raw_q,
                limit=args.limit,
                sort=args.sort,
                title_only=args.title_only,
                arxiv_only=not args.all_venues,
                months=args.months,
            )
        except Exception as e:
            print(f"[warn] OpenAlex failed ({e}); trying arXiv API...", file=sys.stderr)
            used_engine = "arxiv"
            arxiv_query = f'ti:"{raw_q}"' if args.title_only else f"all:{raw_q}"
            entries = fetch_arxiv_entries(
                {
                    "search_query": arxiv_query,
                    "start": 0,
                    "max_results": args.limit,
                    "sortBy": "relevance" if args.sort == "relevance" else "submittedDate",
                    "sortOrder": "descending",
                }
            )

    if not entries:
        print("No matching papers found.")
        return

    records = load_registry()
    existing = index_by_id(records)

    print(f"\n=== Search Results via {used_engine} ({len(entries)}) ===")
    for i, item in enumerate(entries, start=1):
        status = f" [已在库:{existing[item['id']]['stage']}]" if item["id"] in existing else ""
        print(f"[{i}] {item['id']} ({item['published']}){status} | {item['title']}")
        if item["authors"]:
            print(f"    Authors : {item['authors']}")
        if item["abstract"]:
            snippet = item["abstract"][:180] + ("..." if len(item["abstract"]) > 180 else "")
            print(f"    Abstract: {snippet}")
        print(f"    URL     : {item['url']}")

    if args.no_interactive:
        return

    if args.auto_add:
        selected = list(range(1, len(entries) + 1))
    else:
        try:
            ans = input("\n输入要入库的编号 (如 1,3 / 1-3 / all / 回车退出): ")
        except EOFError:
            return
        selected = parse_selection(ans, len(entries))

    if not selected:
        print("[skip] 未选择任何论文。")
        return

    added = 0
    for idx in selected:
        item = entries[idx - 1]
        pid = item["id"]
        if pid in existing:
            print(f"  = {pid} 已在库中 (stage={existing[pid]['stage']})")
            continue
        rec = make_record(
            paper_id=pid,
            title=item["title"],
            topic=args.topic,
            url=item["url"],
            authors=item["authors"],
            published=item["published"],
            source=f"search:{raw_q}",
            abstract=item["abstract"],
        )
        records.append(rec)
        existing[pid] = rec
        added += 1
        print(f"  + [{args.topic}] {pid} | {item['title']}")

    save_registry(records)
    print(f"[done] added={added}, total={len(records)} (index.html 已自动刷新)")
    if args.open_browser:
        cmd_open(args)


def cmd_grab(args: argparse.Namespace) -> None:
    add_ns = argparse.Namespace(
        arxiv=args.target,
        id="",
        title=args.title,
        url="",
        authors="",
        published="",
        topic=args.topic,
        offline=args.offline,
    )
    cmd_add(add_ns)
    pid = canonical_arxiv_id(args.target)
    records = load_registry()
    rec = index_by_id(records).get(pid)
    if rec:
        print(f"  Title    : {rec['title']}")
        if rec.get("authors"):
            print(f"  Authors  : {rec['authors']}")
        if rec.get("published"):
            print(f"  Published: {rec['published']}")
        if rec.get("abstract"):
            print(f"  Abstract : {rec['abstract'][:320]}{'...' if len(rec['abstract']) > 320 else ''}")
        print(f"  HTML     : {ROOT / 'index.html'} (已自动刷新)")

    if args.audit:
        cmd_audit(argparse.Namespace(paper_id=pid, force=False))
    if args.open_browser:
        cmd_open(args)


def cmd_open(_args: argparse.Namespace) -> None:
    records = load_registry()
    out_path = build_html_dashboard(ROOT, records)
    print(f"[open] {out_path}")
    if sys.platform == "darwin":
        subprocess.run(["open", str(out_path)], check=False)
    else:
        webbrowser.open(out_path.as_uri())


def cmd_prompt(args: argparse.Namespace) -> None:
    records = load_registry()
    by_id = index_by_id(records)
    pid = canonical_arxiv_id(args.paper_id) if args.paper_id not in by_id else args.paper_id
    if pid not in by_id:
        sys.exit(f"Paper '{args.paper_id}' not found in registry. Run 'paper {args.paper_id}' first.")
    rec = by_id[pid]
    base_prompt = PROMPT_PATH.read_text(encoding="utf-8") if PROMPT_PATH.exists() else ""
    assembled = (
        f"{base_prompt.strip()}\n\n"
        f"---\n"
        f"待解剖论文信息：\n"
        f"- ID: {rec['id']}\n"
        f"- Title: {rec['title']}\n"
        f"- Authors: {rec.get('authors', '')}\n"
        f"- Published: {rec.get('published', '')}\n"
        f"- URL: {rec.get('url', '')}\n"
        f"- HTML: https://arxiv.org/html/{rec['id']}v1\n"
        f"- Abstract:\n{rec.get('abstract', '(无摘要)')}\n"
    )
    if args.copy and sys.platform == "darwin":
        subprocess.run(["pbcopy"], input=assembled.encode("utf-8"), check=True)
        print(f"[copied] 已复制 {pid} 的对抗式阅读 Prompt 到剪贴板（共 {len(assembled)} 字）。")
    else:
        print(assembled)


def cmd_serve(args: argparse.Namespace) -> None:
    """Serve index.html over localhost so browser clicks persist directly to registry.jsonl."""
    records = load_registry()
    build_html_dashboard(ROOT, records)
    port = args.port

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *h_args: Any, **h_kwargs: Any) -> None:
            super().__init__(*h_args, directory=str(ROOT), **h_kwargs)

        def log_message(self, format: str, *f_args: Any) -> None:
            return  # keep terminal clean

        def do_POST(self) -> None:
            if self.path != "/api/update":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            try:
                payload = json.loads(body.decode("utf-8"))
                pid = str(payload.get("id") or "").strip()
                recs = load_registry()
                rec = index_by_id(recs).get(pid)
                if not rec:
                    self.send_error(404, "paper not found")
                    return
                if "stage" in payload and payload["stage"] in {"RAW", "TRIAGED", "SKIP"}:
                    rec["stage"] = payload["stage"]
                if "read_done" in payload:
                    rec["read_done"] = bool(payload["read_done"])
                save_registry(recs, refresh_html=True)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')
            except Exception as e:
                self.send_error(400, str(e))

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/index.html"
    print(f"[serve] Live dashboard running at {url} (Ctrl+C to stop)")
    if not args.no_open:
        if sys.platform == "darwin":
            subprocess.run(["open", url], check=False)
        else:
            webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[serve] stopped.")


def cmd_render(_args: argparse.Namespace) -> None:
    records = load_registry()
    out_path = build_html_dashboard(ROOT, records)
    print(f"[rendered] {out_path} ({len(records)} paper(s))")


def cmd_stats(_args: argparse.Namespace) -> None:
    records = load_registry()
    if not records:
        print("Registry is empty. Run 'ingest-arxiv' or 'add' to start.")
        return

    stages = Counter(r.get("stage", "UNKNOWN") for r in records)
    verdicts = Counter(r.get("verdict") or "UNDECIDED" for r in records if r.get("stage") in {"AUDITED", "PROBED"})
    loops = Counter(r.get("feedback_loop") or "UNSET" for r in records if r.get("stage") in {"AUDITED", "PROBED"})

    print("=== Paper Pipeline Funnel ===")
    for s in ["RAW", "TRIAGED", "AUDITED", "PROBED", "SKIP"]:
        print(f"  {s:<8}: {stages.get(s, 0)}")
    print(f"  TOTAL   : {len(records)}")

    if verdicts:
        print("\n=== Research Taste Verdicts (Audited) ===")
        for k, v in verdicts.most_common():
            print(f"  {k:<12}: {v}")

    if loops:
        print("\n=== Feedback Loop Quality (Audited) ===")
        for k, v in loops.most_common():
            print(f"  {k:<14}: {v}")

    triaged = [r for r in records if r.get("stage") == "TRIAGED"]
    if triaged:
        print(f"\n=== Next Up for Deep Audit ({len(triaged)}) ===")
        for r in triaged[:5]:
            print(f"  - {r['id']} [{r['topic']}] {r['title']}")

    audited = [r for r in records if r.get("stage") in {"AUDITED", "PROBED"}]
    if audited:
        top = sorted(audited, key=lambda x: float(x.get("overall_score") or 0), reverse=True)[:5]
        print("\n=== Top Rated Papers ===")
        for r in top:
            print(
                f"  - [{r.get('overall_score', 0)}/5 | {r.get('verdict', '-')}] "
                f"{r['id']}: {r['title']} — {r.get('one_liner', '')}"
            )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Unified Paper Data & Critical Reading Pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest-arxiv", help="Fetch latest papers from sources.json via arXiv API")
    p_ing.add_argument("--max-per-source", type=int, default=10)
    p_ing.add_argument("--source", type=str, default="", help="Only fetch a single named source")
    p_ing.set_defaults(func=cmd_ingest_arxiv)

    p_hf = sub.add_parser("ingest-hf", help="Fetch HuggingFace Trending + Daily hot papers filtered by Agent/RSI/AI4S/Long-Horizon/LLM")
    p_hf.add_argument("--days", type=int, default=2, help="Also include last N days of HF daily papers (default: 2; 0 for trending only)")
    p_hf.add_argument("--max-months", type=int, default=6, help="Keep papers published within last N months (default: 6; 0=no limit)")
    p_hf.add_argument("--no-trending", action="store_true", help="Disable HF Trending Papers priority")
    p_hf.add_argument("--min-upvotes", type=int, default=None, help="Minimum HF upvotes (default from sources.json)")
    p_hf.add_argument("--top", type=int, default=None, help="Max matched papers to ingest (default from sources.json)")
    p_hf.add_argument("--all-topics", action="store_true", help="Include hot papers outside configured interest topics")
    p_hf.add_argument("--dry-run", action="store_true", help="Preview matched HF hot papers without writing to registry")
    p_hf.add_argument("--open", dest="open_browser", action="store_true", help="Open index.html after ingesting")
    p_hf.set_defaults(func=cmd_ingest_hf)

    p_win = sub.add_parser("ingest-window", help="Ingest high-citation arXiv papers from past 3-6 months")
    p_win.add_argument("--months", type=int, default=6, help="Lookback window in months (default: 6)")
    p_win.add_argument("--per-topic", type=int, default=4, help="Max papers per topic (default: 4)")
    p_win.add_argument("--dry-run", action="store_true")
    p_win.set_defaults(func=cmd_ingest_window)

    p_sea = sub.add_parser("search", help="Search arXiv (or all venues) by keywords and interactively pick papers")
    p_sea.add_argument("query", nargs="+", help="Search keywords (or native arXiv query like ti:...)")
    p_sea.add_argument("--limit", type=int, default=8, help="Max results to fetch (default: 8)")
    p_sea.add_argument("--sort", choices=["date", "relevance", "citations"], default="date")
    p_sea.add_argument("--months", type=int, default=0, help="Optional lookback window in months (e.g. 6)")
    p_sea.add_argument("--title-only", action="store_true", help="Restrict search to paper titles")
    p_sea.add_argument("--engine", choices=["auto", "openalex", "arxiv"], default="auto")
    p_sea.add_argument("--all-venues", action="store_true", help="Search beyond arXiv (Nature, Science, conferences)")
    p_sea.add_argument("--topic", type=str, default="autoresearch")
    p_sea.add_argument("--no-interactive", action="store_true", help="Print results only, do not prompt")
    p_sea.add_argument("--auto-add", action="store_true", help="Automatically add all returned papers")
    p_sea.add_argument("--open", dest="open_browser", action="store_true", help="Open index.html after adding")
    p_sea.set_defaults(func=cmd_search)

    p_grab = sub.add_parser("grab", help="Quickly add a specific arXiv URL or ID (also works without typing 'grab')")
    p_grab.add_argument("target", help="arXiv ID or URL (abs / pdf / html)")
    p_grab.add_argument("--topic", type=str, default="autoresearch")
    p_grab.add_argument("--title", type=str, default="")
    p_grab.add_argument("--audit", action="store_true", help="Also generate the 6-dim audit card immediately")
    p_grab.add_argument("--open", dest="open_browser", action="store_true", help="Open index.html in browser")
    p_grab.add_argument("--offline", action="store_true")
    p_grab.set_defaults(func=cmd_grab)

    p_open = sub.add_parser("open", help="Refresh and open index.html in the default browser")
    p_open.set_defaults(func=cmd_open)

    p_srv = sub.add_parser("serve", help="Run local live dashboard so clicks write directly to registry.jsonl")
    p_srv.add_argument("--port", type=int, default=8765)
    p_srv.add_argument("--no-open", action="store_true")
    p_srv.set_defaults(func=cmd_serve)

    p_prm = sub.add_parser("prompt", help="Output or copy the adversarial reader prompt for a paper")
    p_prm.add_argument("paper_id")
    p_prm.add_argument("--copy", action="store_true", help="Copy prompt to macOS clipboard via pbcopy")
    p_prm.set_defaults(func=cmd_prompt)

    p_add = sub.add_parser("add", help="Manually add a paper by arXiv ID or custom metadata")
    p_add.add_argument("--arxiv", type=str, default="", help="arXiv ID or URL (e.g. 2408.06292)")
    p_add.add_argument("--id", type=str, default="", help="Custom paper ID (when --arxiv is omitted)")
    p_add.add_argument("--title", type=str, default="")
    p_add.add_argument("--url", type=str, default="")
    p_add.add_argument("--authors", type=str, default="")
    p_add.add_argument("--published", type=str, default="")
    p_add.add_argument("--topic", type=str, default="autoresearch")
    p_add.add_argument("--offline", action="store_true", help="Do not query arXiv API")
    p_add.set_defaults(func=cmd_add)

    p_tri = sub.add_parser("triage", help="Triage RAW papers into TRIAGED or SKIP")
    p_tri.add_argument("paper_id", nargs="?", default="")
    p_tri.add_argument("--decision", choices=["TRIAGED", "SKIP"])
    p_tri.add_argument("--note", type=str, default="")
    p_tri.add_argument("--list", dest="list_raw", action="store_true", help="List RAW papers")
    p_tri.set_defaults(func=cmd_triage)

    p_aud = sub.add_parser("audit", help="Create a 6-dimension deep audit Markdown card")
    p_aud.add_argument("paper_id")
    p_aud.add_argument("--force", action="store_true", help="Overwrite existing audit card")
    p_aud.set_defaults(func=cmd_audit)

    p_syn = sub.add_parser("sync", help="Sync YAML frontmatter from papers/*.md back to registry.jsonl")
    p_syn.set_defaults(func=cmd_sync)

    p_mat = sub.add_parser("matrix", help="Generate cross-paper comparison matrices in matrices/")
    p_mat.set_defaults(func=cmd_matrix)

    p_ren = sub.add_parser("render", help="Regenerate the always-up-to-date index.html dashboard")
    p_ren.set_defaults(func=cmd_render)

    p_st = sub.add_parser("stats", help="Show reading funnel, verdicts, and top papers")
    p_st.set_defaults(func=cmd_stats)

    return p


def main() -> None:
    argv = sys.argv[1:]
    known_cmds = {
        "ingest-arxiv", "ingest-hf", "ingest-window", "search", "grab", "add", "triage",
        "audit", "sync", "matrix", "render", "open", "serve", "prompt", "stats",
        "-h", "--help",
    }
    if argv and argv[0] not in known_cmds and looks_like_arxiv(argv[0]):
        argv = ["grab"] + argv
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
