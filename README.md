# Writing Workbench + Blygger

A plain-text, Git-backed writing and publishing pipeline built with **Google Antigravity**, **Google Workspace** (Google Docs, Google Drive, NotebookLM), an optional **home workstation + Tailscale live preview**, and **[Blygger](https://blygger.org/)** on **GitHub Pages** (free static hosting; works on a Free personal Google Antigravity plan for light weekly use, or a paid Google AI Pro/Ultra plan for heavy multi-essay batch passes).

I put this starter repository together so anyone managing a growing library of essays or working drafts can see how the pieces fit together and copy the workflow—starting small on a regular laptop in about 20 minutes, or scaling up to 100+ interconnected essays with local search, a real-time private Tailscale preview, and synced NotebookLM links.

---

## Why I Built It This Way

When I first shared this project, a reader's comment reminded me of a useful name for making working notes public: a **"third brain."** A **first brain** thinks in real time. A **second brain**—popularized by Tiago Forte in *[Building a Second Brain](https://www.goodreads.com/book/show/59616977-building-a-second-brain)*—collects private notes so a writer can revisit them, connect them, and catch drift over time. Elsewhere online, **"third brain"** usually means an AI layer sorting a private vault for its owner. Here it goes one step further: **propping the workshop door open** so distilled working drafts sit in plain text beside published essays, with the whole compiled archive wired into public, synced **NotebookLM** notebooks—replicating the queryable-archive experience Venkatesh Rao built with `vgr_zirp` on [ribbonfarm.com](https://ribbonfarm.com/) without building or hosting a custom chatbot backend. Any visitor can inspect the joints, ask questions across the library, or browse individual cross-linked essays directly—and carry off whatever helps them, whether the author's name stays attached or they make it their own.

Once a writing collection passes a few dozen essays, three friction points show up fast:

1. **Copy-paste drift:** An essay gets edited in one app, while the phone reading copy, the NotebookLM copy, and the published web page fall out of sync.
2. **Style drift across revisions:** Remembering personal style rules—voice consistency, banned jargon, inline bio/credit clutter, or keeping sentences short enough for phone text-to-speech—is tedious by hand and unreliable if left solely to an AI's memory.
3. **Feed vs. library (and deploy lag):** Traditional newsletter platforms flatten an interconnected body of work into a reverse-chronological river, while public static hosts always lag slightly behind active edits.

The fix is keeping **one canonical source of truth in plain Markdown + Git**, running a **deterministic Python style check** before anything ships, and generating **both** a public GitHub Pages Blyg and an always-current private local preview directly from those same files.

---

## Cost & Google Antigravity Plan Requirements

- **Always `$0/month` (no paid subscription required):** GitHub Pages hosting and GitHub Actions on public repositories, Python (`build_blyg.py`, `serve_live_blyg.py`, and `style_check.py`), a personal Google Account for Google Docs/Drive and NotebookLM, Tailscale Personal (for private HTTPS preview on your phone/laptop), and `webmention.io` for incoming transclusion pings. Every script in this repository also runs standalone from a normal terminal without any AI agent at all.
- **Google Antigravity Free (personal Google Account):** Includes the Antigravity App/CLI, core Gemini models (`Gemini Helium` and `Gemini Hydrogen`), agent workflows, and Google Docs/Drive plugins under a **weekly rate limit**—enough for light, steady writing, occasional edits, and syncing a few essays per week.
- **Paid Google AI Pro / Google AI Ultra (or an optional local LLM):** Recommended if you run **large parallel batch passes** across dozens of essays at once (such as whole-archive style sweeps), since paid plans refresh quota every **5 hours** with higher weekly limits and unlock frontier models (`Gemini Neon`, `Gemini Carbon`, and `Orchestrator`). See [antigravity.google/docs/plans](https://antigravity.google/docs/plans) for current tiers and limits.

---

## Architecture at a Glance

```mermaid
flowchart LR
    G["Canonical Git Repo<br/>essays/*.md + published/*.md<br/>STYLE_GUIDE.md + blyg_manifest.json"]
    A["Google Antigravity<br/>Batch editing, style checks,<br/>orchestration"]
    W["Optional Home Workstation<br/>Local semantic search,<br/>local LLM distillation,<br/>self-hosted Blygger Studio"]
    D["Google Workspace<br/>Compiled Google Docs (for NotebookLM)<br/>+ Drive .txt files (for phone TTS)"]
    B["Public Static Blygger 0.4<br/>GitHub Pages ($0/mo)<br/>blyg.json + feed.xml +<br/>cross-links + Webmentions"]
    T["Real-Time Local Preview<br/>scripts/serve_live_blyg.py<br/>Zero-cache auto-rebuild over<br/>Tailscale HTTPS (installable PWA)"]

    A <--> G
    W <--> G
    G -->|scripts/sync_all_surfaces.py| D
    G -->|scripts/build_blyg.py --origin public| B
    G -->|auto-rebuild on .md save| T
    D -->|Sync with Google Drive| N["Google NotebookLM<br/>Search & ask questions<br/>linked from Blyg intros"]
    N -.->|linked in Start Here / Drafts / Published / Archive| B
```

---

## How the Six Pieces Work Together

### 1. Plain Markdown + Git (Single Source of Truth)
Every working draft (`essays/01-title.md`) and archived published essay (`published/P01-title.md`) lives as plain text in Git. Nothing is locked inside a proprietary database, every revision is reversible, and every downstream format can be regenerated in seconds.

### 2. Deterministic Style Gate (`STYLE_GUIDE.example.md` + `scripts/style_check.py`)
Instead of asking an AI to "remember" writing rules, personal habits and banned phrases live in `manifest/style_rules.json` and get checked deterministically by `scripts/style_check.py`:
- Flags banned jargon, stock metaphors, contrast crutches, rhetorical word-count drumrolls (`"in seven words"`), inline bio/credit stacks, and long mid-sentence em-dash detours.
- Flags long sentences so drafts stay comfortable to listen to via phone text-to-speech.
- Protects essay titles and direct quotes from false positives.

### 3. Google Antigravity + Google Workspace (`gdocs` / `gdrive` + NotebookLM)
Working through **Google Antigravity** lets you run structured batch passes across dozens of essays at once (sweeping a specific tic, checking cross-references, or drafting a new essay against the existing archive).

To keep **Google Workspace** and **NotebookLM** connected without manual re-uploading:
- **Compiled Google Docs for NotebookLM:** NotebookLM syncs natively with Google Docs (unlike static `.txt` uploads). `scripts/sync_all_surfaces.py` compiles essays into multi-essay Google Docs (for example, 20–25 drafts per volume), places a **clickable Blygger Table of Contents** at the top of each Doc, and updates the exact existing Google Doc IDs in place via Antigravity's `gdocs` plugin (`scripts/push_gdocs_plan.py`). Inside NotebookLM, one click on **Sync with Google Drive** pulls in every change.
- **Plain `.txt` copies for phone listening:** The same sync script writes clean, frontmatter-free `.txt` files into a synced Google Drive folder for phone TTS apps.
- **Automatic date rolling:** Editing and syncing an essay automatically updates its local calendar date (`*YYYY-MM-DD*`), updates the compiled Google Doc headers, and rolls the `"As of <Month Day, Year>"` date on the collection's introduction Google Doc.

### 4. Dual-Origin Blygger 0.4 (`scripts/build_blyg.py`) on GitHub Pages (`$0/month`)
**[Blygger](https://blygger.org/)** is an open, decentralized publishing protocol built on static files and RSS (`blyg.json`, `feed.xml`, versioned item JSON, and immutable pinned snapshots). It bridges chronological feed time and versioned living-essay history—a natural fit for essays that evolve over time.

`scripts/build_blyg.py` (zero external dependencies—pure Python 3 standard library) compiles your Markdown files into a **Blygger 0.4 (Level 2)** static site featuring:
- **Protocol compliance & directory readiness:** `blyg.json` manifest, valid RSS 2.0 `feed.xml` with the `https://blygger.org/ns/0.1` namespace, `items/index.json`, `items/{id}.json` with `sha256:` content hashes, and pinned `v1` HTML/JSON snapshots—ready to list directly in the public directory at [`blygger.com`](https://blygger.com/).
- **Automatic hypertext cross-links, hover previews, & link graph (`preview.js` + JSON-LD):**
  - Both italicized essay-title mentions and explicit `https://<your-origin>/f/<slug>/` links automatically convert into relative `xref` links (so clicks stay inside whichever origin you are browsing—public GitHub Pages or private Tailscale preview!) and populate programmatic two-way **`References in this essay`** (outgoing) and **`Referenced by`** (incoming) boxes underneath every essay.
  - **Internal vs. external link clarity:** Internal essay links render with a **dashed underline** and carry build-time preview metadata so desktop hover (or keyboard focus) opens a lightweight, zero-fetch preview card (`preview.js`) showing the linked essay's title, dek, badge, and read time (while phone taps follow the link normally). External links render with a **solid underline** and subtle `↗`.
  - **Multi-part threads (`/t/<id>/`), `![[id]]` transclusions, & 26-char IDs:** Mark any item `"kind": "thread"` in `blyg_manifest.json` to publish it at `/t/<id>/` with `<blyg:kind>thread</blyg:kind>`. Use `[[id]]` (or `[[id | label]]`) for inline bracket links and own-line `![[id]]` to transclude another fragment inline with provenance and automatic backlinks. Run `python3 scripts/build_blyg.py --new-id` to generate a standard 26-character Crockford base32 ID (`01k...`) for full native Blygger Studio interoperability while keeping long-form essays on readable slugs.
  - **Topic-sliced public hoppers (`/h/{slug}/` + `/h/{slug}/feed.xml`, Blygger 0.4 §6.1 & §13.5):** Define thematic bins in a single plain-text `hoppers.json` without mutating any essay file or `items/*.json`. Bins with `"public": false` stay strictly private triage lists; flipping `"public": true` generates a static curation page at `/h/{slug}/` (supporting both your own essays and attributed external links, plus optional NotebookLM prompt questions), a plain RSS 2.0 topic feed at `/h/{slug}/feed.xml` (ordered newest-joined first, strictly zero `blyg:` namespace), and the optional `"hoppers"` array in `blyg.json`.
  - **Machine-readable citation graph:** Every `items/<slug>.json` includes `"links"` and `"transclusions"` arrays of internal references, and every page embeds `application/ld+json` (`schema.org` + `dcterms:references`) for search engines and personal knowledge graphs.
- **Split Navigation & Bridge Essays (`Start Here`, `Drafts`, `Published`, `Archive`):** Once a collection grows past 12 essays, `build_blyg.py` automatically enables split navigation with client-side search filtering:
  - Set `"featured": true` on a small number of entry pairs to keep **Start Here** uncluttered.
  - Set `"role": "bridge"` on any published essays that connect your archive to your working drafts—they automatically appear in a top **Bridge Essays** spotlight on `/published/` without crowding your homepage.
- **Synced Google NotebookLM intro links:** Set optional `"notebooklm_drafts_url"` and `"notebooklm_published_url"` in `blyg_manifest.json` to place clickable NotebookLM search links right inside the intro header of **Start Here**, **Drafts**, **Published**, and **Archive**.
- **Scannable summary-card essay feed (`items/*.json` + `feed.xml`) + separate `/notes/feed.xml`:**
  - **Essays (`> 350` words by default, configurable via `"feed_card_word_threshold"`):** Every `/f/<slug>/` page and pinned `/f/<slug>/v1/` snapshot keeps **100% full essay text**, while both Level-2 `items/<slug>.json` (which Blygger Studio reads) and `feed.xml` emit crisp **~95–145 word summary cards** (title, dek, opening 1–2 paragraphs, and a bold **`Read the full essay (X min read · Y words) →`** link back to GitHub Pages). Subscribers see readable cards instead of multi-thousand-word walls of text.
  - **Short notes (`notes/*.md` with `"role": "note"`):** Kept cleanly separated from `items/index.json` and the main `feed.xml` so short notes never crowd the essay feed—published in full on `/notes/` with their own standalone RSS feed at `/notes/feed.xml`.
- **Webmention.io, `rel="me"`, & custom top-nav links:** Set optional `"webmention_endpoint"`, `"author_links"`, and `"nav_links"` (e.g., Substack or LinkedIn) in `blyg_manifest.json` to emit `<link rel="webmention">`, `<link rel="me">`, the `webmention-render` widget, and external links in the top header.

### 5. Real-Time Private Local Preview Over Tailscale (`scripts/serve_live_blyg.py`)
Public GitHub Pages deployments always take ~15–60 seconds (and only update when you commit and push). When you are actively revising drafts and want to read or listen to the live copy immediately on your phone or desktop, `scripts/serve_live_blyg.py` solves that cleanly:
- **Auto-rebuild on save, zero browser cache:** On each page load, `serve_live_blyg.py` checks file mtimes across `essays/*.md`, `published/*.md`, your manifest, and `scripts/build_blyg.py`. If anything changed on disk, it runs `build_blyg.py --origin <your-local-origin> --out dist_blyg_local` in under a second and serves every response with `Cache-Control: no-store`.
- **Private HTTPS on your phone via Tailscale Serve:** Run `serve_live_blyg.py` in the background (e.g., as a `systemd` user service in WSL2/Linux on port `8788`) and expose it strictly to your own devices with:
  ```bash
  tailscale serve --bg --https=443 http://127.0.0.1:8788
  ```
- **Installable phone app icon (PWA):** Drop a `manifest.webmanifest`, `icon-192.png`, and `icon-512.png` into `assets_pwa/` and `serve_live_blyg.py` automatically injects the PWA tags into `dist_blyg_local/`, letting you tap **"Add to Home Screen"** on Android/iOS for one-tap access to your live local archive.
- **Zero origin clash (+ optional private Studio shortcut):** Because `dist_blyg_local` is built with `--origin https://your-machine.your-tailnet.ts.net` while `dist_blyg` is built with `--origin https://yourname.github.io`, your public site stays strictly on GitHub Pages while your private preview stays strictly on Tailscale—with working relative cross-links on both. Pass optional `--studio-url https://your-studio-host/studio` to inject a private **Blygger Studio** link into your local top navigation bar without ever touching the public GitHub Pages build.

### 6. Optional: Home Workstation & Self-Hosted Blygger Studio
You **do not** need extra hardware to copy this setup—everything above runs on a single laptop with a free GitHub account. If you already run home hardware and want to scale further:
- **Local Workstation (Semantic Search & Local LLM):** Running a local vector index (such as LanceDB) and a local open-weight model via MCP keeps heavy reads, overlap checks, and semantic queries across 100+ essays fast and local without spending cloud tokens.
- **Always-On Home Node Running [Blygger Studio](https://github.com/blygger/blygger-studio):** Running Blygger Studio as a background `systemd` service over Tailscale gives you a private feed reader for following other blygs in the Thicket—while GitHub Pages serves your public static Blyg.

---

## Copy This Setup in 20 Minutes (Laptop-Only Quickstart)

### Step 1: Clone and Test Locally (2 minutes)
Requires **Python 3.10+** (no `pip install` needed).

```bash
git clone https://github.com/natestheman002/writing-workbench-blygger.git my-writing-workbench
cd my-writing-workbench

# 1. Run the deterministic style check on the sample essays
python3 scripts/style_check.py --collection

# 2. Build the static Blygger 0.4 site
python3 scripts/build_blyg.py --manifest blyg_manifest.json --out dist_blyg

# 3. Preview live in your browser (auto-rebuilds whenever you edit a .md file!)
python3 scripts/serve_live_blyg.py --host 127.0.0.1 --port 8788
```

Open `http://127.0.0.1:8788/` in your browser. Click between the two sample essays to see automatic cross-links, backlinks, pinned `v1` snapshots, `feed.xml`, and `blyg.json`—and edit either Markdown file, then hit refresh to see the live rebuild.

### Step 2: Replace the Samples With Your Own Essays
1. Add your Markdown essays to `essays/` (or `published/`) using the format:
   ```markdown
   # Your Essay Title

   *2026-12-31*

   *A one-sentence summary or dek.*

   ---

   Your prose starts here...
   ```
2. Update `blyg_manifest.json` with your own `origin` (`https://yourname.github.io/`), `author_name`, optional `webmention_endpoint`, optional `notebooklm_drafts_url` / `notebooklm_published_url`, and list of essays (`featured: true` for Start Here pairs; `role: "bridge"` for published bridge hubs).
3. Customize `STYLE_GUIDE.example.md` (rename to `STYLE_GUIDE.md`) and `manifest/style_rules.json` with the specific writing tics and jargon you want caught automatically.

### Step 3: Publish Free on GitHub Pages
1. Create a public GitHub repository named `yourname.github.io` (GitHub Free includes free Pages and Actions on public repos).
2. In the repo's **Settings → Pages**, set Source to **GitHub Actions**.
3. Copy `examples/github-pages.yml` to `.github/workflows/pages.yml` and push your `main` branch—GitHub Actions runs `scripts/build_blyg.py` and deploys your live Blyg to `https://yourname.github.io/`.
4. When you're ready for others to discover your blyg, paste `https://yourname.github.io/` into **[blygger.com](https://blygger.com/)**.

### Step 4: Connect Google Antigravity + Google Workspace + NotebookLM (Optional)
1. Enable the official **Google Docs (`gdocs`)** and **Google Drive (`gdrive`)** plugins in **Google Antigravity**.
2. Create one or more empty Google Docs in Drive (to act as your NotebookLM sync volumes) and copy their Doc IDs from their URLs.
3. Copy `manifest/sync_targets.example.json` to `manifest/sync_targets.json` and fill in your Doc IDs, timezone, and optional local `.txt` export folder.
4. Whenever you finish an edit, run:
   ```bash
   python3 scripts/sync_all_surfaces.py --changed
   python3 scripts/push_gdocs_plan.py
   ```
5. Import those Google Docs into **NotebookLM** once, share or copy the notebook URLs into `blyg_manifest.json` (`notebooklm_drafts_url` / `notebooklm_published_url`), and click **Sync with Google Drive** inside NotebookLM after future edits.

---

## Repository Contents

| Path | Purpose |
|---|---|
| `scripts/build_blyg.py` | Zero-dependency Blygger 0.4 static site generator (summary-card `items/*.json` + `feed.xml`, full `/f/<slug>/` pages, separate `/notes/feed.xml`, dual-origin relative cross-links, backlinks, pinned snapshots, Bridge Essays spotlight, NotebookLM intros, Webmention.io) |
| `scripts/serve_live_blyg.py` | Zero-cache, auto-rebuilding local preview server (ideal behind `tailscale serve` as an installable phone PWA, with optional private `--studio-url` nav injection) |
| `scripts/style_check.py` | Read-only deterministic Style Guide & TTS linter |
| `scripts/sync_all_surfaces.py` | Unified sync: date rolling → style gate → `.txt` export → compiled Google Doc Markdown → Blyg rebuild |
| `scripts/push_gdocs_plan.py` | Pushes staged compiled Markdown into existing Google Docs via Antigravity's `gdocs` CLI |
| `STYLE_GUIDE.example.md` | Starter human-readable style guide |
| `manifest/style_rules.json` | Machine-checked tic/jargon/inline-credit/TTS rules |
| `manifest/sync_targets.example.json` | Template mapping essays to Google Docs and export folders |
| `blyg_manifest.json` | Declarative site config (origin, summary-card threshold, bridges, featured pairs, Webmention, NotebookLM links) and item list |
| `hoppers.json` | Optional plain-text many-to-many topic hoppers (`"public": false` stays private; `"public": true` builds `/h/{slug}/` + `/h/{slug}/feed.xml` + `blyg.json` `hoppers[]`) |
| `examples/github-pages.yml` | GitHub Actions workflow for automatic GitHub Pages publishing |
| `essays/01-*.md`, `02-*.md` | Two sample essays wired together to verify the build out of the box |
| `notes/N01-*.md`, `T01-*.md` | Sample short note and 26-char `/t/` thread demonstrating `/notes/feed.xml`, `[[id]]` links, and `![[id]]` transclusion |

---

## Credits & Protocol Links
- **[Blygger Protocol](https://blygger.org/)**, **[Blygger Directory](https://blygger.com/)**, and **[Blygger Studio](https://github.com/blygger/blygger-studio)**
- Inspired by **Ivo Velitchkov's** GitHub-hosted static blyg ([velitchkov.eu/blyg/](https://velitchkov.eu/blyg/)) and [`blygoth`](https://github.com/kvistgaard/blygoth)—showing that a full static Blyg works cleanly on GitHub Pages without Cloudflare Workers, and inspiring the dashed internal-link styling, zero-fetch `preview.js` hover cards, and embedded JSON-LD link graph
- Built and maintained with **Google Antigravity**, **Google Workspace**, **Tailscale**, and **GitHub Pages**
- License: MIT

### Blygger 0.4 §5.1 Identity vs. Readable URLs (`page`)

- Every item's protocol `id` MUST be 128 random bits encoded as 26 lowercase Crockford base32 characters (mint one with `python3 scripts/build_blyg.py --new-id` and store it once in `blyg_manifest.json`).
- Put human-readable URL names in the item's `slug` field—the generator writes readable permalinks to `page` (`f/<slug>/` or `t/<slug>/`) while emitting strictly compliant 26-char IDs across `items/index.json`, `items/<id>.json`, `feed.xml`, `links`, `transclusions`, and hopper `<guid>`s.
