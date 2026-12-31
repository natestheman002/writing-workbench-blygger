# Writing Workbench + Blygger

A plain-text, Git-backed writing and publishing pipeline built with **Google Antigravity**, **Google Workspace** (Google Docs, Google Drive, NotebookLM), an optional **home workstation**, and **[Blygger](https://blygger.org/)** on **GitHub Pages** (free static hosting; works on a Free personal Google Antigravity plan for light weekly use, or a paid Google AI Pro/Ultra plan for heavy multi-essay batch passes).

I put this starter repository together so anyone managing a growing library of essays or working drafts can see how the pieces fit together and copy the workflow—starting small on a regular laptop in about 20 minutes, or scaling up to 100+ interconnected essays with local search and self-hosted tools.

---

## Why I Built It This Way

Once a writing collection passes a few dozen essays, three friction points show up fast:

1. **Copy-paste drift:** An essay gets edited in one app, while the phone reading copy, the NotebookLM copy, and the published web page fall out of sync.
2. **Style drift across revisions:** Remembering personal style rules—voice consistency, banned jargon, or keeping sentences short enough for phone text-to-speech—is tedious by hand and unreliable if left solely to an AI's memory.
3. **Feed vs. library:** Traditional newsletter platforms flatten an interconnected body of work into a reverse-chronological river. Readers lose the map of how essays connect to each other.

The fix is keeping **one canonical source of truth in plain Markdown + Git**, running a **deterministic Python style check** before anything ships, and generating every downstream surface automatically from those same files.

---

## Cost & Google Antigravity Plan Requirements

- **Always `$0/month` (no paid subscription required):** GitHub Pages hosting and GitHub Actions on public repositories, Python (`build_blyg.py` and `style_check.py`), a personal Google Account for Google Docs/Drive and NotebookLM, and `webmention.io` for incoming transclusion pings. Every script in this repository also runs standalone from a normal terminal without any AI agent at all.
- **Google Antigravity Free (personal Google Account):** Includes the Antigravity App/CLI, core Gemini models (`Gemini Helium` and `Gemini Hydrogen`), agent workflows, and Google Docs/Drive plugins under a **weekly rate limit**—enough for light, steady writing, occasional edits, and syncing a few essays per week.
- **Paid Google AI Pro / Google AI Ultra (or an optional local LLM):** Recommended if you run **large parallel batch passes** across dozens of essays at once (such as whole-archive style sweeps), since paid plans refresh quota every **5 hours** with higher weekly limits and unlock frontier models (`Gemini Neon`, `Gemini Carbon`, and `Orchestrator`). See [antigravity.google/docs/plans](https://antigravity.google/docs/plans) for current tiers and limits.

---

## Architecture at a Glance

```mermaid
flowchart LR
    G["Canonical Git Repo<br/>essays/*.md + published/*.md<br/>STYLE_GUIDE.md"]
    A["Google Antigravity<br/>Batch editing, style checks,<br/>orchestration"]
    W["Optional Home Workstation<br/>Local LanceDB semantic search,<br/>local LLM distillation,<br/>self-hosted Blygger Studio"]
    D["Google Workspace<br/>Compiled Google Docs (for NotebookLM)<br/>+ Drive .txt files (for phone TTS)"]
    B["Static Blygger 0.4 Site<br/>GitHub Pages ($0/mo)<br/>blyg.json + feed.xml +<br/>auto cross-links & backlinks"]

    A <--> G
    W <--> G
    G -->|scripts/sync_all_surfaces.py| D
    G -->|scripts/build_blyg.py| B
    D -->|Sync with Google Drive| N["NotebookLM<br/>Search & listen across<br/>the entire archive"]
```

---

## How the Five Pieces Work Together

### 1. Plain Markdown + Git (Single Source of Truth)
Every working draft (`essays/01-title.md`) and archived published essay (`published/P01-title.md`) lives as plain text in Git. Nothing is locked inside a proprietary database, every revision is reversible, and every downstream format can be regenerated in seconds.

### 2. Deterministic Style Gate (`STYLE_GUIDE.example.md` + `scripts/style_check.py`)
Instead of asking an AI to "remember" writing rules, personal habits and banned phrases live in `manifest/style_rules.json` and get checked deterministically by `scripts/style_check.py`:
- Flags banned jargon, stock metaphors, contrast crutches, and throat-clearing.
- Flags sentences over 50 words so drafts stay comfortable to listen to via phone text-to-speech.
- Protects essay titles and direct quotes from false positives.

### 3. Google Antigravity + Google Workspace (`gdocs` / `gdrive` + NotebookLM)
Working through **Google Antigravity** lets me run structured batch passes across dozens of essays at once (sweeping a specific tic, checking cross-references, or drafting a new essay against the existing archive).

To keep **Google Workspace** and **NotebookLM** connected without manual re-uploading:
- **Compiled Google Docs for NotebookLM:** NotebookLM syncs natively with Google Docs (unlike static `.txt` uploads). `scripts/sync_all_surfaces.py` compiles essays into multi-essay Google Docs (for example, 20–25 drafts per volume), places a **clickable Blygger Table of Contents** at the top of each Doc, and updates the exact existing Google Doc IDs in place via Antigravity's `gdocs` plugin (`scripts/push_gdocs_plan.py`). Inside NotebookLM, one click on **Sync with Google Drive** pulls in every change.
- **Plain `.txt` copies for phone listening:** The same sync script writes clean, frontmatter-free `.txt` files into a synced Google Drive folder for phone TTS apps.
- **Automatic date rolling:** Editing and syncing an essay automatically updates its local calendar date (`*YYYY-MM-DD*`), updates the compiled Google Doc headers, and rolls the `"As of <Month Day, Year>"` date on the collection's introduction Google Doc.

### 4. Blygger (`blygger.org`) on GitHub Pages (`$0/month`)
**[Blygger](https://blygger.org/)** is an open, decentralized publishing protocol built on static files and RSS (`blyg.json`, `feed.xml`, versioned item JSON, and immutable pinned snapshots). It bridges chronological feed time and versioned living-essay history—a natural fit for essays that evolve over time.

`scripts/build_blyg.py` (zero external dependencies—pure Python 3 standard library) compiles your Markdown files directly into a **Blygger 0.4** static site featuring:
- **Protocol compliance:** `blyg.json` manifest, valid RSS 2.0 `feed.xml` with the `https://blygger.org/ns/0.1` namespace, `items/index.json`, `items/{id}.json` with `sha256:` content hashes, and pinned `v1` HTML/JSON snapshots.
- **Automatic hypertext cross-links:** Any italicized mention of another essay's title automatically turns into a working link to that essay.
- **Automatic backlinks ("Referenced by"):** Every essay page lists all other essays in the collection that link to it.
- **Clean book-style typography:** Warm light mode, automatic dark mode, zero cookies, zero trackers.

Push the repository to a free GitHub account (`yourname.github.io`), and `.github/workflows/pages.yml` builds and publishes the static Blyg automatically on every push.

### 5. Optional: Home Workstation & Self-Hosted Blygger Studio
You **do not** need extra hardware to copy this setup—everything above runs on a single laptop with a free GitHub account.

If you already run home hardware and want to scale further, two optional upgrades slot right into this same layout:
- **Local Workstation (Semantic Search & Local LLM):** Running a local vector index (such as LanceDB with CPU embeddings) and a local open-weight model via MCP keeps heavy log reads, overlap checks, and semantic queries across 100+ essays fast and local without spending cloud tokens.
- **Always-On Home Node Running [Blygger Studio](https://github.com/blygger/blygger-studio):** Running the official Blygger Studio client as a background `systemd` service on a home Linux box (reachable privately over Tailscale) gives you a mobile web editor, RSS subscriptions to other blygs in the Thicket, and a built-in MCP/REST API—while GitHub Pages (or Cloudflare Workers) serves the public site.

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

# 3. Preview locally in your browser
python3 -m http.server 8080 --directory dist_blyg
```

Open `http://127.0.0.1:8080/` in your browser. Click between the two sample essays to see automatic cross-links, backlinks, pinned `v1` snapshots, `feed.xml`, and `blyg.json`.

### Step 2: Replace the Samples With Your Own Essays
1. Add your Markdown essays to `essays/` (or `published/`) using the format:
   ```markdown
   # Your Essay Title

   *2026-12-30*

   *A one-sentence summary or dek.*

   ---

   Your prose starts here...
   ```
2. Update `blyg_manifest.json` with your own `origin` (`https://yourname.github.io/`), author name, and list of essays.
3. Customize `STYLE_GUIDE.example.md` (rename to `STYLE_GUIDE.md`) and `manifest/style_rules.json` with the specific writing tics and jargon you want caught automatically.

### Step 3: Publish Free on GitHub Pages
1. Create a public GitHub repository named `yourname.github.io` (GitHub Free includes free Pages and Actions on public repos).
2. In the repo's **Settings → Pages**, set Source to **GitHub Actions**.
3. Copy `examples/github-pages.yml` to `.github/workflows/pages.yml` and push your `main` branch—GitHub Actions runs `scripts/build_blyg.py` and deploys your live Blyg to `https://yourname.github.io/`.

### Step 4: Connect Google Antigravity + Google Workspace + NotebookLM (Optional)
1. Enable the official **Google Docs (`gdocs`)** and **Google Drive (`gdrive`)** plugins in **Google Antigravity**.
2. Create one or more empty Google Docs in Drive (to act as your NotebookLM sync volumes) and copy their Doc IDs from their URLs.
3. Copy `manifest/sync_targets.example.json` to `manifest/sync_targets.json` and fill in your Doc IDs, timezone, and optional local `.txt` export folder.
4. Whenever you finish an edit, run:
   ```bash
   python3 scripts/sync_all_surfaces.py --changed
   python3 scripts/push_gdocs_plan.py
   ```
5. Import those Google Docs into **NotebookLM** once; after future edits, click **Sync with Google Drive** inside NotebookLM to pull in the latest versions (including the clickable Blygger Table of Contents at the top of each Doc).

---

## Repository Contents

| Path | Purpose |
|---|---|
| `scripts/build_blyg.py` | Zero-dependency Blygger 0.4 static site generator (HTML, `blyg.json`, `feed.xml`, cross-links, backlinks, pinned snapshots) |
| `scripts/style_check.py` | Read-only deterministic Style Guide & TTS linter |
| `scripts/sync_all_surfaces.py` | Unified sync: date rolling → style gate → `.txt` export → compiled Google Doc Markdown → Blyg rebuild |
| `scripts/push_gdocs_plan.py` | Pushes staged compiled Markdown into existing Google Docs via Antigravity's `gdocs` CLI |
| `STYLE_GUIDE.example.md` | Starter human-readable style guide |
| `manifest/style_rules.json` | Machine-checked tic/jargon/TTS rules |
| `manifest/sync_targets.example.json` | Template mapping essays to Google Docs and export folders |
| `blyg_manifest.json` | Declarative list of essays to publish to your Blyg |
| `examples/github-pages.yml` | GitHub Actions workflow for automatic GitHub Pages publishing |
| `essays/01-*.md`, `02-*.md` | Two sample essays wired together to verify the build out of the box |

---

## Credits & Protocol Links
- **[Blygger Protocol](https://blygger.org/)** and **[Blygger Studio](https://github.com/blygger/blygger-studio)**
- Built and maintained with **Google Antigravity**, **Google Workspace**, and **GitHub Pages**
- License: MIT
