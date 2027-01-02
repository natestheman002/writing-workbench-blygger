#!/usr/bin/env python3
"""
Static Blygger 0.4 generator for essay-workbench.
Supports both the 6-essay pilot (`blyg_manifest.json`) and full 141-essay library (`blyg_manifest_full.json`).
Features:
  - Automatic internal hypertext cross-linking across all essays in the manifest
  - Automatic "Referenced by" backlinks on every essay page
  - Blygger 0.4 static protocol surfaces: blyg.json, feed.xml (50-item window), items/index.json,
    items/{id}.json, items/{id}/v{ver}.json, f/{id}/index.html, f/{id}/v{ver}/index.html
  - Start Here + Drafts + Published + Archive pages with instant title filter
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import format_datetime
import hashlib
import html
import json
from pathlib import Path
import re
import secrets
import shutil
import time
import urllib.parse
import xml.etree.ElementTree as ET


NS_BLYG = "https://blygger.org/ns/0.1"
FEED_WINDOW = 50
HOPPER_EXCERPT_CHARS = 280
CROCKFORD_B32 = "0123456789abcdefghjkmnpqrstvwxyz"


BLYG_ID_RE = re.compile(r"^[0-7][0-9a-hjkmnp-tv-z]{25}$")


def generate_blyg_id() -> str:
    """Generate a Blygger 0.4 §5.1 ID: 128 random bits as 26 lowercase Crockford base32 chars."""
    val = int.from_bytes(secrets.token_bytes(16), "big")
    chars = []
    for _ in range(26):
        chars.append(CROCKFORD_B32[val & 31])
        val >>= 5
    return "".join(reversed(chars))


def item_page_dir(it: dict) -> str:
    return "t" if it.get("kind") == "thread" else "f"


def item_rel_page(it: dict) -> str:
    return f"{item_page_dir(it)}/{it.get('slug') or it['id']}/"


def norm_title(s: str) -> str:
    s = html.unescape(s).strip().lower()
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2014", "-").replace("\u2013", "-")
    s = re.sub(r"\s+", " ", s)
    return s.strip(' "\'.,;:')


def strip_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    fm: dict[str, str] = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            for line in parts[1].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    fm[k.strip()] = v.strip().strip('"').strip("'")
            body = parts[2]
    return fm, body.lstrip("\n")


def parse_essay(raw: str) -> dict:
    fm, body = strip_frontmatter(raw)
    lines = body.splitlines()
    title = fm.get("title", "").strip()
    date_str = ""
    dek = ""
    idx = 0

    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and lines[idx].startswith("# "):
        title = lines[idx][2:].strip()
        idx += 1

    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and re.match(r"^\*\d{4}-\d{2}-\d{2}\*$", lines[idx].strip()):
        date_str = lines[idx].strip().strip("*")
        idx += 1

    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines):
        cand = lines[idx].strip()
        if cand.startswith("*") and cand.endswith("*") and not cand.startswith("**") and len(cand) < 550:
            dek = cand.strip("*")
            idx += 1
            while idx < len(lines) and not lines[idx].strip():
                idx += 1
            if idx < len(lines) and lines[idx].strip() == "---":
                idx += 1

    content_body = "\n".join(lines[idx:]).lstrip("\n").strip()
    words = len(content_body.split())
    read_min = max(1, round(words / 230))
    return {
        "title": title,
        "date_str": date_str,
        "dek": dek,
        "content_body": content_body,
        "content_md": body.strip(),
        "words": words,
        "read_min": read_min,
    }


def role_label_text(role: str, kind: str = "fragment") -> str:
    if kind == "thread":
        return "Thread"
    if role == "bridge":
        return "Bridge Essay"
    if role == "published":
        return "Published"
    if role == "note":
        return "Note"
    return "Working Draft"


def preview_attrs_for(target_id: str, by_id: dict[str, dict] | None) -> str:
    if not by_id:
        return ""
    tgt = by_id.get(target_id)
    if not tgt:
        return ""
    meta = f"{role_label_text(tgt['role'], tgt.get('kind', 'fragment'))} · {tgt['read_min']} min read · {tgt['words']:,} words"
    parts = [
        f' data-preview-title="{html.escape(tgt["title"], quote=True)}"',
        f' data-preview-meta="{html.escape(meta, quote=True)}"',
    ]
    if tgt.get("dek"):
        parts.append(f' data-preview-dek="{html.escape(tgt["dek"], quote=True)}"')
    return "".join(parts)


def _target_href(href_root: str, target_id: str, by_id: dict[str, dict] | None) -> str:
    tgt = by_id.get(target_id) if by_id else None
    if tgt:
        return f"{href_root}{item_rel_page(tgt)}"
    return f"{href_root}f/{target_id}/"


def render_inline(
    text: str,
    title_map: dict[str, tuple[str, str]],
    href_root: str,
    linked_ids: set[str] | None = None,
    self_origins: tuple[str, ...] = (),
    by_id: dict[str, dict] | None = None,
    include_preview: bool = True,
) -> str:
    code_slots: list[str] = []

    def _code_sub(m: re.Match) -> str:
        code_slots.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{len(code_slots)-1}\x00"

    t = re.sub(r"`([^`]+)`", _code_sub, text)

    link_slots: list[str] = []

    def _bracket_sub(m: re.Match) -> str:
        raw_ref = m.group(1).strip()
        custom_label = (m.group(2) or "").strip()
        tgt = by_id.get(raw_ref) if by_id else None
        if not tgt:
            return m.group(0)
        target_id = tgt["id"]
        if linked_ids is not None:
            linked_ids.add(target_id)
        href = html.escape(_target_href(href_root, target_id, by_id), quote=True)
        pattrs = preview_attrs_for(target_id, by_id) if include_preview else ""
        label = html.escape(custom_label or tgt["title"])
        link_slots.append(f'<a class="xref" href="{href}"{pattrs}>{label}</a>')
        return f"\x00LINK{len(link_slots)-1}\x00"

    t = re.sub(r"(?<!!)\[\[([A-Za-z0-9_-]+)(?:\s*\|\s*([^\]]+))?\]\]", _bracket_sub, t)

    def _link_sub(m: re.Match) -> str:
        label = html.escape(m.group(1))
        raw_url = m.group(2)
        m_self = None
        for orig in self_origins:
            base = orig.rstrip("/")
            if base and (raw_url.startswith(base + "/f/") or raw_url.startswith(base + "/t/")):
                m_self = re.match(r"^" + re.escape(base) + r"/[ft]/([^/#?]+)/?$", raw_url)
                if m_self:
                    break
        if m_self:
            raw_ref = m_self.group(1)
            tgt = by_id.get(raw_ref) if by_id else None
            target_id = tgt["id"] if tgt else raw_ref
            if linked_ids is not None:
                linked_ids.add(target_id)
            href = html.escape(_target_href(href_root, target_id, by_id), quote=True)
            pattrs = preview_attrs_for(target_id, by_id) if include_preview else ""
            link_slots.append(f'<a class="xref" href="{href}"{pattrs}>{label}</a>')
            return f"\x00LINK{len(link_slots)-1}\x00"
        url = html.escape(raw_url, quote=True)
        is_ext = url.startswith(("http://", "https://"))
        ext_attrs = ' class="ext" target="_blank" rel="noopener noreferrer"' if is_ext else ""
        link_slots.append(f'<a href="{url}"{ext_attrs}>{label}</a>')
        return f"\x00LINK{len(link_slots)-1}\x00"

    t = re.sub(r"\[([^\]]+)\]\(((?:[^()\s]+|\([^()\s]*\))+)\)", _link_sub, t)
    t = html.escape(t)

    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)

    def _em_sub(m: re.Match) -> str:
        inner = m.group(1)
        key = norm_title(inner)
        hit = title_map.get(key)
        if not hit and ":" in inner:
            hit = title_map.get(norm_title(inner.split(":", 1)[0]))
        if hit:
            target_id, _ = hit
            if linked_ids is not None:
                linked_ids.add(target_id)
            href = _target_href(href_root, target_id, by_id)
            pattrs = preview_attrs_for(target_id, by_id) if include_preview else ""
            return f'<a class="xref" href="{html.escape(href, quote=True)}"{pattrs}><em>{inner}</em></a>'
        return f"<em>{inner}</em>"

    t = re.sub(r"\*([^*]+)\*", _em_sub, t)

    for i, repl in enumerate(link_slots):
        t = t.replace(f"\x00LINK{i}\x00", repl)
    for i, repl in enumerate(code_slots):
        t = t.replace(f"\x00CODE{i}\x00", repl)
    return t


TRANSCLUDE_RE = re.compile(r"^!\[\[([A-Za-z0-9_-]+)(?:\s*\|\s*([^\]]+))?\]\]$")


def md_to_html(
    md_text: str,
    title_map: dict[str, tuple[str, str]],
    href_root: str,
    linked_ids: set[str] | None = None,
    self_origins: tuple[str, ...] = (),
    by_id: dict[str, dict] | None = None,
    include_preview: bool = True,
    transcluded_ids: list[str] | None = None,
    _stack: set[str] | None = None,
) -> str:
    lines = md_text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    stack = _stack if _stack is not None else set()

    while i < n:
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if stripped == "---":
            out.append("<hr>")
            i += 1
            continue
        tm = TRANSCLUDE_RE.match(stripped)
        if tm and by_id:
            raw_ref = tm.group(1).strip()
            custom_label = (tm.group(2) or "").strip()
            tgt = by_id.get(raw_ref)
            target_id = tgt["id"] if tgt else raw_ref
            if tgt and target_id not in stack:
                if linked_ids is not None:
                    linked_ids.add(target_id)
                if transcluded_ids is not None and target_id not in transcluded_ids:
                    transcluded_ids.append(target_id)
                sub_tmap = {k: v for k, v in title_map.items() if v[0] != target_id}
                inner_html = md_to_html(
                    tgt["content_body"],
                    sub_tmap,
                    href_root,
                    None,
                    self_origins,
                    by_id,
                    include_preview,
                    None,
                    stack | {target_id},
                )
                href = html.escape(_target_href(href_root, target_id, by_id), quote=True)
                pattrs = preview_attrs_for(target_id, by_id) if include_preview else ""
                lbl = html.escape(custom_label or tgt["title"])
                rlbl = html.escape(role_label_text(tgt["role"], tgt.get("kind", "fragment")))
                dt = html.escape(tgt.get("date_str") or tgt["updated"][:10])
                out.append(
                    f'<figure class="transclusion" data-blyg-quote="{html.escape(target_id, quote=True)}">\n'
                    f'  <div class="transclusion-body">\n{inner_html}\n  </div>\n'
                    f'  <figcaption>Transcluded from <a class="xref" href="{href}"{pattrs}>{lbl}</a> · {rlbl} · {dt}</figcaption>\n'
                    f'</figure>'
                )
                i += 1
                continue
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            lvl = min(4, len(hm.group(1)))
            heading_html = render_inline(hm.group(2).strip(), title_map, href_root, linked_ids, self_origins, by_id, include_preview)
            slug = re.sub(r"[^a-z0-9]+", "-", hm.group(2).lower()).strip("-")
            out.append(f'<h{lvl} id="{slug}">{heading_html}</h{lvl}>')
            i += 1
            continue
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            inner_paras = [p.strip() for p in "\n".join(q_lines).split("\n\n") if p.strip()]
            q_html = "".join(
                f"<p>{render_inline(p.replace(chr(10), ' '), title_map, href_root, linked_ids, self_origins, by_id, include_preview)}</p>"
                for p in inner_paras
            )
            out.append(f"<blockquote>{q_html}</blockquote>")
            continue
        if re.match(r"^[-*]\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                item_txt = re.sub(r"^[-*]\s+", "", lines[i].strip())
                items.append(f"<li>{render_inline(item_txt, title_map, href_root, linked_ids, self_origins, by_id, include_preview)}</li>")
                i += 1
            out.append("<ul>\n" + "\n".join(items) + "\n</ul>")
            continue
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_txt = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                items.append(f"<li>{render_inline(item_txt, title_map, href_root, linked_ids, self_origins, by_id, include_preview)}</li>")
                i += 1
            out.append("<ol>\n" + "\n".join(items) + "\n</ol>")
            continue
        p_lines: list[str] = []
        while i < n:
            s = lines[i].strip()
            if (
                not s
                or s == "---"
                or TRANSCLUDE_RE.match(s)
                or s.startswith("#")
                or s.startswith(">")
                or re.match(r"^[-*]\s+", s)
                or re.match(r"^\d+\.\s+", s)
            ):
                break
            p_lines.append(s)
            i += 1
        out.append(f"<p>{render_inline(' '.join(p_lines), title_map, href_root, linked_ids, self_origins, by_id, include_preview)}</p>")

    return "\n".join(out)


def rfc822(iso_str: str) -> str:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    return format_datetime(dt.astimezone(timezone.utc), usegmt=True)


def escape_xml(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def cdata(s: str) -> str:
    return "<![CDATA[" + s.replace("]]>", "]]]]><![CDATA[>") + "]]>"


STYLE_CSS = """/* Static Blyg (Protocol 0.4) — writing-workbench-blygger */
:root {
  --bg: #faf8f4;
  --surface: #f2eee6;
  --ink: #1f1e1b;
  --muted: #656056;
  --accent: #8c4a27;
  --accent-soft: #f0e3d8;
  --border: #e4ddd1;
  --maxw: 44rem;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #161513;
    --surface: #1f1d1a;
    --ink: #e8e3d9;
    --muted: #a39b8e;
    --accent: #d98a5b;
    --accent-soft: #2e231c;
    --border: #2f2c27;
  }
}
* { box-sizing: border-box; }
html { font-size: 100%; -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: Georgia, "Iowan Old Style", "Palatino Linotype", Palatino, serif;
  font-size: 1.125rem;
  line-height: 1.72;
}
a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 2.5px; }
a:hover { text-decoration-thickness: 2px; }
a.xref { text-decoration-style: dashed; text-decoration-thickness: 1.5px; }
a.xref:hover { text-decoration-style: solid; }
article a.ext { text-decoration-style: solid; }
article a.ext::after {
  content: "\\2009\\2197";
  font-style: normal;
  font-size: 0.76em;
  opacity: 0.62;
  display: inline-block;
  text-decoration: none;
}
.xref-preview {
  position: absolute;
  z-index: 50;
  max-width: 24rem;
  padding: 0.7rem 0.9rem;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.14);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.85rem;
  line-height: 1.45;
}
.xref-preview-title {
  display: block;
  font-family: Georgia, serif;
  font-weight: 700;
  font-size: 0.95rem;
  color: var(--ink);
  margin-bottom: 0.25rem;
}
.xref-preview-dek {
  display: block;
  color: var(--muted);
  margin-bottom: 0.35rem;
}
.xref-preview-meta {
  display: block;
  font-size: 0.75rem;
  color: var(--accent);
  font-weight: 600;
}
@media print { .xref-preview { display: none; } }
.site-header {
  border-bottom: 1px solid var(--border);
  padding: 0.95rem 1.25rem 0.85rem;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}
