#!/usr/bin/env python3
"""
Deterministic §8 Self-Check & Iterative Tic Discovery for Essay Workbench (v3).

- Strictly read-only: reports exact counts and line-referenced context; never edits prose.
- Scans BOTH Body AND Back Matter (Claude v3 rule: back matter gets every pass the body gets),
  tagging each hit with `section: "body" | "back_matter"` while still reporting body/back word counts separately.
- Protects Titles as Names: H1 `# Title`, inline `(*Essay Title*)` pointers, and italicized essay/book titles
  matching known collection titles (or back-matter work titles) are NEVER flagged as person/universal/tic violations.
- Enforces Check #12: Canonical "Do not write" literal strings from manifest/style_rules.json.
- Normalizes curly quotes/apostrophes before matching and tags quoted matches as `quoted: true`.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ESSAYS_DIR = ROOT / "essays"
RULES_PATH = ROOT / "manifest" / "style_rules.json"
MANIFEST_PATH = ROOT / "manifest" / "notebooklm_sources.json"

BACK_MATTER_RE = re.compile(
    r"^(?:\*Elsewhere on the workbench\.?\*|\*\*(?:Notes and reading|Notes and sources|Connections to the Published Collection|Elsewhere on the workbench|Sources|Companion pieces)\*\*|#{2,3}\s+(?:Related essays|Notes|Notes and sources|Notes and reading|Sources|Back Matter|Connections|Elsewhere on the workbench))",
    re.IGNORECASE,
)

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "in", "on", "at", "to", "for", "of", "by",
    "with", "from", "as", "is", "are", "was", "were", "be", "been", "being", "that", "this",
    "these", "those", "it", "its", "he", "him", "his", "she", "her", "they", "them", "their",
    "i", "my", "me", "we", "us", "our", "you", "your", "not", "no", "so", "do", "does", "did",
    "has", "have", "had", "can", "could", "will", "would", "should", "may", "might", "into",
    "than", "then", "when", "where", "which", "who", "whom", "what", "why", "how", "about",
    "up", "down", "out", "off", "over", "under", "more", "most", "some", "any", "each", "own",
    "other", "such", "there", "here", "one", "two", "three", "only", "also", "just", "even",
}

FIXED_PATTERNS = {
    "person_second": re.compile(r"\b(?:you|your|yours|yourself|yourselves)\b", re.IGNORECASE),
    "editorial_we": re.compile(r"\b(?:we|us|our|ours|ourselves)\b", re.IGNORECASE),
    "imperatives": re.compile(
        r"(?:^|[.!?]\s+)(?:Ask|Check|Look|Notice|Consider|Remember|Try|Imagine|Think|Take|Put|See|Watch|Hold|Keep|Strip|Stop|Start|Don't)\b"
    ),
    "contrast": re.compile(
        r"(?:\bnot\s+[a-z']+(?:\s+[a-z']+){0,3}\s+but\b|\brather than\b|\binstead of\b|\bin place of\b|,\s*not\s+\b|\bisn't\b[^.\n]{1,50}\bit's\b|\bfar less like\b|\bless about\b[^.\n]{1,40}\bthan\b|\bdiffers sharply\b|\bcuts sharper\b)",
        re.IGNORECASE,
    ),
    "neg_marker": re.compile(
        r"\b(?:no|not|never|nobody|nothing|none|neither|nor|cannot|without|[a-z]+n't)\b",
        re.IGNORECASE,
    ),
    "weekdays_non_sunday": re.compile(r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday)\b"),
    "sunday": re.compile(r"\bSunday\b"),
    "ordinals": re.compile(r"^(?:#{2,3}\s+[0-9]+\.|[0-9]+\.\s+\*\*|\b(?:first|second|third|fourth|fifth)\b)", re.IGNORECASE),
    "pointers": re.compile(r"\(\*[^)\n]{3,120}\*\)"),
    "italic_titles": re.compile(r"\*([A-Z][^*\n]{3,120})\*"),
}

_KNOWN_TITLES_CACHE: set[str] | None = None


def load_known_titles() -> set[str]:
    global _KNOWN_TITLES_CACHE
    if _KNOWN_TITLES_CACHE is not None:
        return _KNOWN_TITLES_CACHE
    titles: set[str] = set()
    if MANIFEST_PATH.exists():
        try:
            data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            for s in data.get("sources", []):
                t = normalize_punct(s.get("title") or "").strip()
                if t:
                    titles.add(t.lower())
                for pt in (s.get("previous_titles") or []):
                    ptn = normalize_punct(pt).strip()
                    if ptn:
                        titles.add(ptn.lower())
        except Exception:
            pass
    _KNOWN_TITLES_CACHE = titles
    return titles


def load_rules() -> dict[str, Any]:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def normalize_punct(text: str) -> str:
    return (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )


def strip_frontmatter(raw: str) -> tuple[str, int]:
    norm = normalize_punct(raw)
    if norm.startswith("---\n"):
        end = norm.find("\n---\n", 4)
        if end != -1:
            return norm[end + 5 :], norm[: end + 5].count("\n")
    return norm, 0


def split_body_backmatter(body_text: str, line_offset: int) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    lines = body_text.splitlines()
    split_idx = len(lines)
    for i, ln in enumerate(lines):
        if BACK_MATTER_RE.match(ln.strip()):
            split_idx = i
            break
    body_lines = [(line_offset + i + 1, lines[i]) for i in range(split_idx)]
    back_lines = [(line_offset + i + 1, lines[i]) for i in range(split_idx, len(lines))]
    return body_lines, back_lines


def is_position_quoted(line: str, pos: int) -> bool:
    if line.lstrip().startswith(">"):
        return True
    # Odd number of double-quotes before pos implies inside "..."
    return line[:pos].count('"') % 2 == 1


def protected_title_spans(line: str, known_titles: set[str], in_back_matter: bool = False) -> list[tuple[int, int]]:
    """
    Return character spans (start, end) on `line` that are protected essay/book titles:
    - Any inline essay pointer `(*Title*)`
    - Any `*Title*` matching a known collection title (or, in back matter, any Title-Case italicized work title)
    """
    spans: list[tuple[int, int]] = []
    for m in FIXED_PATTERNS["pointers"].finditer(line):
        spans.append((m.start(), m.end()))
    for m in re.finditer(r"https?://[^\s)\]>]+", line):
        spans.append((m.start(), m.end()))
    for m in re.finditer(r"\[([^\]]+)\]\(https?://[^)\s]+\)", line):
        lbl = m.group(1).strip()
        if in_back_matter or (len(lbl.split()) >= 2 and lbl[0].isupper()):
            spans.append((m.start(), m.end()))
    for m in FIXED_PATTERNS["italic_titles"].finditer(line):
        inner = m.group(1).strip()
        low = inner.lower()
        if low in known_titles:
            spans.append((m.start(), m.end()))
        elif in_back_matter:
            # In back matter, italicized capitalized titles (book/paper/companion essay titles)
            # are names and never get word-level passes. Exclude long thesis sentences (>14 words).
            words = inner.split()
            if 2 <= len(words) <= 14 and not inner.endswith("."):
                spans.append((m.start(), m.end()))
    return spans


def is_position_in_title(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(s <= pos < e for s, e in spans)


def mask_title_spans(line: str, spans: list[tuple[int, int]]) -> str:
    """Replace protected title spans with neutral placeholder text for sentence-level checks."""
    if not spans:
        return line
    merged = sorted(spans)
    out: list[str] = []
    cur = 0
    for s, e in merged:
        if s < cur:
            continue
        out.append(line[cur:s])
        out.append("TITLE")
        cur = e
    out.append(line[cur:])
    return "".join(out)


MD_URL_TARGET_RE = re.compile(r"\(https?://[^)\s]+\)")


def word_count(lines: list[tuple[int, str]]) -> int:
    return sum(len(re.findall(r"\b\w+(?:['-]\w+)?\b", MD_URL_TARGET_RE.sub("", ln))) for _, ln in lines)


def compile_rule_pattern(rule: dict[str, Any]) -> re.Pattern[str]:
    pat = rule.get("pattern") or ""
    if not pat:
        pat = r"\b" + re.escape(rule["term"]) + r"\b"
    elif not rule.get("is_regex", True):
        pat = r"\b" + re.escape(pat) + r"\b"
    return re.compile(pat, re.IGNORECASE)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def check_essay_text(raw_text: str, rules: dict[str, Any], essay_id: str = "", title: str = "") -> dict[str, Any]:
    body_text, offset = strip_frontmatter(raw_text)
    body_lines, back_lines = split_body_backmatter(body_text, offset)
    body_words = word_count(body_lines)
    back_words = word_count(back_lines)
    known_titles = load_known_titles()

    # Skip essay's own H1 title line (Titles are names and do not get passes)
    h1_line_num: int | None = None
    for ln_no, ln in body_lines[:8]:
        if ln.strip().startswith("# "):
            h1_line_num = ln_no
            break

    sections: dict[str, list[dict[str, Any]]] = defaultdict(list)
    exempt_phrases = [p.lower().strip() for p in (rules.get("exempt_phrases") or []) if p.strip()]

    def is_exempt_line(line_text: str) -> str:
        low = line_text.lower()
        for ex in exempt_phrases:
            if ex in low:
                return ex
        return ""

    def add_hit(
        cat: str,
        ln_no: int,
        term: str,
        line: str,
        match_str: str,
        quoted: bool = False,
        note: str = "",
        section: str = "body",
    ) -> None:
        ex_match = is_exempt_line(line) if cat in {"hard_cut_universals", "named_tics", "substitution_tics", "universals", "unearned_monetary_metaphors"} else ""
        sections[cat].append(
            {
                "line": ln_no,
                "section": section,
                "term": term,
                "match": match_str,
                "quoted": quoted,
                "exempt": bool(ex_match),
                "note": f"exempt idiom: {ex_match}" if ex_match else note,
                "context": line.strip()[:260],
            }
        )

    # Compile configurable rule categories once
    cats = rules.get("categories") or {}
    compiled_cats: dict[str, list[tuple[dict[str, Any], re.Pattern[str]]]] = {
        cat_name: [(r, compile_rule_pattern(r)) for r in rule_list]
        for cat_name, rule_list in cats.items()
    }
    tts_limit = int(rules.get("tts_long_sentence_words", 50))
    dash_limit = int(rules.get("dash_detour_max_words", 12))

    def scan_lines(lines_seq: list[tuple[int, str]], section_name: str) -> None:
        in_back = section_name == "back_matter"
        for ln_no, ln in lines_seq:
            s = ln.strip()
            if not s or s == "---" or ln_no == h1_line_num:
                continue
            # Skip standalone back-matter section headers and date lines
            if re.fullmatch(r"\*\d{4}-\d{2}-\d{2}\*", s):
                continue
            if in_back and (BACK_MATTER_RE.match(s) or re.fullmatch(r"\*\*[^*]{3,60}\*\*", s)):
                continue

            t_spans = protected_title_spans(ln, known_titles, in_back_matter=in_back)

            # Fixed §8 patterns (protecting title spans!)
            for m in FIXED_PATTERNS["person_second"].finditer(ln):
                if is_position_in_title(m.start(), t_spans):
                    continue
                add_hit("person_second", ln_no, "2nd person", ln, m.group(0), is_position_quoted(ln, m.start()), section=section_name)
            for m in FIXED_PATTERNS["editorial_we"].finditer(ln):
                if is_position_in_title(m.start(), t_spans):
                    continue
                add_hit("editorial_we", ln_no, "editorial we", ln, m.group(0), is_position_quoted(ln, m.start()), section=section_name)
            for m in FIXED_PATTERNS["imperatives"].finditer(ln):
                if is_position_in_title(m.start(), t_spans):
                    continue
                add_hit("imperatives", ln_no, "imperative", ln, m.group(0).strip(), is_position_quoted(ln, m.start()), section=section_name)
            for m in FIXED_PATTERNS["contrast"].finditer(ln):
                if is_position_in_title(m.start(), t_spans):
                    continue
                add_hit("contrast", ln_no, "contrast", ln, m.group(0), is_position_quoted(ln, m.start()), section=section_name)
            for m in FIXED_PATTERNS["weekdays_non_sunday"].finditer(ln):
                if is_position_in_title(m.start(), t_spans):
                    continue
                add_hit("weekdays", ln_no, m.group(0), ln, m.group(0), is_position_quoted(ln, m.start()), section=section_name)
            for m in FIXED_PATTERNS["sunday"].finditer(ln):
                if is_position_in_title(m.start(), t_spans):
                    continue
                add_hit("sunday", ln_no, "Sunday", ln, m.group(0), is_position_quoted(ln, m.start()), "factual for church", section=section_name)

            # Sentence-level checks: doubled negatives (masking titles!) + long TTS sentences (body prose)
            masked_s = mask_title_spans(ln, t_spans).strip()
            for sent, orig_sent in zip(split_sentences(masked_s), split_sentences(s)):
                negs = [m.group(0) for m in FIXED_PATTERNS["neg_marker"].finditer(sent)]
                if len(negs) >= 2:
                    add_hit(
                        "doubled_negatives",
                        ln_no,
                        " + ".join(negs[:4]),
                        orig_sent,
                        " / ".join(negs),
                        orig_sent.startswith('"') or s.startswith(">"),
                        section=section_name,
                    )
                if not in_back:
                    sw = len(re.findall(r"\b\w+(?:['-]\w+)?\b", MD_URL_TARGET_RE.sub("", orig_sent)))
                    if sw > tts_limit:
                        add_hit("tts_long_sentences", ln_no, f"{sw} words", orig_sent, f"{sw}w", False, f">{tts_limit}w breath check", section=section_name)
            if not in_back:
                clean_ln = MD_URL_TARGET_RE.sub("", ln)
                for dm in re.finditer(r"(?:—|\s--\s)([^—\n]{20,})(?:—|\s--\s)", clean_ln):
                    inner = dm.group(1).strip()
                    if re.search(r"[.!?][\"'*]*\s+[A-Z*\"']", inner):
                        continue
                    dw = len(inner.split())
                    if dw > dash_limit:
                        add_hit("long_dash_detours", ln_no, f"{dw}w dash detour", inner[:120], f"{dw}w", False, f">{dash_limit}w detour — trim or split sentence", section=section_name)

            # Configurable rule categories (including `lone`, `ledger`, `canonical_do_not_write`)
            for cat_name, compiled in compiled_cats.items():
                for r, pat in compiled:
                    for m in pat.finditer(ln):
                        # Canonical do-not-write strings are ALWAYS checked even inside quotes/italics;
                        # word-level tics skip protected titles.
                        if cat_name != "canonical_do_not_write" and is_position_in_title(m.start(), t_spans):
                            continue
                        is_q = False if cat_name == "canonical_do_not_write" else is_position_quoted(ln, m.start())
                        add_hit(
                            cat_name,
                            ln_no,
                            r["term"],
                            ln,
                            m.group(0),
                            is_q,
                            r.get("note", ""),
                            section=section_name,
                        )

    # Run every pass on BOTH body AND back matter
    scan_lines(body_lines, "body")
    scan_lines(back_lines, "back_matter")

    # Cross-references: body pointers vs back-matter companion duplicates
    body_pointers: list[str] = []
    for ln_no, ln in body_lines:
        for m in FIXED_PATTERNS["pointers"].finditer(ln):
            body_pointers.append(m.group(0).strip("(* )"))
    back_companions: list[str] = []
    for ln_no, ln in back_lines:
        if "companion" in ln.lower() or "related" in ln.lower():
            back_companions.extend(FIXED_PATTERNS["italic_titles"].findall(ln))
    body_ptr_lower = {p.lower() for p in body_pointers}
    dup_companions = [c for c in back_companions if c.lower() in body_ptr_lower]

    def unquoted_count(cat: str, section_filter: str | None = None) -> int:
        return sum(
            1
            for h in sections.get(cat, [])
            if not h["quoted"]
            and not h.get("exempt")
            and (section_filter is None or h.get("section") == section_filter)
        )

    flag_cats = (
        "person_second",
        "editorial_we",
        "imperatives",
        "contrast",
        "doubled_negatives",
        "named_tics",
        "substitution_tics",
        "disguise_metaphors",
        "hard_cut_universals",
        "contronyms",
        "imputed_agents",
        "weekdays",
        "terminology",
        "canonical_do_not_write",
        "somatic_cliches",
        "unearned_monetary_metaphors",
        "throat_clearing_meta",
        "custom_watch",
    )

    counts = {
        "body_words": body_words,
        "back_matter_words": back_words,
        "person_second": unquoted_count("person_second"),
        "editorial_we": unquoted_count("editorial_we"),
        "imperatives": unquoted_count("imperatives"),
        "contrast": unquoted_count("contrast"),
        "doubled_negatives": unquoted_count("doubled_negatives"),
        "named_tics": unquoted_count("named_tics"),
        "substitution_tics": unquoted_count("substitution_tics"),
        "disguise_metaphors": unquoted_count("disguise_metaphors"),
        "house_metaphors": unquoted_count("house_metaphors"),
        "hard_cut_universals": unquoted_count("hard_cut_universals"),
        "universals": unquoted_count("universals"),
        "contronyms": unquoted_count("contronyms"),
        "imputed_agents": unquoted_count("imputed_agents"),
        "weekdays": unquoted_count("weekdays"),
        "sunday": unquoted_count("sunday"),
        "terminology": unquoted_count("terminology"),
        "canonical_do_not_write": unquoted_count("canonical_do_not_write"),
        "somatic_cliches": unquoted_count("somatic_cliches"),
        "unearned_monetary_metaphors": unquoted_count("unearned_monetary_metaphors"),
        "throat_clearing_meta": unquoted_count("throat_clearing_meta", "body"),
        "inline_credits": unquoted_count("inline_credits", "body"),
        "custom_watch": unquoted_count("custom_watch"),
        "tts_long_sentences": unquoted_count("tts_long_sentences"),
        "long_dash_detours": unquoted_count("long_dash_detours"),
        "body_pointers": len(body_pointers),
        "words_per_pointer": round(body_words / len(body_pointers)) if body_pointers else 0,
        "duplicate_back_companions": len(dup_companions),
    }
    counts["total_flags"] = sum(counts[k] for k in flag_cats)
    counts["back_matter_flags"] = sum(unquoted_count(k, "back_matter") for k in flag_cats)

    return {
        "essay_id": essay_id,
        "title": title,
        "counts": counts,
        "duplicate_back_companions": dup_companions,
        "hits": dict(sections),
    }


def discover_collection_ngrams(
    essays_bodies: list[tuple[str, str]],
    rules: dict[str, Any],
    essay_titles: list[str] | None = None,
    min_essays: int = 4,
    top_n: int = 40,
) -> list[dict[str, Any]]:
    """Find repeated 2-4 word prose phrases across >= min_essays active essays to spot emergent LLM tics."""
    ignored = {p.lower().strip() for p in (rules.get("ignored_phrases") or [])}
    title_norms = [
        " ".join(re.findall(r"[a-z]+(?:'[a-z]+)?", normalize_punct(t).lower()))
        for t in (essay_titles or [])
    ]
    existing_terms: set[str] = set()
    for cat_list in (rules.get("categories") or {}).values():
        for r in cat_list:
            for part in r["term"].lower().split("/"):
                existing_terms.add(part.strip())

    doc_freq: dict[str, set[str]] = defaultdict(set)
    total_freq: Counter[str] = Counter()

    for eid, body in essays_bodies:
        # Strip inline cross-reference title pointers `(*Essay Title*)` so prose tics surface cleanly
        prose = FIXED_PATTERNS["pointers"].sub(" ", normalize_punct(body))
        tokens = re.findall(r"[a-z]+(?:'[a-z]+)?", prose.lower())
        seen_in_doc: set[str] = set()
        for n in (2, 3, 4):
            for i in range(len(tokens) - n + 1):
                gram = tokens[i : i + n]
                non_stop = [w for w in gram if w not in STOPWORDS and len(w) >= 3]
                if not non_stop:
                    continue
                if n == 2 and (gram[0] in STOPWORDS or gram[1] in STOPWORDS):
                    continue
                phrase = " ".join(gram)
                if phrase in ignored or phrase in existing_terms:
                    continue
                if any(phrase in tn for tn in title_norms if len(phrase) >= 10):
                    continue
                total_freq[phrase] += 1
                seen_in_doc.add(phrase)
        for ph in seen_in_doc:
            doc_freq[ph].add(eid)

    candidates: list[dict[str, Any]] = []
    for ph, eids in doc_freq.items():
        if len(eids) >= min_essays:
            candidates.append(
                {
                    "phrase": ph,
                    "essay_count": len(eids),
                    "total_count": total_freq[ph],
                    "sample_essays": sorted(eids)[:6],
                }
            )
    candidates.sort(key=lambda c: (c["essay_count"], c["total_count"]), reverse=True)
    kept: list[dict[str, Any]] = []
    for c in candidates:
        if any(c["phrase"] in k["phrase"] and k["essay_count"] >= c["essay_count"] * 0.85 for k in kept):
            continue
        kept.append(c)
        if len(kept) >= top_n:
            break
    return kept


def run_collection_audit(rules: dict[str, Any]) -> dict[str, Any]:
    if MANIFEST_PATH.exists():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    else:
        sources = []
        for ep in sorted(ESSAYS_DIR.glob("*.md")):
            raw_e = ep.read_text(encoding="utf-8", errors="replace")
            tm_e = re.search(r"^#\s+(.+)$", raw_e, re.M)
            eid_e = ep.stem.split("-")[0]
            sources.append({
                "id": eid_e,
                "title": tm_e.group(1).strip() if tm_e else ep.stem,
                "slug": ep.stem,
                "local_path": ep.relative_to(ROOT).as_posix(),
            })
        manifest = {"sources": sources}
    rows: list[dict[str, Any]] = []
    bodies: list[tuple[str, str]] = []
    totals: Counter[str] = Counter()

    for s in manifest.get("sources", []):
        if s.get("status") in {"split_archived", "retired_archived"}:
            continue
        p = ROOT / s["local_path"]
        if not p.exists():
            continue
        raw = p.read_text(encoding="utf-8", errors="replace")
        res = check_essay_text(raw, rules, essay_id=s["id"], title=s["title"])
        c = res["counts"]
        for k, v in c.items():
            if isinstance(v, int):
                totals[k] += v
        rows.append(
            {
                "id": s["id"],
                "title": s["title"],
                "slug": s["slug"],
                "counts": c,
            }
        )
        body_text, offset = strip_frontmatter(raw)
        body_lines, _ = split_body_backmatter(body_text, offset)
        bodies.append((s["id"], "\n".join(ln for _, ln in body_lines)))

    rows.sort(key=lambda r: r["counts"]["total_flags"], reverse=True)
    titles = [r["title"] for r in rows]
    ngrams = discover_collection_ngrams(bodies, rules, essay_titles=titles, min_essays=5, top_n=40)
    return {
        "essay_count": len(rows),
        "totals": dict(totals),
        "essays": rows,
        "repeated_phrases": ngrams,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run deterministic §8 style self-check on essay(s)")
    parser.add_argument("target", nargs="?", help="Essay file path or ID (omit for --collection)")
    parser.add_argument("--collection", action="store_true", help="Run 67-essay heatmap & repeated-phrase discovery")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    args = parser.parse_args()

    rules = load_rules()
    if args.collection or not args.target:
        out = run_collection_audit(rules)
        if args.as_json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return
        print(f"=== Collection Style Audit ({out['essay_count']} active essays) ===")
        t = out["totals"]
        print(
            f"Body words: {t.get('body_words',0):,} | Back matter: {t.get('back_matter_words',0):,} | "
            f"Total flags: {t.get('total_flags',0):,} (back-matter flags: {t.get('back_matter_flags',0):,})"
        )
        print(
            f"  nobody/no one: {t.get('hard_cut_universals',0)} | named tics: {t.get('named_tics',0)} | "
            f"substitution tics: {t.get('substitution_tics',0)} | canonical strings: {t.get('canonical_do_not_write',0)} | "
            f"disguise: {t.get('disguise_metaphors',0)}"
        )
        print(
            f"  2nd person: {t.get('person_second',0)} | editorial we: {t.get('editorial_we',0)} | "
            f"contrast: {t.get('contrast',0)} | doubled negs: {t.get('doubled_negatives',0)} | long TTS (>50w): {t.get('tts_long_sentences',0)}"
        )
        print("\nTop 10 essays by total flags:")
        for r in out["essays"][:10]:
            c = r["counts"]
            print(
                f"  #{r['id']} ({c['total_flags']:3d} flags | sub={c['substitution_tics']} tic={c['named_tics']} "
                f"canon={c['canonical_do_not_write']} back={c['back_matter_flags']} nobody={c['hard_cut_universals']}) {r['title']}"
            )
        print("\nTop 12 cross-essay repeated phrases (emergent tic candidates):")
        for ng in out["repeated_phrases"][:12]:
            print(f"  {ng['essay_count']:2d} essays ({ng['total_count']:3d}x): \"{ng['phrase']}\"")
        return

    p = Path(args.target)
    if not p.exists():
        matches = sorted(ESSAYS_DIR.glob(f"{args.target.zfill(2)}-*.md"))
        if matches:
            p = matches[0]
        else:
            p = ROOT / args.target
    raw = p.read_text(encoding="utf-8", errors="replace")
    out = check_essay_text(raw, rules, essay_id=p.stem.split("-", 1)[0], title=p.stem)
    if args.as_json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return
    print(json.dumps(out["counts"], indent=2))


if __name__ == "__main__":
    main()
