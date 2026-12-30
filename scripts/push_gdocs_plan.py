#!/usr/bin/env python3
"""
Executes Google Doc updates staged by scripts/sync_all_surfaces.py using the
Google Antigravity `gdocs` plugin CLI (`gdocs mutate import-md --update`),
preserving Doc IDs so NotebookLM's "Sync with Google Drive" stays connected.
Also rolls "As of <Month D, YYYY>" on your collection intro Doc if configured.
"""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=str(ROOT / "build" / "gdoc_sync" / "sync_plan.json"))
    args = ap.parse_args()

    plan_path = Path(args.plan)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))

    for job in plan.get("gdoc_jobs", []):
        if not job.get("doc_id") or job["doc_id"].startswith("YOUR_"):
            print(f"Skipping [{job['key']}]: placeholder doc_id ({job.get('doc_id')})")
            continue
        cmd = [
            "gdocs", "mutate", "import-md", job["md_path"],
            "--update", job["doc_id"],
            "--title", job["title"],
        ]
        print(f"Updating Google Doc [{job['key']}] ({job['title']})...")
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(r.stdout.strip())
        if r.returncode != 0:
            print("STDERR:", r.stderr.strip())
            raise SystemExit(r.returncode)

    intro = plan.get("intro_doc")
    human_date = plan.get("human_date")
    if intro and human_date and intro.get("doc_id") and not intro["doc_id"].startswith("YOUR_"):
        sed_path = plan_path.parent / "roll_intro_date.sed"
        sed_path.write_text(f"s/As of [A-Z][a-z]+ [0-9]+, [0-9]{{4}}/As of {human_date}/\n", encoding="utf-8")
        r_intro = subprocess.run(
            ["gdocs", "mutate", "sed", intro["doc_id"], "-f", str(sed_path), "--regex"],
            capture_output=True, text=True,
        )
        print(f"Rolled intro Doc date -> As of {human_date}:", r_intro.stdout.strip())


if __name__ == "__main__":
    main()