.site-header-inner, main, .site-footer {
  max-width: var(--maxw);
  margin: 0 auto;
}
.site-header-inner {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
}
.site-header-top {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.5rem 1.4rem;
}
.site-brand {
  font-family: Georgia, serif;
  font-size: 1.2rem;
  font-weight: 700;
  color: var(--ink);
  text-decoration: none;
  letter-spacing: -0.01em;
}
.site-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 0.95rem;
  font-size: 0.9rem;
}
.site-nav a { color: var(--ink); text-decoration: none; opacity: 0.86; }
.site-nav a:hover { color: var(--accent); opacity: 1; text-decoration: underline; }
.site-nav-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem 0.85rem;
  font-size: 0.78rem;
  color: var(--muted);
}
.site-nav-meta a { color: var(--muted); text-decoration: none; opacity: 0.85; }
.site-nav-meta a:hover { color: var(--accent); opacity: 1; text-decoration: underline; }
main { padding: 2.25rem 1.25rem 3.5rem; }
.hero {
  margin-bottom: 2.25rem;
  padding-bottom: 1.5rem;
  border-bottom: 1px solid var(--border);
}
.hero h1 {
  margin: 0 0 0.6rem;
  font-size: 2rem;
  line-height: 1.2;
  letter-spacing: -0.02em;
}
.hero p { margin: 0.45rem 0; color: var(--muted); font-size: 1.04rem; }
.section-label {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.78rem;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--muted);
  margin: 2rem 0 1rem;
}
.grid-2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(17rem, 1fr));
  gap: 1rem;
  margin-top: 1.5rem;
}
.nav-card {
  display: block;
  padding: 1.15rem 1.25rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  text-decoration: none;
  color: var(--ink);
}
.nav-card:hover { border-color: var(--accent); }
.nav-card h3 { margin: 0 0 0.3rem; font-size: 1.12rem; color: var(--accent); }
.nav-card p { margin: 0; font-size: 0.92rem; color: var(--muted); line-height: 1.48; }
.pair-group {
  margin-bottom: 1.5rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  background: var(--bg);
}
.pair-card { padding: 1.2rem 1.35rem; }
.pair-card + .pair-card {
  border-top: 1px solid var(--border);
  background: var(--surface);
}
.badge-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.4rem;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.78rem;
  color: var(--muted);
}
.badge {
  display: inline-block;
  padding: 0.14rem 0.52rem;
  border-radius: 999px;
  font-weight: 600;
  font-size: 0.72rem;
  letter-spacing: 0.02em;
}
.badge-bridge { background: var(--accent-soft); color: var(--accent); }
.badge-published { background: var(--accent-soft); color: var(--accent); }
.badge-companion, .badge-draft { background: var(--border); color: var(--ink); }
.badge-note { background: #e6f2ec; color: #1f5c3e; }
.badge-thread { background: #e5ecf6; color: #244b7a; }
@media (prefers-color-scheme: dark) {
  .badge-note { background: #1e3328; color: #8ad6ad; }
  .badge-thread { background: #1c293a; color: #8bb8f0; }
}
figure.transclusion {
  margin: 1.5rem 0;
  padding: 1.05rem 1.25rem;
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  border-radius: 8px;
  background: var(--surface);
}
figure.transclusion .transclusion-body > :first-child { margin-top: 0; }
figure.transclusion .transclusion-body > :last-child { margin-bottom: 0; }
figure.transclusion figcaption {
  margin-top: 0.75rem;
  padding-top: 0.55rem;
  border-top: 1px dashed var(--border);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.8rem;
  color: var(--muted);
}
.pair-card h2 {
  margin: 0 0 0.4rem;
  font-size: 1.3rem;
  line-height: 1.28;
}
.pair-card h2 a { color: var(--ink); text-decoration: none; }
.pair-card h2 a:hover { color: var(--accent); text-decoration: underline; }
.dek {
  margin: 0;
  color: var(--muted);
  font-size: 0.96rem;
  line-height: 1.55;
}
article header {
  margin-bottom: 1.75rem;
  padding-bottom: 1.25rem;
  border-bottom: 1px solid var(--border);
}
article header h1 {
  margin: 0.35rem 0 0.65rem;
  font-size: 2.02rem;
  line-height: 1.2;
  letter-spacing: -0.02em;
}
article header .dek { font-style: italic; font-size: 1.06rem; }
article h2 { margin: 2.1rem 0 0.75rem; font-size: 1.38rem; line-height: 1.3; }
article h3 { margin: 1.65rem 0 0.55rem; font-size: 1.15rem; line-height: 1.35; }
article p { margin: 0 0 1.15rem; }
article ul, article ol { margin: 0 0 1.25rem; padding-left: 1.45rem; }
article li { margin-bottom: 0.45rem; }
article blockquote {
  margin: 1.4rem 0;
  padding: 0.2rem 0 0.2rem 1.15rem;
  border-left: 3px solid var(--accent);
  color: var(--muted);
  font-style: italic;
}
article blockquote p:last-child { margin-bottom: 0; }
article hr {
  border: 0;
  border-top: 1px solid var(--border);
  margin: 2rem 0;
}
.companion-callout, .backlinks-box {
  margin-top: 2rem;
  padding: 1.1rem 1.25rem;
  border-radius: 8px;
  background: var(--surface);
  border: 1px solid var(--border);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.9rem;
}
.backlinks-box + .backlinks-box, .companion-callout + .backlinks-box {
  margin-top: 0.85rem;
}
.discussions-box {
  margin-top: 1.5rem;
  padding: 1rem 1.2rem;
  border-radius: 10px;
  background: var(--surface);
  border: 1px solid var(--border);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.88rem;
}
.discussions-box strong {
  display: block;
  margin-bottom: 0.45rem;
  color: var(--ink);
}
.discussions-box ul {
  margin: 0;
  padding-left: 1.15rem;
  color: var(--muted);
  line-height: 1.5;
}
.discussions-box li { margin-bottom: 0.35rem; }
.discussions-box code { font-size: 0.82rem; color: var(--ink); }
.discuss-cta {
  margin: 2rem 0 0;
  padding: 1rem 1.2rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem 1.2rem;
}
.discuss-cta-copy { font-size: 0.9rem; color: var(--muted); line-height: 1.45; }
.discuss-cta-copy strong { color: var(--ink); }
.discuss-btn {
  display: inline-block;
  padding: 0.5rem 0.95rem;
  border-radius: 8px;
  background: var(--accent);
  color: #fff !important;
  text-decoration: none !important;
  font-size: 0.86rem;
  font-weight: 600;
  white-space: nowrap;
}
.discuss-btn:hover { opacity: 0.92; }
.discuss-btn.secondary {
  background: transparent;
  color: var(--accent) !important;
  border: 1px solid var(--accent);
}
.discuss-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 1rem;
  margin-top: 1.25rem;
}
.discuss-card {
  padding: 1.15rem 1.25rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}
.discuss-card h2 { margin: 0 0 0.45rem; font-size: 1.05rem; font-family: Georgia, serif; }
.discuss-card p { margin: 0 0 0.85rem; font-size: 0.9rem; color: var(--muted); line-height: 1.5; }
.discuss-actions { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; }
.discuss-copy-btn {
  padding: 0.48rem 0.85rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink);
  font-size: 0.84rem;
  cursor: pointer;
}
.discuss-copy-btn:hover { border-color: var(--accent); color: var(--accent); }
.discuss-picker {
  width: 100%;
  padding: 0.6rem 0.8rem;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg);
  color: var(--ink);
  font-size: 0.95rem;
  margin-top: 0.5rem;
}
.companion-callout strong, .backlinks-box strong {
  display: block;
  margin-bottom: 0.4rem;
  font-size: 0.76rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--muted);
}
.backlinks-box ul {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 0.9rem;
}
.backlinks-box li { margin: 0; }
.provenance-box {
  margin-top: 1.5rem;
  padding-top: 1rem;
  border-top: 1px solid var(--border);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.83rem;
  color: var(--muted);
}
.provenance-box ul { list-style: none; padding: 0; margin: 0.45rem 0 0; }
.provenance-box li { margin-bottom: 0.25rem; }
.pin-banner {
  margin-bottom: 1.25rem;
  padding: 0.65rem 0.95rem;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.86rem;
}
.filter-box {
  width: 100%;
  padding: 0.6rem 0.85rem;
  margin: 0 0 1.25rem;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.95rem;
}
.archive-list { list-style: none; padding: 0; margin: 0; }
.archive-list li {
  padding: 0.85rem 0;
  border-bottom: 1px solid var(--border);
}
.archive-list .title { font-size: 1.12rem; font-weight: 700; text-decoration: none; color: var(--ink); }
.archive-list .title:hover { color: var(--accent); text-decoration: underline; }
.site-footer {
  border-top: 1px solid var(--border);
  padding: 1.4rem 1.25rem 2.4rem;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.83rem;
  color: var(--muted);
}
.site-footer a { color: var(--muted); }
.site-footer a:hover { color: var(--accent); }
.webmentions-box {
  margin-top: 1.5rem;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.9rem;
}
.webmentions-box:empty { display: none; }
.badge-external { background: var(--surface); border: 1px solid var(--border); color: var(--muted); }
.hopper-prompts {
  margin: 1.1rem 0 0;
  padding: 0.9rem 1.1rem;
  border-radius: 8px;
  background: var(--surface);
  border: 1px solid var(--border);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.88rem;
  color: var(--ink);
}
.hopper-prompts strong {
  display: block;
  margin-bottom: 0.35rem;
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--muted);
}
.hopper-prompts ul { margin: 0; padding-left: 1.2rem; }
.hopper-prompts li { margin-bottom: 0.35rem; line-height: 1.45; }
.hopper-prompts li:last-child { margin-bottom: 0; }
.hopper-rss-bar {
  margin-top: 0.7rem;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 0.84rem;
  color: var(--muted);
}
"""


def role_badge_html(role: str, kind: str = "fragment") -> str:
    if kind == "thread":
        return '<span class="badge badge-thread">Thread</span>'
    if role == "bridge":
        return '<span class="badge badge-bridge">Bridge Essay</span>'
    if role == "published":
        return '<span class="badge badge-published">Published</span>'
    if role == "note":
        return '<span class="badge badge-note">Note</span>'
    return '<span class="badge badge-draft">Working Draft</span>'


def page_shell(
    *,
    site: dict,
    page_title: str,
    rel_root: str,
    body_html: str,
    has_split_nav: bool,
    has_notes: bool = False,
    has_hoppers: bool = False,
    extra_head: str = "",
) -> str:
    home_href = rel_root or "./"
    me_links = "".join(
        f'\n  <link rel="me" href="{html.escape(lnk["url"], quote=True)}">'
        for lnk in site.get("author_links", [])
        if lnk.get("url")
    )
    wm = site.get("webmention_endpoint", "").strip()
    wm_link = (
        f'\n  <link rel="webmention" href="{html.escape(wm, quote=True)}">'
        f'\n  <link rel="stylesheet" href="https://webmention.io/assets/webmention-render.css">'
        f'\n  <script src="https://webmention.io/js/webmention-render.js" defer></script>'
    ) if wm else ""
    split_links = ""
    if has_hoppers:
        split_links += f'\n        <a href="{rel_root}h/">Paths</a>'
    if has_notes:
        split_links += f'\n        <a href="{rel_root}notes/">Notes</a>'
    if has_split_nav:
        split_links += f'\n        <a href="{rel_root}drafts/">Drafts</a>\n        <a href="{rel_root}published/">Published</a>'
    ext_nav_links = "".join(
        f'\n        <a href="{html.escape(lnk["url"], quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(lnk["label"])}</a>'
        for lnk in site.get("nav_links", [])
        if lnk.get("url") and lnk.get("label")
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(page_title)}</title>
  <link rel="stylesheet" href="{rel_root}style.css">
  <link rel="alternate" type="application/rss+xml" title="{html.escape(site['title'])} (RSS)" href="{rel_root}feed.xml">
  <link rel="blyg-manifest" href="{rel_root}blyg.json">{me_links}{wm_link}
  <script src="{rel_root}preview.js" defer></script>
{extra_head}</head>
<body>
  <header class="site-header">
    <div class="site-header-inner">
      <div class="site-header-top">
        <a class="site-brand" href="{home_href}">{html.escape(site['title'])}</a>
        <nav class="site-nav" aria-label="Primary">
          <a href="{home_href}">Start Here</a>{split_links}
          <a href="{rel_root}archive/">Archive</a>
        </nav>
      </div>
      <nav class="site-nav-meta" aria-label="Feeds and links">
        <a href="{rel_root}feed.xml">RSS</a>
        <a href="{rel_root}blyg.json">blyg.json</a>{ext_nav_links}
      </nav>
    </div>
  </header>
  <main>
{body_html}
  </main>
  <footer class="site-footer">
    Published by {html.escape(site['author_name'])} ·
    Blygger protocol {html.escape(site['protocol_version'])} (static) ·
    <a href="{rel_root}feed.xml">feed.xml</a> ·
    <a href="{rel_root}blyg.json">blyg.json</a> ·
    <a href="{rel_root}items/index.json">items/index.json</a>
  </footer>
</body>
</html>
"""


