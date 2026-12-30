#!/usr/bin/env python3
"""
Unified multi-surface outbound sync for Writing Workbench.

Reads configuration from manifest/sync_targets.json (copy manifest/sync_targets.example.json
and fill in your own local folders, timezone, and Google Doc IDs).

Usage:
  python3 scripts/sync_all_surfaces.py --ids 01,02 [--allow-flags]
  python3 scripts/sync_all_surfaces.py --changed
  python3 scripts/sync_all_surfaces.py --all-compiled-docs

Propagates every touched essay to:
  1. Automatic local-calendar-date stamping (*YYYY-MM-DD*)
  2. Deterministic Style Guide check (scripts/style_check.py)
  3. Optional standalone .txt copy (e.g. Google Drive folder for phone TTS)
  4. Compiled Google Doc Markdown with clickable Blygger TOC links at the top
     + sync_plan.json for scripts/push_gdocs_plan.py (uses `gdocs mutate import-md --update`)
  5. Static Blygger 0.4 site rebuild (scripts/build_blyg.py)
"""
from __future__ import annotations

import argparse
from datetime import datetime
import glob
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import style_check as sc


def local_today(tz_name: str) -> datetime:
    return datetime.now(ZoneInfo(tz_name))


def stamp_essay_date(raw_text: str, iso_date: str) -> str:
    m = re.search(r"(^#\s+.+?\n\n)\*\d{4}-\d{2}-\d{2}\*", raw_text, re.M)
    if m:
        return raw_text[:m.start()] + m.group(1) + f"*{iso_date}*" + raw_text[m.end():]
    m_h1 = re.search(r"(^#\s+.+?\n)", raw_text, re.M)
    if m_h1:
        return raw_text[:m_h1.end()] + f"\n*{iso_date}*\n" + raw_text[m_h1.end():]
    return raw_text


def demote_for_gdoc(raw_text: str) -> str:
    body, _ = sc.strip_frontmatter(raw_text)
    lines: list[str] = []
    for line in body.lstrip("\n").splitlines():
        if re.match(r"^#{1,5}\s+", line):
            line = "#" + line
        elif line.startswith("> "):
            inner = line[2:].strip()
            line = f"*{inner}*" if inner else ""
        elif line.strip() == ">":
            line = ""
        lines.append(line)
    return "\n".join(lines).strip()


def sanitize_filename(title: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "", title).strip()


def resolve_essay_path(eid: str) -> tuple[str, int, Path]:
    eid = eid.strip()
    if eid.upper().startswith("P"):
        num = int(eid[1:])
        matches = sorted(glob.glob(str(ROOT / "published" / f"P{num:02d}-*.md")))
        assert matches, f"No published essay found for {eid}"
        return ("published", num, Path(matches[0]))
    num = int(eid.lstrip("#"))
    matches = sorted(glob.glob(str(ROOT / "essays" / f"{num:02d}-*.md")))
    assert matches, f"No draft essay found for {eid}"
    return ("draft", num, Path(matches[0]))


