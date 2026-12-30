# Personal Writing Style Guide (Starter Template)

Keep this file in the root of your repository alongside `manifest/style_rules.json` so both human editing and AI-assisted passes check the exact same rules.

## 1. Core Voice & Posture
- **Describe; do not instruct.** Essays trace real observations, mechanisms, and trade-offs rather than lecturing readers or ending with advice lists.
- **Keep person consistent.** Prefer first-person observation (*I*) or concrete third-person actors (*a manager*, *a neighbor*, *a committee*) over generic second-person (*you*) or editorial *we*.
- **Open on something real.** Start with a concrete scene, historical example, real paper, or lived experience instead of throat-clearing about what the essay will discuss.

## 2. Read-Aloud / Phone-TTS Pacing
- Keep sentences under **50 words** so drafts remain easy to follow when listening via text-to-speech.
- Break stacked clauses into shorter sentences rather than chaining semicolons and em-dashes.

## 3. Hard Taboos & Personal Tic List
Edit `manifest/style_rules.json` as you notice phrases creeping into your own drafts or AI-assisted revisions:
- **Jargon bans:** `ledger / ledgers` (use *books*, *account book*, *record*, *tally*, or *scorecard*).
- **Filler adverbs & hedges:** `cleanly`, `quietly` (unless literal low volume or hiddenness is the claim), `worth naming`, `does the work`.
- **Formulaic contrast crutches:** `not X, but Y` repeated back-to-back.
- **Stock body clichés:** `chest tightens`, `knot in my stomach`.
- **Meta throat-clearing:** `In this essay, I will explore...`

## 4. Titles Are Names
- Never alter an essay's title when sweeping body prose.
- Cross-references to other essays in italics (for example, *Keeping One Source of Truth*) are automatically turned into hyperlinks by `scripts/build_blyg.py`.

## 5. Verification Gate
Run the deterministic linter before syncing or publishing:
```bash
python3 scripts/style_check.py --collection
```