FILTER_SCRIPT = """<script>
const box = document.getElementById('filter-input');
if (box) {
  box.addEventListener('input', () => {
    const q = box.value.trim().toLowerCase();
    for (const li of document.querySelectorAll('.archive-list li')) {
      li.style.display = li.textContent.toLowerCase().includes(q) ? '' : 'none';
    }
  });
}
</script>"""

PREVIEW_JS = """// Zero-fetch desktop/keyboard hover preview cards for internal workbench links.
// Inspired by Ivo Velitchkov's blygoth preview.js; touch taps follow links normally.
(() => {
  const SEL = "a[data-preview-title]";
  const ID = "xref-preview";
  const EDGE = 10;
  let active = null;
  let box = null;
  let hideTimer = 0;

  function hide() {
    clearTimeout(hideTimer);
    if (box) box.remove();
    if (active) active.removeAttribute("aria-describedby");
    active = null;
    box = null;
  }

  function hideSoon() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(hide, 180);
  }

  function makeLine(cls, text) {
    const el = document.createElement("span");
    el.className = cls;
    el.textContent = text;
    return el;
  }

  function show(target, x, y) {
    clearTimeout(hideTimer);
    if (active === target) return;
    hide();
    active = target;
    box = document.createElement("div");
    box.id = ID;
    box.className = "xref-preview";
    box.setAttribute("role", "tooltip");
    box.append(makeLine("xref-preview-title", target.dataset.previewTitle || ""));
    if (target.dataset.previewDek) {
      box.append(makeLine("xref-preview-dek", target.dataset.previewDek));
    }
    if (target.dataset.previewMeta) {
      box.append(makeLine("xref-preview-meta", target.dataset.previewMeta));
    }
    document.body.append(box);
    target.setAttribute("aria-describedby", ID);

    const rects = [...target.getClientRects()];
    const at = rects.find((r) => y >= r.top && y <= r.bottom && x >= r.left && x <= r.right) || rects[0] || target.getBoundingClientRect();
    const bw = box.offsetWidth;
    const bh = box.offsetHeight;
    const vw = document.documentElement.clientWidth;
    const left = Math.max(EDGE, Math.min(at.left, vw - bw - EDGE));
    const below = at.bottom + EDGE + bh <= window.innerHeight || at.top < bh + EDGE;
    box.style.left = `${left + window.scrollX}px`;
    box.style.top = `${(below ? at.bottom + EDGE : at.top - bh - EDGE) + window.scrollY}px`;
  }

  const isMouse = (e) => e.pointerType !== "touch";
  document.addEventListener("pointerover", (e) => {
    if (!isMouse(e)) return;
    const t = e.target && e.target.closest ? e.target.closest(SEL) : null;
    if (t) show(t, e.clientX, e.clientY);
    else if (box && box.contains(e.target)) clearTimeout(hideTimer);
  });
  document.addEventListener("pointerout", (e) => {
    if (box && isMouse(e) && ((active && active.contains(e.target)) || box.contains(e.target))) {
      hideSoon();
    }
  });
  document.addEventListener("focusin", (e) => {
    if (e.target && e.target.matches && e.target.matches(SEL) && e.target.matches(":focus-visible")) {
      const r = e.target.getBoundingClientRect();
      show(e.target, r.left, r.bottom);
    }
  });
  document.addEventListener("focusout", (e) => {
    if (active && e.target === active) hide();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && box) hide();
  });
})();
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--manifest", default="blyg_manifest.json")
    ap.add_argument("--hoppers", default="hoppers.json", help="Optional declarative hoppers.json for public /h/{slug}/ curation pages & feeds")
    ap.add_argument("--versions-dir", default="versions", help="Directory holding immutable frozen version snapshots (default: versions/ under --root)")
    ap.add_argument("--snapshot-versions", action="store_true", help="Freeze current item version into versions/<id>/v{ver}.json if not already archived")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "dist_blyg"))
    ap.add_argument("--origin", default=None)
    ap.add_argument("--new-id", action="store_true", help="Print a fresh 26-char Crockford base32 Blygger ID and exit")
    args = ap.parse_args()
    if args.new_id:
        print(generate_blyg_id())
        return

    root = Path(args.root)
    out = Path(args.out)
    cfg = json.loads((root / args.manifest).read_text(encoding="utf-8"))
    site = dict(cfg["site"])
    canonical_origin = site["origin"].rstrip("/")
    if args.origin:
        site["origin"] = args.origin if args.origin.endswith("/") else args.origin + "/"
    origin = site["origin"]
    self_origins = tuple(dict.fromkeys([canonical_origin, origin.rstrip("/")]))

    parsed_items: list[dict] = []
    by_id: dict[str, dict] = {}
    by_ref: dict[str, dict] = {}
    for entry in cfg["items"]:
        raw = (root / entry["source"]).read_text(encoding="utf-8")
        rec = {**entry, **parse_essay(raw)}
        rec["kind"] = "thread" if rec.get("kind") == "thread" else "fragment"
        rec["slug"] = (rec.get("slug") or rec["id"]).strip()
        assert BLYG_ID_RE.fullmatch(rec["id"]), (
            f"Item {rec['id']!r} ({rec['source']}) violates Blygger 0.4 §5.1: "
            "id MUST be 128 random bits encoded as 26 lowercase Crockford base32 chars (first char 0-7). "
            "Put readable URL names in 'slug'."
        )
        parsed_items.append(rec)
        by_id[rec["id"]] = rec
        by_ref[rec["id"]] = rec
        by_ref[rec["slug"]] = rec

    # Build global title lookup map (full + short titles before ':')
    global_title_map: dict[str, tuple[str, str]] = {}
    for it in parsed_items:
        nt = norm_title(it["title"])
        global_title_map[nt] = (it["id"], it["title"])
        if ":" in it["title"]:
            short = norm_title(it["title"].split(":", 1)[0])
            if len(short) >= 10 and short not in global_title_map:
                global_title_map[short] = (it["id"], it["title"])

    def title_map_without(self_id: str) -> dict[str, tuple[str, str]]:
        return {k: v for k, v in global_title_map.items() if v[0] != self_id}

    # Pass 1: render bodies & collect outgoing links to compute backlinks
    backlinks: dict[str, list[dict]] = defaultdict(list)
    total_xrefs = 0
    for it in parsed_items:
        tmap = title_map_without(it["id"])
        linked: set[str] = set()
        transcluded: list[str] = []
        it["html_live"] = md_to_html(it["content_body"], tmap, "../../", linked, self_origins, by_ref, True, transcluded, {it["id"]})
        it["html_pin"] = md_to_html(it["content_body"], tmap, "../../../", None, self_origins, by_ref, True, None, {it["id"]})
        it["html_abs"] = md_to_html(it["content_body"], tmap, origin, None, self_origins, by_ref, False, None, {it["id"]})
        it["content_hash"] = "sha256:" + hashlib.sha256(it["content_md"].encode("utf-8")).hexdigest()
        valid_links = sorted(tid for tid in linked if tid in by_id)
        it["linked_ids"] = valid_links
        it["transcluded_ids"] = [tid for tid in transcluded if tid in by_id]
        total_xrefs += len(valid_links)
        for tid in valid_links:
            backlinks[tid].append(it)

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    (out / "style.css").write_text(STYLE_CSS, encoding="utf-8")
    (out / "preview.js").write_text(PREVIEW_JS, encoding="utf-8")

    latest_updated = max(it["updated"] for it in parsed_items)
    essay_latest = max((it["updated"] for it in parsed_items if it["role"] != "note"), default=latest_updated)
    has_split_nav = len(parsed_items) > 12
    notes_list = [it for it in parsed_items if it["role"] == "note"]
    has_notes = len(notes_list) > 0
    card_threshold = int(site.get("feed_card_word_threshold", 350))

    # Optional declarative hoppers (Blygger 0.4 §6.1 & §13.5, Decision #86)
    # Private hoppers (public != true) stay completely local and emit no files or manifest entries.
    public_hoppers: list[dict] = []
    hoppers_path = root / args.hoppers
    if hoppers_path.exists():
        h_cfg = json.loads(hoppers_path.read_text(encoding="utf-8"))
        for h in h_cfg.get("hoppers", []):
            if h.get("public") is not True:
                continue
            slug = str(h.get("slug") or "").strip().lower()
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
                continue
            resolved_members: list[dict] = []
            for raw_m in h.get("items", []):
                if isinstance(raw_m, str):
                    raw_m = {"id": raw_m}
                if raw_m.get("id") and raw_m["id"] in by_ref:
                    own_it = by_ref[raw_m["id"]]
                    resolved_members.append({
                        "is_own": True,
                        "item": own_it,
                        "added_at": raw_m.get("added_at") or own_it["updated"],
                        "note": (raw_m.get("note") or "").strip(),
                    })
                elif raw_m.get("url") and str(raw_m["url"]).startswith(("http://", "https://")):
                    u = str(raw_m["url"]).strip()
                    sp = urllib.parse.urlsplit(u)
                    ext_origin = f"{sp.scheme}://{sp.netloc}/"
                    resolved_members.append({
                        "is_own": False,
                        "url": u,
                        "origin": ext_origin,
                        "title": (raw_m.get("title") or u).strip(),
                        "author": (raw_m.get("author") or "").strip(),
                        "source_title": (raw_m.get("source_title") or sp.netloc).strip(),
                        "source_url": (raw_m.get("source_url") or ext_origin).strip(),
                        "excerpt": (raw_m.get("excerpt") or "").strip(),
                        "added_at": raw_m.get("added_at") or essay_latest,
                        "note": (raw_m.get("note") or "").strip(),
                    })
            if resolved_members:
                public_hoppers.append({
                    "slug": slug,
                    "title": (h.get("title") or slug).strip(),
                    "short_title": (h.get("short_title") or h.get("title") or slug).strip(),
                    "description": (h.get("description") or "").strip(),
                    "prompts": [str(p).strip() for p in (h.get("prompts") or []) if str(p).strip()],
                    "notebook": (h.get("notebook") or "drafts").strip(),
                    "members": resolved_members,
                })
    has_hoppers = len(public_hoppers) > 0

    def make_essay_card(it: dict) -> tuple[str, str]:
        """Build a concise, Thicket-friendly summary card (Markdown + HTML) linking to the full essay page."""
        item_url = f"{origin}{item_rel_page(it)}"
        if it["role"] == "note" or it["kind"] == "thread" or it["words"] <= card_threshold:
            return it["content_md"], it["html_abs"]

        # Extract opening 1-2 real body prose paragraphs from content_md (after the header/dek --- divider)
        md_body = it["content_md"]
        if "\n---\n" in md_body:
            md_body = md_body.split("\n---\n", 1)[1]
        md_body = re.split(r"\n(?:##\s+|---\s*\n)", md_body, maxsplit=1)[0]
        raw_paras = [p.strip() for p in re.split(r"\n\s*\n", md_body.strip()) if p.strip()]
        dek_norm = it["dek"].strip()
        chosen_md: list[str] = []
        wc = 0
        for p in raw_paras:
            if p.startswith(("#", "---", "|", ">", "- ", "* ")):
                continue
            if p.startswith("*") and p.endswith("*") and p.count("*") == 2:
                continue
            plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", p)
            plain = re.sub(r"[*_`]", "", plain).strip()
            if plain == dek_norm or len(plain.split()) < 8:
                continue
            chosen_md.append(p)
            wc += len(plain.split())
            if len(chosen_md) >= 2 or wc >= 115:
                break

        md_parts: list[str] = [f"# {it['title']}"]
        if it["dek"]:
            md_parts.append(f"*{it['dek']}*")
        md_parts.extend(chosen_md)
        md_parts.append(f"**[Read the full essay ({it['read_min']} min read · {it['words']:,} words) →]({item_url})**")
        card_md = "\n\n".join(md_parts)

        # Matching crisp HTML card
        html_parts: list[str] = []
        if it["dek"]:
            html_parts.append(f"<p><em>{html.escape(it['dek'])}</em></p>")
        pre_h2 = re.split(r"<h2\b", it["html_abs"], maxsplit=1)[0]
        h_paras = re.findall(r"<p\b[^>]*>.*?</p>", pre_h2, flags=re.S)
        hwc = 0
        h_count = 0
        for p_html in h_paras:
            plain = re.sub(r"<[^>]+>", " ", p_html).strip()
            if len(plain.split()) < 8:
                continue
            html_parts.append(p_html)
            hwc += len(plain.split())
            h_count += 1
            if h_count >= 2 or hwc >= 115:
                break
        html_parts.append(
            f'<p><strong><a href="{html.escape(item_url, quote=True)}">'
            f"Read the full essay ({it['read_min']} min read · {it['words']:,} words) →</a></strong></p>"
        )
        card_html = "\n".join(html_parts)
        return card_md, card_html

    # Pass 2: write JSON & HTML per item (with backlinks!)
    vstore = Path(args.versions_dir) if Path(args.versions_dir).is_absolute() else (root / args.versions_dir)
    snapshot_versions = bool(args.snapshot_versions)
    has_discuss = bool(site.get("discuss"))
    (out / "items").mkdir(parents=True, exist_ok=True)
    for it in parsed_items:
        item_id = it["id"]
        ver = int(it["version"])
        author_obj = {"name": site["author_name"], "url": origin}

        card_md, card_html = make_essay_card(it)
        card_hash = "sha256:" + hashlib.sha256(card_md.encode("utf-8")).hexdigest()
        it["card_md"] = card_md
        it["card_html"] = card_html
        it["card_hash"] = card_hash

        links_list = [{"id": tid} for tid in it["linked_ids"]]
        trans_list = [{"id": tid} for tid in it["transcluded_ids"]]
        rel_page = item_rel_page(it)
        kind = it["kind"]

        # Load any frozen prior immutable snapshots (v1..v{ver-1}) from versions/<id>/v*.json
        archived_snaps: list[dict] = []
        snap_dir = vstore / item_id
        if snap_dir.is_dir():
            for sp in sorted(snap_dir.glob("v*.json")):
                m_v = re.match(r"^v(\d+)\.json$", sp.name)
                if not m_v:
                    continue
                sv = int(m_v.group(1))
                if sv < ver:
                    try:
                        archived_snaps.append(json.loads(sp.read_text(encoding="utf-8")))
                    except Exception:
                        pass
        archived_snaps.sort(key=lambda x: int(x.get("version", 0)), reverse=True)

        changelog = [{"version": ver, "at": it["updated"], "note": it["note"], "pinned": True}]
        for snap in archived_snaps:
            changelog.append({
                "version": int(snap.get("version", 1)),
                "at": snap.get("at") or it["created"],
                "note": snap.get("note") or f"Version {snap.get('version', 1)}",
                "pinned": True,
            })

        item_json = {
            "blyg": site["protocol_version"],
            "id": item_id,
            "kind": kind,
            "origin": origin,
            "page": rel_page,
            "author": author_obj,
            "created": it["created"],
            "updated": it["updated"],
            "version": ver,
            "content_md": card_md,
            "content_html": card_html,
            "content_hash": card_hash,
            "media": [],
            **({"links": links_list} if links_list else {}),
            **({"transclusions": trans_list} if trans_list else {}),
            "changelog": changelog,
        }
        pinned_json = {
            "blyg": site["protocol_version"],
            "id": item_id,
            "kind": kind,
            "version": ver,
            "at": it["updated"],
            "note": it["note"],
            "pinned": True,
            "origin": origin,
            "author": author_obj,
            "content_md": card_md,
            "content_html": card_html,
            "content_hash": card_hash,
            **({"links": links_list} if links_list else {}),
            **({"transclusions": trans_list} if trans_list else {}),
        }
        if snapshot_versions:
            snap_dir.mkdir(parents=True, exist_ok=True)
            cur_snap_path = snap_dir / f"v{ver}.json"
            if not cur_snap_path.exists():
                snap_payload = dict(pinned_json)
                snap_payload["_archive"] = {
                    "title": it["title"],
                    "dek": it["dek"],
                    "date_str": it["date_str"],
                    "words": it["words"],
                    "read_min": it["read_min"],
                    "html_pin": it["html_pin"],
                }
                cur_snap_path.write_text(json.dumps(snap_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        (out / "items" / f"{item_id}.json").write_text(
            json.dumps(item_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (out / "items" / item_id).mkdir(parents=True, exist_ok=True)
        (out / "items" / item_id / f"v{ver}.json").write_text(
            json.dumps(pinned_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        for snap in archived_snaps:
            sv = int(snap.get("version", 1))
            pub_snap = {k: v for k, v in snap.items() if k != "_archive"}
            pub_snap["origin"] = origin
            pub_snap["author"] = author_obj
            (out / "items" / item_id / f"v{sv}.json").write_text(
                json.dumps(pub_snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

        pair = by_ref.get(it.get("pair_id", ""))
        outs = sorted((by_id[tid] for tid in it["linked_ids"] if tid in by_id), key=lambda x: x["title"].lower())
        bls = sorted(backlinks.get(item_id, []), key=lambda x: x["title"].lower())
        dek_html = f'<p class="dek">{html.escape(it["dek"])}</p>' if it["dek"] else ""

        def build_article(rel_root: str, is_pin: bool) -> str:
            pin_banner = (
                f'<div class="pin-banner">Pinned immutable snapshot <strong>v{ver}</strong> ({html.escape(it["updated"][:10])}). <a href="../">View live item</a></div>'
                if is_pin
                else ""
            )
            pair_block = ""
            if pair:
                pair_block = f"""
      <aside class="companion-callout">
        <strong>{html.escape(it.get('pair_label', 'Paired piece'))}</strong>
        <a class="xref" href="{rel_root}{item_rel_page(pair)}"{preview_attrs_for(pair['id'], by_id)}>{html.escape(pair['title'])}</a> — {html.escape(pair['dek'])}
      </aside>"""
            out_block = ""
            if outs:
                out_lis = "".join(
                    f'<li><a class="xref" href="{rel_root}{item_rel_page(o)}"{preview_attrs_for(o["id"], by_id)}>{html.escape(o["title"])}</a></li>'
                    for o in outs
                )
                out_block = f"""
      <aside class="backlinks-box" aria-label="References in this essay">
        <strong>References in this essay ({len(outs)})</strong>
        <ul>{out_lis}</ul>
      </aside>"""
            bl_block = ""
            if bls:
                bl_lis = "".join(
                    f'<li><a class="xref" href="{rel_root}{item_rel_page(b)}"{preview_attrs_for(b["id"], by_id)}>{html.escape(b["title"])}</a></li>'
                    for b in bls
                )
                bl_block = f"""
      <aside class="backlinks-box" aria-label="Referenced by">
        <strong>Referenced by ({len(bls)})</strong>
        <ul>{bl_lis}</ul>
      </aside>"""
            rec_discussions = sorted(
                [d for d in (it.get("discussions") or []) if isinstance(d, dict) and (d.get("url") or d.get("note"))],
                key=lambda d: str(d.get("date") or ""),
                reverse=True,
            )
            discussions_box = ""
            if not is_pin and rec_discussions:
                d_lis = []
                for d in rec_discussions:
                    d_date = html.escape(str(d.get("date") or "undated"))
                    d_plat = html.escape(str(d.get("platform") or "Discussion"))
                    d_note = html.escape(str(d.get("note") or ""))
                    d_url = str(d.get("url") or "").strip()
                    plat_part = (
                        f'<a class="ext" href="{html.escape(d_url, quote=True)}" target="_blank" rel="noopener noreferrer">{d_plat}</a>'
                        if d_url
                        else f"<span>{d_plat}</span>"
                    )
                    note_part = f" — {d_note}" if d_note else ""
                    d_lis.append(f"          <li><code>{d_date}</code> · {plat_part}{note_part}</li>")
                d_lis_html = "\n".join(d_lis)
                discussions_box = f"""
      <section class="discussions-box" aria-label="Recorded discussions">
        <strong>Recorded discussions ({len(rec_discussions)})</strong>
        <ul>
{d_lis_html}
        </ul>
      </section>"""

            discuss_block = ""
            if not is_pin and has_discuss:
                d_href = f"{rel_root}discuss/?item={urllib.parse.quote(it['slug'])}"
                plats = list(dict.fromkeys(str(d.get("platform") or "").strip() for d in rec_discussions if d.get("platform")))
                plat_hint = f" ({', '.join(plats)})" if plats else ""
                if it["role"] == "draft":
                    copy_txt = (
                        f"<strong>Working draft</strong> · {len(rec_discussions)} recorded discussion{'s' if len(rec_discussions) != 1 else ''}{html.escape(plat_hint)} — add a reaction, edge case, or question."
                        if rec_discussions
                        else "<strong>Working draft</strong> — Have a reaction, edge case, or question on this piece?"
                    )
                    discuss_block = f"""
      <aside class="discuss-cta" aria-label="Discuss this draft">
        <div class="discuss-cta-copy">{copy_txt}</div>
        <a class="discuss-btn" href="{d_href}">Express interest or discuss &#8594;</a>
      </aside>"""
                else:
                    copy_txt = (
                        f"<strong>{len(rec_discussions)} recorded discussion{'s' if len(rec_discussions) != 1 else ''}{html.escape(plat_hint)}</strong> — view the dated threads or add a reply."
                        if rec_discussions
                        else "Have a reaction, counterexample, or follow-up to share?"
                    )
                    discuss_block = f"""
      <aside class="discuss-cta" aria-label="Discuss this piece">
        <div class="discuss-cta-copy">{copy_txt}</div>
        <a class="discuss-btn secondary" href="{d_href}">Discuss or reply &#8594;</a>
      </aside>"""
            wm_block = ""
            if not is_pin and site.get("webmention_endpoint", "").strip():
                wm_target = f"{origin}{rel_page}"
                wm_block = f"""
      <section class="webmentions-box" aria-label="Webmentions and external transclusions">
        <div data-webmention-target="{html.escape(wm_target, quote=True)}"></div>
      </section>"""
            ver_lis = "".join(
                f'          <li><code>v{int(ch["version"])}</code> ({html.escape(str(ch["at"])[:10])}) — {html.escape(str(ch["note"]))} (<a href="{rel_root}{rel_page}v{int(ch["version"])}/">pinned HTML</a> · <a href="{rel_root}items/{item_id}/v{int(ch["version"])}.json">pinned JSON</a>)</li>\n'
                for ch in changelog
            )
            prov = f"""
      <section class="provenance-box" aria-label="Version history and protocol links">
        <div><strong>Version {ver}</strong> · Updated {html.escape(it['updated'][:10])} · {it['words']:,} words ({it['read_min']} min read)</div>
        <ul>
{ver_lis}          <li>Protocol item document: <a href="{rel_root}items/{item_id}.json">items/{item_id}.json</a> · Hash: <code>{it['content_hash'][:23]}…</code></li>
        </ul>
      </section>"""
            return f"""    {pin_banner}
    <article>
      <header>
        <div class="badge-row">{role_badge_html(it['role'], kind)} <span>{html.escape(it['date_str'] or it['updated'][:10])}</span> · <span>{it['read_min']} min read</span> · <span>v{ver}</span></div>
        <h1>{html.escape(it['title'])}</h1>
        {dek_html}
      </header>
      {it['html_pin'] if is_pin else it['html_live']}
      {pair_block}
      {out_block}
      {bl_block}
      {discussions_box}
      {discuss_block}
      {wm_block}
      {prov}
    </article>"""

        item_abs_url = f"{origin}{rel_page}"
        json_ld_obj: dict = {
            "@context": {
                "@vocab": "https://schema.org/",
                "dcterms": "http://purl.org/dc/terms/",
                "url": {"@type": "@id"},
            },
            "@id": item_abs_url,
            "@type": "Article",
            "headline": it["title"],
            "url": item_abs_url,
            "datePublished": it["created"][:10],
            "dateModified": it["updated"][:10],
            "wordCount": it["words"],
            "author": {"@type": "Person", "name": site["author_name"], "url": origin},
            "isPartOf": {"@id": origin},
        }
        if it["dek"]:
            json_ld_obj["description"] = it["dek"]
        if it["linked_ids"]:
            json_ld_obj["dcterms:references"] = [{"@id": f"{origin}{item_rel_page(by_id[tid])}"} for tid in it["linked_ids"]]
        json_ld_str = json.dumps(json_ld_obj, ensure_ascii=False).replace("</", "<\\/")

        f_dir = out / item_page_dir(it) / it["slug"]
        f_dir.mkdir(parents=True, exist_ok=True)
        (f_dir / "index.html").write_text(
            page_shell(
                site=site,
                page_title=f"{it['title']} — {site['title']}",
                rel_root="../../",
                body_html=build_article("../../", is_pin=False),
                has_split_nav=has_split_nav,
                has_notes=has_notes,
                has_hoppers=has_hoppers,
                extra_head=(
                    f'  <link rel="canonical" href="{html.escape(item_abs_url, quote=True)}">\n'
                    f'  <link rel="alternate" type="application/json" href="../../items/{item_id}.json">\n'
                    f'  <script type="application/ld+json">{json_ld_str}</script>\n'
                ),
            ),
            encoding="utf-8",
        )
        v_dir = f_dir / f"v{ver}"
        v_dir.mkdir(parents=True, exist_ok=True)
        (v_dir / "index.html").write_text(
            page_shell(
                site=site,
                page_title=f"{it['title']} (v{ver}) — {site['title']}",
                rel_root="../../../",
                body_html=build_article("../../../", is_pin=True),
                has_split_nav=has_split_nav,
                has_notes=has_notes,
                has_hoppers=has_hoppers,
                extra_head=f'  <link rel="alternate" type="application/json" href="../../../items/{item_id}/v{ver}.json">\n',
            ),
            encoding="utf-8",
        )
        for snap in archived_snaps:
            sv = int(snap.get("version", 1))
            arc = snap.get("_archive") or {}
            s_title = arc.get("title") or it["title"]
            s_dek = arc.get("dek") or ""
            s_date = arc.get("date_str") or str(snap.get("at") or "")[:10]
            s_words = int(arc.get("words") or it["words"])
            s_read = int(arc.get("read_min") or it["read_min"])
            s_body = arc.get("html_pin") or snap.get("content_html") or ""
            s_dek_html = f'<p class="dek">{html.escape(s_dek)}</p>' if s_dek else ""
            snap_html = f"""    <div class="pin-banner">Pinned immutable snapshot <strong>v{sv}</strong> ({html.escape(str(snap.get('at') or '')[:10])}). <a href="../">View live item (v{ver})</a></div>
    <article>
      <header>
        <div class="badge-row">{role_badge_html(it['role'], kind)} <span>{html.escape(s_date)}</span> · <span>{s_read} min read</span> · <span>v{sv}</span></div>
        <h1>{html.escape(s_title)}</h1>
        {s_dek_html}
      </header>
      {s_body}
      <section class="provenance-box" aria-label="Pinned snapshot provenance">
        <div><strong>Archived Snapshot v{sv}</strong> · {html.escape(str(snap.get('at') or '')[:10])} · {s_words:,} words</div>
        <ul>
          <li>{html.escape(str(snap.get('note') or f'Version {sv}'))} · <a href="../">Current live version (v{ver})</a> · <a href="../../../items/{item_id}/v{sv}.json">pinned JSON</a></li>
        </ul>
      </section>
    </article>"""
            sv_dir = f_dir / f"v{sv}"
            sv_dir.mkdir(parents=True, exist_ok=True)
            (sv_dir / "index.html").write_text(
                page_shell(
                    site=site,
                    page_title=f"{s_title} (v{sv}) — {site['title']}",
                    rel_root="../../../",
                    body_html=snap_html,
                    has_split_nav=has_split_nav,
                    has_notes=has_notes,
                    has_hoppers=has_hoppers,
                    extra_head=f'  <link rel="alternate" type="application/json" href="../../../items/{item_id}/v{sv}.json">\n',
                ),
                encoding="utf-8",
            )

    # blyg.json
    manifest_json = {
        "blyg": site["protocol_version"],
        "level": site["protocol_level"],
        "generator": site["generator"],
        "generator_url": site["generator_url"],
        "site": origin,
        "title": site["title"],
        "author": {
            "name": site["author_name"],
            "bio": site["author_bio"],
            "links": site["author_links"],
        },
        "feed": "feed.xml",
        "items": "items/index.json",
        "updated": essay_latest,
        **({"webmention": site["webmention_endpoint"].strip()} if site.get("webmention_endpoint", "").strip() else {}),
        **(
            {
                "hoppers": [
                    {
                        "title": h["title"],
                        "page": f"h/{h['slug']}/",
                        "feed": f"h/{h['slug']}/feed.xml",
                    }
                    for h in public_hoppers
                ]
            }
            if public_hoppers
            else {}
        ),
    }
    (out / "blyg.json").write_text(json.dumps(manifest_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Separate main essay-summary stream from standalone short notes
    sorted_items = sorted(parsed_items, key=lambda x: x["updated"], reverse=True)
    essay_feed_items = [it for it in sorted_items if it["role"] != "note"]
    note_feed_items = [it for it in sorted_items if it["role"] == "note"]
    essay_latest = max((it["updated"] for it in essay_feed_items), default=latest_updated)

    # items/index.json (essay summary cards only — short notes live separately at /notes/feed.xml)
    archive_index = {
        "updated": essay_latest,
        "items": [
            {
                "id": it["id"],
                "kind": it["kind"],
                "created": it["created"],
                "updated": it["updated"],
                "version": int(it["version"]),
            }
            for it in essay_feed_items
        ],
    }
    (out / "items" / "index.json").write_text(
        json.dumps(archive_index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    def build_rss_xml(feed_rows: list[dict], feed_title: str, self_href: str, feed_desc: str, last_ts: str) -> str:
        rss_items: list[str] = []
        for it in feed_rows[:FEED_WINDOW]:
            item_id = it["id"]
            ver = int(it["version"])
            rss_items.append(
                f"""    <item>
      <guid isPermaLink="false">blyg:{item_id}:v{ver}</guid>
      <link>{origin}{item_rel_page(it)}</link>
      <title>{escape_xml(it['title'])}</title>
      <description>{cdata(it['card_html'])}</description>
      <pubDate>{rfc822(it['updated'])}</pubDate>
      <dc:creator>{escape_xml(site['author_name'])}</dc:creator>
      <blyg:id>{item_id}</blyg:id>
      <blyg:kind>{it['kind']}</blyg:kind>
      <blyg:version>{ver}</blyg:version>
      <blyg:created>{it['created']}</blyg:created>
      <blyg:item>{origin}items/{item_id}.json</blyg:item>
    </item>"""
            )
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:blyg="{NS_BLYG}" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>{escape_xml(feed_title)}</title>
    <link>{origin}</link>
    <description>{escape_xml(feed_desc)}</description>
    <atom:link href="{escape_xml(self_href)}" rel="self" type="application/rss+xml" />
    <lastBuildDate>{rfc822(last_ts)}</lastBuildDate>
    <blyg:level>{site['protocol_level']}</blyg:level>
    <blyg:manifest>{origin}blyg.json</blyg:manifest>
{chr(10).join(rss_items)}
  </channel>
</rss>
"""

    # Main feed.xml: essay summary cards only (concise, scannable in Blygger Studio & RSS readers)
    feed_xml = build_rss_xml(
        essay_feed_items,
        site["title"],
        origin + "feed.xml",
        site["author_bio"],
        essay_latest,
    )
    (out / "feed.xml").write_text(feed_xml, encoding="utf-8")

    # Separate notes/feed.xml for standalone short notes (never pollutes main essay feed)
    if note_feed_items:
        (out / "notes").mkdir(parents=True, exist_ok=True)
        notes_latest = max(it["updated"] for it in note_feed_items)
        notes_feed_xml = build_rss_xml(
            note_feed_items,
            f"{site['title']} — Notes",
            origin + "notes/feed.xml",
            "Short workbench notes and dispatches, kept separate from the main essay summary feed.",
            notes_latest,
        )
        (out / "notes" / "feed.xml").write_text(notes_feed_xml, encoding="utf-8")

    # Home page: Start Here (featured Bridge + Companion pairs + full collection doorway cards)
    bridges = [it for it in parsed_items if it["role"] == "bridge"]
    featured_bridges = [it for it in bridges if it.get("featured")] or bridges[:3]
    drafts_list = [it for it in parsed_items if it["role"] in ("draft", "companion")]
    pub_list = [it for it in parsed_items if it["role"] in ("published", "bridge")]

    pair_blocks: list[str] = []
    for b in featured_bridges:
        c = by_ref.get(b.get("pair_id", ""))
        c_html = ""
        if c:
            c_html = f"""
      <div class="pair-card">
        <div class="badge-row">{role_badge_html(c['role'], c['kind'])} <span>{c['words']:,} words · {c['read_min']} min read</span> · <span>v{c['version']}</span></div>
        <h2><a href="{item_rel_page(c)}">{html.escape(c['title'])}</a></h2>
        <p class="dek">{html.escape(c['dek'])}</p>
      </div>"""
        pair_blocks.append(
            f"""    <section class="pair-group">
      <div class="pair-card">
        <div class="badge-row">{role_badge_html(b['role'], b['kind'])} <span>{b['words']:,} words · {b['read_min']} min read</span> · <span>v{b['version']}</span></div>
        <h2><a href="{item_rel_page(b)}">{html.escape(b['title'])}</a></h2>
        <p class="dek">{html.escape(b['dek'])}</p>
      </div>{c_html}
    </section>"""
        )

    browse_cards = ""
    if has_split_nav:
        browse_cards = f"""
    <div class="section-label">Browse the Full Library ({len(parsed_items)} Essays)</div>
    <div class="grid-2">
      <a class="nav-card" href="drafts/">
        <h3>Working Drafts ({len(drafts_list)})</h3>
        <p>The active collection — room-scale essays on cost, candor, remedies, craft, and lived faith, cross-linked throughout.</p>
      </a>
      <a class="nav-card" href="published/">
        <h3>Published Archive ({len(pub_list)})</h3>
        <p>Modernized archive essays from 2025–2026, including {len(bridges)} bridge essays connecting the archive to the working drafts.</p>
      </a>
    </div>"""
        if has_notes:
            latest_n = sorted(notes_list, key=lambda x: x["updated"], reverse=True)[0]
            browse_cards = f"""
    <div class="section-label">Workbench Notes ({len(notes_list)}) — Short Thicket Dispatches</div>
    <section class="pair-group">
      <div class="pair-card">
        <div class="badge-row">{role_badge_html('note', latest_n['kind'])} <span>{html.escape(latest_n['date_str'] or latest_n['updated'][:10])}</span> · <span>{latest_n['words']:,} words</span> · <a href="notes/">All notes ({len(notes_list)}) →</a></div>
        <h2><a href="{item_rel_page(latest_n)}">{html.escape(latest_n['title'])}</a></h2>
        <p class="dek">{html.escape(latest_n['dek'])}</p>
      </div>
    </section>""" + browse_cards

    if has_hoppers:
        path_cards = []
        for h in public_hoppers:
            cnt = len(h["members"])
            path_cards.append(
                f"""      <a class="nav-card" href="h/{h['slug']}/">
        <h3>{html.escape(h['short_title'])} ({cnt})</h3>
        <p>{html.escape(h['description'][:155] + ('…' if len(h['description']) > 155 else ''))}</p>
      </a>"""
            )
        browse_cards = (
            f"""
    <div class="section-label">Reading Paths ({len(public_hoppers)}) — Topic Hoppers · <a href="h/">All paths &amp; topic feeds →</a></div>
    <div class="grid-2">
{chr(10).join(path_cards)}
    </div>"""
            + browse_cards
        )

    nb_drafts = site.get("notebooklm_drafts_url", "").strip()
    nb_pub = site.get("notebooklm_published_url", "").strip()
    home_nb_p = ""
    if nb_drafts and nb_pub:
        home_nb_p = (
            f'\n      <p>Prefer to ask a plain question across the collection before reading full essays? '
            f'Explore the synced Google NotebookLM notebooks for the '
            f'<a href="{html.escape(nb_drafts, quote=True)}" target="_blank" rel="noopener">Working Drafts</a> '
            f'or the '
            f'<a href="{html.escape(nb_pub, quote=True)}" target="_blank" rel="noopener">Published Collection</a>.</p>'
        )

    home_intro_raw = site.get("home_intro_html", "").strip()
    home_intro_p = f'\n      <p>{home_intro_raw}</p>' if home_intro_raw else ""

    home_body = f"""    <section class="hero">
      <h1>Start Here</h1>
      <p>{html.escape(site['subtitle'])}</p>{home_intro_p}
      <p>Three published bridge essays paired with three newer companion drafts make the cleanest way in. Every mention of another essay links directly to it, with backlinks and pinned snapshots underneath.</p>{home_nb_p}
    </section>
    <div class="section-label">Three Entry Pairs</div>
{chr(10).join(pair_blocks)}{browse_cards}"""

    (out / "index.html").write_text(
        page_shell(site=site, page_title=site["title"], rel_root="", body_html=home_body, has_split_nav=has_split_nav, has_notes=has_notes, has_hoppers=has_hoppers),
        encoding="utf-8",
    )

    def render_listing_items(rows_data: list[dict]) -> str:
        rows_html: list[str] = []
        for it in rows_data:
            bl_cnt = len(backlinks.get(it["id"], []))
            bl_txt = f" · <span>{bl_cnt} backlink{'s' if bl_cnt != 1 else ''}</span>" if bl_cnt else ""
            rows_html.append(
                f"""      <li>
        <div class="badge-row">{role_badge_html(it['role'], it['kind'])} <span>{html.escape(it['code'])}</span> · <span>{it['words']:,} words</span>{bl_txt} · <a href="../items/{it['id']}.json">JSON</a></div>
        <a class="title" href="../{item_rel_page(it)}">{html.escape(it['title'])}</a>
        <p class="dek">{html.escape(it['dek'])}</p>
      </li>"""
            )
        return chr(10).join(rows_html)

    def write_listing_page(
        subdir: str,
        heading: str,
        intro: str,
        rows_data: list[dict],
        spotlight_heading: str = "",
        spotlight_rows: list[dict] | None = None,
    ) -> None:
        spotlight_html = ""
        list_label_html = ""
        if spotlight_rows:
            spotlight_html = f"""    <div class="section-label">{html.escape(spotlight_heading)}</div>
    <ul class="archive-list">
{render_listing_items(spotlight_rows)}
    </ul>"""
            list_label_html = f'    <div class="section-label">All {html.escape(heading)}</div>'
        filter_html = '<input id="filter-input" class="filter-box" type="search" placeholder="Filter essays by title or description..." aria-label="Filter essays">' if len(rows_data) > 10 else ""
        body = f"""    <section class="hero">
      <h1>{html.escape(heading)}</h1>
      <p>{intro}</p>
    </section>
{spotlight_html}
{list_label_html}
    {filter_html}
    <ul class="archive-list">
{render_listing_items(rows_data)}
    </ul>
    {FILTER_SCRIPT if filter_html else ''}"""
        d = out / subdir
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(
            page_shell(site=site, page_title=f"{heading} — {site['title']}", rel_root="../", body_html=body, has_split_nav=has_split_nav, has_notes=has_notes, has_hoppers=has_hoppers),
            encoding="utf-8",
        )

    archive_nb = (
        f' Search or ask questions interactively in Google NotebookLM: '
        f'<a href="{html.escape(nb_drafts, quote=True)}" target="_blank" rel="noopener">Working Drafts</a> · '
        f'<a href="{html.escape(nb_pub, quote=True)}" target="_blank" rel="noopener">Published Collection</a>.'
        if (nb_drafts and nb_pub) else ""
    )
    drafts_nb = (
        f' Prefer to search or ask a question before diving into a long draft? Open the synced Google NotebookLM notebook: '
        f'<a href="{html.escape(nb_drafts, quote=True)}" target="_blank" rel="noopener">Working Drafts</a>.'
        if nb_drafts else ""
    )
    pub_nb = (
        f' Prefer to query the archive before reading full pieces? Open the synced Google NotebookLM notebook: '
        f'<a href="{html.escape(nb_pub, quote=True)}" target="_blank" rel="noopener">Published Collection</a>.'
        if nb_pub else ""
    )
    write_listing_page(
        "archive",
        "Archive",
        f'All {len(sorted_items)} essays in the collection, backed by <a href="../items/index.json">items/index.json</a>.{archive_nb}',
        sorted_items,
    )
    if has_split_nav:
        write_listing_page(
            "drafts",
            f"Working Drafts ({len(drafts_list)})",
            f"All {len(drafts_list)} active working drafts, ordered by collection number, with live cross-links and backlinks across the entire library.{drafts_nb}",
            sorted(drafts_list, key=lambda x: x["code"]),
        )
        sorted_bridges = sorted(bridges, key=lambda x: len(backlinks.get(x["id"], [])), reverse=True)
        write_listing_page(
            "published",
            f"Published Archive ({len(pub_list)})",
            f"All {len(pub_list)} modernized published essays from early 2025 through 2026, led by {len(bridges)} bridge essays connecting the archive directly into the working drafts.{pub_nb}",
            sorted(pub_list, key=lambda x: x["code"], reverse=True),
            spotlight_heading=f"Bridge Essays ({len(bridges)}) — Main Junctions Into the Working Drafts",
            spotlight_rows=sorted_bridges,
        )
    if has_notes:
        write_listing_page(
            "notes",
            f"Workbench Notes ({len(notes_list)})",
            'Short dispatches and notes kept separate from the main essay summary feed (separate RSS: <a href="feed.xml">notes/feed.xml</a>).',
            sorted(notes_list, key=lambda x: x["updated"], reverse=True),
        )

    # Public Hoppers: /h/ index, /h/{slug}/ curation pages, and /h/{slug}/feed.xml (Blygger 0.4 §13.5, NO blyg: namespace)
    def _clamp_excerpt(text: str, limit: int = HOPPER_EXCERPT_CHARS) -> str:
        t = re.sub(r"\s+", " ", text or "").strip()
        if len(t) <= limit:
            return t
        cut = t[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return cut + "…"

    if has_hoppers:
        h_root = out / "h"
        h_root.mkdir(parents=True, exist_ok=True)
        index_rows: list[str] = []
        for h in public_hoppers:
            slug = h["slug"]
            h_dir = h_root / slug
            h_dir.mkdir(parents=True, exist_ok=True)
            feed_members = sorted(h["members"], key=lambda m: m["added_at"], reverse=True)
            newest_ts = feed_members[0]["added_at"]

            # Plain RSS 2.0 topic feed (spec 0.4 §13.5: NO xmlns:blyg, NO blyg:* elements, whole list, newest-joined first)
            rss_rows: list[str] = []
            for mem in feed_members:
                if mem["is_own"]:
                    it = mem["item"]
                    item_link = f"{origin}{item_rel_page(it)}"
                    guid = f"hopper:{slug}:{origin}:{it['id']}"
                    raw_exc = mem["note"] or it["dek"] or re.sub(r"<[^>]+>", " ", it["html_abs"])
                    exc = _clamp_excerpt(raw_exc)
                    desc_html = (
                        f"<p>{html.escape(exc)}</p>\n"
                        f'<p><a href="{html.escape(item_link, quote=True)}">Read at {html.escape(site["title"])} →</a></p>'
                    )
                    rss_rows.append(
                        f"""    <item>
      <guid isPermaLink="false">{escape_xml(guid)}</guid>
      <link>{escape_xml(item_link)}</link>
      <title>{escape_xml(it['title'])}</title>
      <description>{cdata(desc_html)}</description>
      <pubDate>{rfc822(mem['added_at'])}</pubDate>
      <dc:creator>{escape_xml(site['author_name'])}</dc:creator>
    </item>"""
                    )
                else:
                    u = mem["url"]
                    uid = hashlib.sha256(u.encode("utf-8")).hexdigest()[:16]
                    guid = f"hopper:{slug}:{mem['origin']}:{uid}"
                    exc = _clamp_excerpt(mem["note"] or mem["excerpt"] or mem["title"])
                    src_title = mem["source_title"]
                    src_url = mem["source_url"]
                    desc_html = (
                        f"<p>{html.escape(exc)}</p>\n"
                        f'<p><a href="{html.escape(u, quote=True)}">Read at {html.escape(src_title)} →</a></p>'
                    )
                    creator_line = f"\n      <dc:creator>{escape_xml(mem['author'])}</dc:creator>" if mem["author"] else ""
                    rss_rows.append(
                        f"""    <item>
      <guid isPermaLink="false">{escape_xml(guid)}</guid>
      <link>{escape_xml(u)}</link>
      <title>{escape_xml(mem['title'])}</title>
      <description>{cdata(desc_html)}</description>
      <pubDate>{rfc822(mem['added_at'])}</pubDate>{creator_line}
      <source url="{escape_xml(src_url)}">{escape_xml(src_title)}</source>
    </item>"""
                    )

            h_feed_title = f"{h['title']} — {site['title']}"
            h_page_url = f"{origin}h/{slug}/"
            h_feed_url = f"{origin}h/{slug}/feed.xml"
            h_feed_desc = h["description"] or f"A curated reading path on {site['title']} ({len(feed_members)} items)."
            h_feed_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>{escape_xml(h_feed_title)}</title>
    <link>{escape_xml(h_page_url)}</link>
    <description>{escape_xml(h_feed_desc)}</description>
    <atom:link href="{escape_xml(h_feed_url)}" rel="self" type="application/rss+xml" />
    <lastBuildDate>{rfc822(newest_ts)}</lastBuildDate>
{chr(10).join(rss_rows)}
  </channel>
</rss>
"""
            (h_dir / "feed.xml").write_text(h_feed_xml, encoding="utf-8")

            # Static HTML curation page /h/{slug}/index.html (display in curated reading order)
            list_lis: list[str] = []
            for mem in h["members"]:
                if mem["is_own"]:
                    it = mem["item"]
                    bl_cnt = len(backlinks.get(it["id"], []))
                    bl_txt = f" · <span>{bl_cnt} backlink{'s' if bl_cnt != 1 else ''}</span>" if bl_cnt else ""
                    pattrs = preview_attrs_for(it["id"], by_id)
                    dek_txt = mem["note"] or it["dek"]
                    list_lis.append(
                        f"""      <li>
        <div class="badge-row">{role_badge_html(it['role'], it['kind'])} <span>{html.escape(it['code'])}</span> · <span>{it['read_min']} min read ({it['words']:,} words)</span>{bl_txt}</div>
        <a class="title xref" href="../../{item_rel_page(it)}"{pattrs}>{html.escape(it['title'])}</a>
        <p class="dek">{html.escape(dek_txt)}</p>
      </li>"""
                    )
                else:
                    byline = f"<span>{html.escape(mem['author'])}</span> · " if mem["author"] else ""
                    dek_txt = mem["note"] or mem["excerpt"]
                    list_lis.append(
                        f"""      <li>
        <div class="badge-row"><span class="badge badge-external">External</span> {byline}<span>{html.escape(mem['source_title'])}</span></div>
        <a class="title ext" href="{html.escape(mem['url'], quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(mem['title'])}</a>
        <p class="dek">{html.escape(dek_txt)}</p>
      </li>"""
                    )

            prompts_html = ""
            if h["prompts"]:
                nb_url = nb_pub if h["notebook"] == "published" else nb_drafts
                nb_cta = (
                    f' (<a href="{html.escape(nb_url, quote=True)}" target="_blank" rel="noopener">Open synced NotebookLM →</a>)'
                    if nb_url else ""
                )
                p_lis = "".join(f"<li><em>&ldquo;{html.escape(p)}&rdquo;</em></li>" for p in h["prompts"])
                prompts_html = f"""
      <div class="hopper-prompts">
        <strong>Try asking NotebookLM{nb_cta}</strong>
        <ul>{p_lis}</ul>
      </div>"""

            h_body = f"""    <section class="hero">
      <div class="badge-row"><span class="badge badge-bridge">Reading Path</span> <span>{len(h['members'])} items</span> · <a href="../">All paths</a></div>
      <h1>{html.escape(h['title'])}</h1>
      <p>{html.escape(h['description'])}</p>{prompts_html}
      <div class="hopper-rss-bar">Subscribe to just this topic in Blygger Studio or any RSS reader: <a href="feed.xml">h/{html.escape(slug)}/feed.xml</a></div>
    </section>
    <ul class="archive-list">
{chr(10).join(list_lis)}
    </ul>"""

            (h_dir / "index.html").write_text(
                page_shell(
                    site=site,
                    page_title=f"{h['title']} — {site['title']}",
                    rel_root="../../",
                    body_html=h_body,
                    has_split_nav=has_split_nav,
                    has_notes=has_notes,
                    has_hoppers=has_hoppers,
                    extra_head=f'  <link rel="alternate" type="application/rss+xml" title="{html.escape(h_feed_title, quote=True)}" href="feed.xml">\n',
                ),
                encoding="utf-8",
            )
            index_rows.append(
                f"""      <li>
        <div class="badge-row"><span class="badge badge-bridge">Reading Path</span> <span>{len(h['members'])} items</span> · <a href="{slug}/feed.xml">Topic RSS</a></div>
        <a class="title" href="{slug}/">{html.escape(h['title'])}</a>
        <p class="dek">{html.escape(h['description'])}</p>
      </li>"""
            )

        h_idx_body = f"""    <section class="hero">
      <h1>Reading Paths ({len(public_hoppers)})</h1>
      <p>Curated topic hoppers through the collection—each has its own static reading list and plain RSS 2.0 topic feed (Blygger 0.4 §13.5), so you can follow a single theme without subscribing to the entire archive.</p>
    </section>
    <ul class="archive-list">
{chr(10).join(index_rows)}
    </ul>"""
        (h_root / "index.html").write_text(
            page_shell(
                site=site,
                page_title=f"Reading Paths — {site['title']}",
                rel_root="../",
                body_html=h_idx_body,
                has_split_nav=has_split_nav,
                has_notes=has_notes,
                has_hoppers=has_hoppers,
            ),
            encoding="utf-8",
        )

    # Context-loaded /discuss/ hub + manifest.json
    if has_discuss:
        dcfg = site["discuss"]
        slug_to_paths: dict[str, list[dict]] = defaultdict(list)
        for h in public_hoppers:
            for e in h["members"]:
                if e.get("is_own") and e.get("item"):
                    slug_to_paths[e["item"]["id"]].append({"slug": h["slug"], "title": h["title"]})

        discuss_items = {}
        for it in parsed_items:
            rel_p = item_rel_page(it)
            discuss_items[it["slug"]] = {
                "id": it["slug"],
                "blyg_id": it["id"],
                "code": it.get("code", ""),
                "title": it["title"],
                "dek": it["dek"],
                "role": it["role"],
                "kind": it["kind"],
                "page": rel_p,
                "url": f"{origin}{rel_p}",
                "paths": slug_to_paths.get(it["id"], []),
                "substack_url": it.get("substack_url", ""),
                "linkedin_url": it.get("linkedin_url", ""),
                "facebook_url": it.get("facebook_url", ""),
                "discussions": sorted(
                    [
                        {
                            "date": str(d.get("date") or ""),
                            "platform": str(d.get("platform") or ""),
                            "url": str(d.get("url") or ""),
                            "note": str(d.get("note") or ""),
                        }
                        for d in (it.get("discussions") or [])
                        if isinstance(d, dict) and (d.get("url") or d.get("note"))
                    ],
                    key=lambda d: d["date"],
                    reverse=True,
                ),
            }
        discuss_payload = {
            "origin": origin,
            "author": site["author_name"],
            "github_repo": dcfg.get("github_repo", ""),
            "substack_profile_url": dcfg.get("substack_profile_url", ""),
            "substack_thread_url": dcfg.get("substack_thread_url", ""),
            "substack_thread_title": dcfg.get("substack_thread_title", "Substack discussion thread"),
            "in_conversation_path": dcfg.get("in_conversation_path", "h/in-conversation/"),
            "webmention_endpoint": site.get("webmention_endpoint", ""),
            "items": discuss_items,
        }
        d_dir = out / "discuss"
        d_dir.mkdir(parents=True, exist_ok=True)
        (d_dir / "manifest.json").write_text(
            json.dumps(discuss_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        discuss_body = """    <section class="hero">
      <h1 id="discuss-heading">Discuss or Express Interest</h1>
      <p id="discuss-sub">Pick any working draft or essay below to preload its title, permanent URL, and reply options.</p>
    </section>
    <div id="discuss-context"></div>
    <section class="discuss-card" id="discuss-picker-box" style="margin-top:1rem;">
      <h2>Choose a piece from the workbench</h2>
      <p>Select any draft or essay to load its context card and discussion doors.</p>
      <input id="discuss-search" class="discuss-picker" type="search" placeholder="Filter drafts and essays by title or number..." autocomplete="off">
      <select id="discuss-select" class="discuss-picker" size="6" aria-label="Choose a draft or essay"></select>
    </section>
    <div id="discuss-doors" class="discuss-grid"></div>
    <script>
    (function () {
      function esc(s) {
        return String(s || "").replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
      }
      function copyText(text, btn) {
        if (!navigator.clipboard) return;
        navigator.clipboard.writeText(text).then(function () {
          var prev = btn.textContent;
          btn.textContent = "Copied!";
          setTimeout(function () { btn.textContent = prev; }, 1800);
        });
      }
      fetch("manifest.json").then(function (r) { return r.json(); }).then(function (data) {
        var items = data.items || {};
        var allList = Object.keys(items).map(function (k) { return items[k]; }).sort(function (a, b) {
          return a.title.localeCompare(b.title);
        });
        var sel = document.getElementById("discuss-select");
        var search = document.getElementById("discuss-search");

        function fillSelect(filter) {
          var q = (filter || "").trim().toLowerCase();
          sel.innerHTML = "";
          allList.forEach(function (it) {
            var label = (it.code ? it.code + " — " : "") + it.title + " (" + it.role + ")";
            if (q && label.toLowerCase().indexOf(q) === -1) return;
            var opt = document.createElement("option");
            opt.value = it.id;
            opt.textContent = label;
            sel.appendChild(opt);
          });
        }
        fillSelect("");
        search.addEventListener("input", function () { fillSelect(search.value); });

        function renderItem(slug) {
          var it = items[slug];
          var ctx = document.getElementById("discuss-context");
          var doors = document.getElementById("discuss-doors");
          var heading = document.getElementById("discuss-heading");
          var sub = document.getElementById("discuss-sub");
          var pickerBox = document.getElementById("discuss-picker-box");
          if (!it) {
            heading.textContent = "Discuss or Express Interest";
            sub.textContent = "Choose any working draft or published essay to preload its context and reply options.";
            ctx.innerHTML = "";
            doors.innerHTML = "";
            pickerBox.style.display = "";
            return;
          }
          pickerBox.style.display = "none";
          var tag = it.code ? it.code + " · " : "";
          heading.textContent = "Discuss: " + it.title;
          sub.textContent = it.dek || "Pre-loaded context for sharing a reaction, counterexample, or question on this piece.";
          var pathLinks = (it.paths || []).map(function (p) {
            return '<a href="../h/' + encodeURIComponent(p.slug) + '/">' + esc(p.title) + '</a>';
          }).join(" · ");
          var copySnippet = "Re: " + (it.code ? it.code + " " : "") + it.title + " (" + it.url + ")";

          ctx.innerHTML = '<div class="discuss-card">' +
            '<div class="badge-row"><span class="badge ' + (it.role === "draft" ? "draft" : "published") + '">' + esc(it.role) + '</span> ' +
            '<span>' + esc(tag) + '</span><a href="../' + esc(it.page) + '">&#8592; Back to piece</a></div>' +
            (pathLinks ? '<p style="margin-top:0.65rem;"><strong>Reading path(s):</strong> ' + pathLinks + '</p>' : '') +
            '<p style="margin-top:0.45rem;margin-bottom:0.6rem;"><strong>Permanent URL:</strong> <code>' + esc(it.url) + '</code></p>' +
            '<div class="discuss-actions">' +
              '<button type="button" class="discuss-copy-btn" id="copy-ref-btn">Copy title &amp; link</button>' +
              '<button type="button" class="discuss-copy-btn" id="switch-piece-btn">Pick a different piece</button>' +
            '</div>' +
          '</div>';
          document.getElementById("copy-ref-btn").addEventListener("click", function () { copyText(copySnippet, this); });
          document.getElementById("switch-piece-btn").addEventListener("click", function () {
            pickerBox.style.display = "";
            search.focus();
          });

          var cards = [];
          if (it.discussions && it.discussions.length) {
            var dItems = it.discussions.map(function (d) {
              var pLink = d.url
                ? '<a href="' + esc(d.url) + '" target="_blank" rel="noopener noreferrer">' + esc(d.platform || "Discussion") + ' &#8599;</a>'
                : esc(d.platform || "Discussion");
              return '<li style="margin-bottom:0.4rem;"><code>' + esc(d.date || "undated") + '</code> · ' + pLink + (d.note ? ' — ' + esc(d.note) : '') + '</li>';
            }).join("");
            cards.push('<div class="discuss-card">' +
              '<h2>Recorded discussions (' + it.discussions.length + ')</h2>' +
              '<p>Preserved dates and summaries of reader conversations across platforms so durable threads do not vanish behind blurred timestamps.</p>' +
              '<ul style="margin:0;padding-left:1.2rem;font-size:0.9rem;line-height:1.5;">' + dItems + '</ul>' +
              '</div>');
          }
          if (it.substack_url) {
            cards.push('<div class="discuss-card">' +
              '<h2>Comment directly on Substack</h2>' +
              '<p>This piece is live on Substack—comments there notify ' + esc(data.author) + ' immediately and stay public alongside other readers.</p>' +
              '<div class="discuss-actions">' +
                '<a class="discuss-btn" href="' + esc(it.substack_url.replace(/\/$/, "") + "/comments") + '" target="_blank" rel="noopener noreferrer">Open Substack comments &#8594;</a>' +
              '</div></div>');
          }
          if (it.linkedin_url) {
            cards.push('<div class="discuss-card">' +
              '<h2>Join the LinkedIn discussion</h2>' +
              '<p>Readers have already been discussing this essay on LinkedIn—add a comment or reaction directly on the thread.</p>' +
              '<div class="discuss-actions">' +
                '<a class="discuss-btn' + (it.substack_url ? ' secondary' : '') + '" href="' + esc(it.linkedin_url) + '" target="_blank" rel="noopener noreferrer">Open LinkedIn thread &#8594;</a>' +
              '</div></div>');
          }
          if (it.facebook_url) {
            cards.push('<div class="discuss-card">' +
              '<h2>Join the Facebook discussion</h2>' +
              '<p>This piece also has an active thread on Facebook.</p>' +
              '<div class="discuss-actions">' +
                '<a class="discuss-btn secondary" href="' + esc(it.facebook_url) + '" target="_blank" rel="noopener noreferrer">Open Facebook thread &#8594;</a>' +
              '</div></div>');
          }
          if (data.github_repo) {
            var ghTitle = "[Reader Interest] " + (it.code ? it.code + ": " : "") + it.title;
            var ghBody = "**Piece:** [" + it.title + "](" + it.url + ")\n" +
              "**Type:** " + it.role + "\n\n" +
              "**What caught your attention, or where does a premise hold or break?**\n\n";
            var ghUrl = "https://github.com/" + data.github_repo + "/issues/new?labels=reader-interest&title=" +
              encodeURIComponent(ghTitle) + "&body=" + encodeURIComponent(ghBody);
            cards.push('<div class="discuss-card">' +
              '<h2>Open a pre-filled discussion note (GitHub)</h2>' +
              '<p>Opens a pre-filled note carrying this exact title and permanent URL. Submitting notifies ' + esc(data.author) + ' and creates a public thread for this piece.</p>' +
              '<div class="discuss-actions">' +
                '<a class="discuss-btn' + (it.substack_url ? ' secondary' : '') + '" href="' + esc(ghUrl) + '" target="_blank" rel="noopener noreferrer">Open pre-filled note on GitHub &#8594;</a>' +
              '</div></div>');
          }
          if (data.substack_profile_url || data.substack_thread_url) {
            var sBtns = '<button type="button" class="discuss-copy-btn" id="copy-sub-btn">1. Copy title &amp; link</button>';
            if (data.substack_thread_url) {
              sBtns += '<a class="discuss-btn secondary" href="' + esc(data.substack_thread_url) + '" target="_blank" rel="noopener noreferrer">2. Comment on ' + esc(data.substack_thread_title) + ' &#8594;</a>';
            }
            if (data.substack_profile_url) {
              sBtns += '<a class="discuss-btn secondary" href="' + esc(data.substack_profile_url) + '" target="_blank" rel="noopener noreferrer">Message on Substack &#8594;</a>';
            }
            cards.push('<div class="discuss-card">' +
              '<h2>Reach out via Substack</h2>' +
              '<p>Copy the draft name and link first, then paste it into a comment or direct message on Substack so ' + esc(data.author) + ' knows right away which piece you mean.</p>' +
              '<div class="discuss-actions">' + sBtns + '</div></div>');
          }
          if (data.webmention_endpoint) {
            cards.push('<div class="discuss-card">' +
              '<h2>Reply from your own Blyg or IndieWeb site</h2>' +
              '<p>Publish a reply linking to <code>' + esc(it.url) + '</code>. Webmentions are enabled on every page—verified replies show up on the piece itself and in Blygger Studio.</p>' +
              '<div class="discuss-actions">' +
                '<button type="button" class="discuss-copy-btn" id="copy-url-btn">Copy permanent URL</button>' +
                (data.in_conversation_path ? '<a class="discuss-btn secondary" href="../' + esc(data.in_conversation_path) + '">Browse In Conversation &#8594;</a>' : '') +
              '</div></div>');
          }
          doors.innerHTML = cards.join("");
          var cs = document.getElementById("copy-sub-btn");
          if (cs) cs.addEventListener("click", function () { copyText(copySnippet, this); });
          var cu = document.getElementById("copy-url-btn");
          if (cu) cu.addEventListener("click", function () { copyText(it.url, this); });
        }

        sel.addEventListener("change", function () {
          if (sel.value) {
            history.replaceState(null, "", "?item=" + encodeURIComponent(sel.value));
            renderItem(sel.value);
          }
        });
        var params = new URLSearchParams(window.location.search);
        var initial = params.get("item") || "";
        if (initial && !items[initial]) {
          var byBlygId = allList.find(function (x) { return x.blyg_id === initial; });
          if (byBlygId) initial = byBlygId.id;
        }
        if (initial && items[initial]) {
          sel.value = initial;
          renderItem(initial);
        }
      });
    })();
    </script>"""
        (d_dir / "index.html").write_text(
            page_shell(
                site=site,
                page_title=f"Discuss — {site['title']}",
                rel_root="../",
                body_html=discuss_body,
                has_split_nav=has_split_nav,
                has_notes=has_notes,
                has_hoppers=has_hoppers,
            ),
            encoding="utf-8",
        )

    # Validate XML & JSON
    ET.fromstring((out / "feed.xml").read_text(encoding="utf-8"))
    if note_feed_items:
        ET.fromstring((out / "notes" / "feed.xml").read_text(encoding="utf-8"))
    for h in public_hoppers:
        hf_txt = (out / "h" / h["slug"] / "feed.xml").read_text(encoding="utf-8")
        assert "xmlns:blyg" not in hf_txt and "<blyg:" not in hf_txt, f"blyg: namespace leaked into hopper feed {h['slug']}!"
        ET.fromstring(hf_txt)
    m = json.loads((out / "blyg.json").read_text(encoding="utf-8"))
    assert m["blyg"] == "0.4" and (bool(site.get("webmention_endpoint", "").strip()) == ("webmention" in m))
    assert bool(public_hoppers) == ("hoppers" in m)
    idx_data = json.loads((out / "items" / "index.json").read_text(encoding="utf-8"))
    assert len(idx_data["items"]) == len(essay_feed_items)
    for row in idx_data["items"]:
        assert BLYG_ID_RE.fullmatch(row["id"]), f"Non-conforming id in items/index.json: {row['id']}"

    all_files = sum(1 for p in out.rglob("*") if p.is_file())
    note_lbl = "note" if len(note_feed_items) == 1 else "notes"
    essay_lbl = "essay" if len(essay_feed_items) == 1 else "essays"
    hop_txt = f", {len(public_hoppers)} public hoppers" if public_hoppers else ""
    print(f"Built & validated Blyg 0.4 static site in {out}: {len(essay_feed_items)} {essay_lbl}, {len(note_feed_items)} {note_lbl}{hop_txt}, {all_files} files, {total_xrefs} live internal cross-links!")


if __name__ == "__main__":
    main()