def detect_changed_ids() -> list[str]:
    r = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True, check=True)
    paths = [line[3:].strip() for line in r.stdout.splitlines() if line.strip()]
    if not paths:
        r2 = subprocess.run(["git", "diff", "--name-only", "HEAD~1..HEAD"], cwd=str(ROOT), capture_output=True, text=True, check=True)
        paths = [line.strip() for line in r2.stdout.splitlines() if line.strip()]
    ids: list[str] = []
    for rel in paths:
        m_d = re.match(r"^essays/(\d{2})-", rel)
        m_p = re.match(r"^published/(P\d{2})-", rel)
        if m_d:
            ids.append(m_d.group(1))
        elif m_p:
            ids.append(m_p.group(1))
    return sorted(set(ids))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", help="Comma-separated essay IDs, e.g. 01,02,P01")
    ap.add_argument("--changed", action="store_true", help="Auto-detect changed essay IDs from git")
    ap.add_argument("--all-compiled-docs", action="store_true", help="Stage all compiled Google Docs with Blygger TOC links")
    ap.add_argument("--allow-flags", action="store_true", help="Warn instead of blocking on style_check flags")
    ap.add_argument("--targets", default=str(ROOT / "manifest" / "sync_targets.json"))
    args = ap.parse_args()

    ids = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else (detect_changed_ids() if args.changed else [])
    assert ids or args.all_compiled_docs, "Pass --ids, --changed, or --all-compiled-docs"

    targets = json.loads(Path(args.targets).read_text(encoding="utf-8"))
    rules = json.loads((ROOT / "manifest" / "style_rules.json").read_text(encoding="utf-8"))
    tz_name = targets.get("timezone", "America/Los_Angeles")
    today_dt = local_today(tz_name)
    today_str = today_dt.strftime("%Y-%m-%d")
    human_date = f"{today_dt.strftime('%B')} {today_dt.day}, {today_dt.year}"

    gdoc_stage = Path(targets.get("gdoc_stage_dir", str(ROOT / "build" / "gdoc_sync")))
    gdoc_stage.mkdir(parents=True, exist_ok=True)

    touched_volumes: dict[str, dict] = {}
    touched_rel_paths: set[str] = set()
    synced_txts: list[str] = []

    if args.all_compiled_docs:
        for vol in targets.get("compiled_docs", []):
            touched_volumes[vol["key"]] = vol

    for raw_id in ids:
        kind, num, path = resolve_essay_path(raw_id)
        norm_id = f"P{num:02d}" if kind == "published" else f"{num:02d}"
        raw = path.read_text(encoding="utf-8")
        stamped = stamp_essay_date(raw, today_str)
        if stamped != raw:
            path.write_text(stamped, encoding="utf-8")
            raw = stamped
            print(f"[date] Rolled {norm_id} date stamp -> *{today_str}*")

        body_txt, _ = sc.strip_frontmatter(raw)
        tm = re.search(r"^#\s+(.+)$", body_txt, re.M)
        title = tm.group(1).strip() if tm else norm_id

        rep = sc.check_essay_text(raw, rules, essay_id=norm_id, title=title)
        c = rep["counts"]
        print(f"[check] {norm_id} ({title}): {c['body_words']}w | flags={c['total_flags']} | tts_long={c['tts_long_sentences']}")
        if (c["total_flags"] > 0 or c["tts_long_sentences"] > 0) and not args.allow_flags:
            raise SystemExit(f"Blocked sync: {norm_id} has {c['total_flags']} style flags / {c['tts_long_sentences']} long TTS sentences.")

        # Optional standalone .txt copy for phone TTS / Drive sync
        txt_dir_str = targets.get("txt_export_dirs", {}).get("drafts" if kind == "draft" else "published", "")
        if txt_dir_str:
            txt_dir = Path(txt_dir_str)
            txt_dir.mkdir(parents=True, exist_ok=True)
            prefix = f"# " if kind == "draft" else f"{norm_id} - "
            dst = txt_dir / f"{prefix}{sanitize_filename(title)}.txt"
            dst.write_text(body_txt.lstrip("\n"), encoding="utf-8")
            synced_txts.append(str(dst))
            print(f"[txt] Synced -> {dst}")

        touched_rel_paths.add(path.relative_to(ROOT).as_posix())
        for vol in targets.get("compiled_docs", []):
            if vol["kind"] == kind and vol["range"][0] <= num <= vol["range"][1]:
                if num not in vol.get("skip", []):
                    touched_volumes[vol["key"]] = vol

    # Load Blygger URLs so compiled Google Docs carry clickable TOC links
    blyg_urls: dict[str, str] = {}
    blyg_origin = "https://yourname.github.io/"
    blyg_cfg = ROOT / targets.get("blyg_manifest", "blyg_manifest.json")
    if blyg_cfg.exists():
        bdata = json.loads(blyg_cfg.read_text(encoding="utf-8"))
        blyg_origin = bdata.get("site", {}).get("origin", blyg_origin)
        for bit in bdata.get("items", []):
            blyg_urls[bit["code"]] = f"{blyg_origin}f/{bit['id']}/"

    gdoc_jobs: list[dict] = []
    for key, vol in touched_volumes.items():
        parts: list[str] = []
        toc_lines: list[str] = []
        lo, hi = vol["range"]
        skip = set(vol.get("skip", []))
        for n in range(lo, hi + 1):
            if n in skip:
                continue
            pat = f"published/P{n:02d}-*.md" if vol["kind"] == "published" else f"essays/{n:02d}-*.md"
            ms = sorted(glob.glob(str(ROOT / pat)))
            if not ms:
                continue
            raw_n = Path(ms[0]).read_text(encoding="utf-8")
            body_n, _ = sc.strip_frontmatter(raw_n)
            tm_n = re.search(r"^#\s+(.+)$", body_n, re.M)
            t_n = tm_n.group(1).strip() if tm_n else Path(ms[0]).stem
            code_n = f"P{n:02d}" if vol["kind"] == "published" else f"#{n:02d}"
            url_n = blyg_urls.get(code_n)
            toc_lines.append(f"- [{code_n} — {t_n}]({url_n})" if url_n else f"- {code_n} — {t_n}")
            parts.append(demote_for_gdoc(raw_n))
        kind_label = "published essays" if vol["kind"] == "published" else "working drafts"
        header_md = (
            f"# {vol['title']}\n\n"
            f"*Compiled from canonical {kind_label} on {today_str} ({len(parts)} essays) · "
            f"Browse on Blygger: [{blyg_origin}]({blyg_origin})*\n\n"
            + "\n".join(toc_lines)
            + "\n\n---\n\n"
        )
        full_md = header_md + "\n\n---\n\n".join(parts) + "\n"
        out_md = gdoc_stage / f"{key}.md"
        out_md.write_text(full_md, encoding="utf-8")
        gdoc_jobs.append({
            "key": key,
            "title": vol["title"],
            "doc_id": vol["doc_id"],
            "md_path": str(out_md),
            "essays": len(parts),
            "words": len(full_md.split()),
        })
        print(f"[gdoc-stage] Prepared {out_md.name} ({len(parts)} essays, {len(full_md.split()):,}w)")

    # Rebuild static Blyg site if any touched essay is published in blyg_manifest
    blyg_rebuilt = False
    if blyg_cfg.exists():
        bcfg = json.loads(blyg_cfg.read_text(encoding="utf-8"))
        if touched_rel_paths & {it["source"] for it in bcfg.get("items", [])}:
            subprocess.run(["python3", str(ROOT / "scripts" / "build_blyg.py"), "--manifest", blyg_cfg.name], check=True)
            blyg_rebuilt = True

    plan = {
        "ids": ids,
        "local_date": today_str,
        "human_date": human_date,
        "intro_doc": targets.get("intro_doc"),
        "synced_txts": synced_txts,
        "gdoc_jobs": gdoc_jobs,
        "blyg_rebuilt": blyg_rebuilt,
    }
    plan_path = gdoc_stage / "sync_plan.json"
    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(f"[done] Wrote sync plan -> {plan_path} ({len(gdoc_jobs)} Google Doc update(s) ready)")


if __name__ == "__main__":
    main()
