#!/usr/bin/env python3
"""
Real-time local Blyg preview server (zero-cache, auto-rebuilds on .md changes).

Run directly for instant local preview:
    python3 scripts/serve_live_blyg.py --host 127.0.0.1 --port 8788

Or expose privately to your phone/laptop over HTTPS with Tailscale Serve:
    python3 scripts/serve_live_blyg.py --host 0.0.0.0 --port 8788 \
        --manifest blyg_manifest.json \
        --origin https://your-machine.your-tailnet.ts.net
    tailscale serve --bg --https=443 http://127.0.0.1:8788
"""
import argparse
import http.server
import shutil
import socketserver
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_LOCK = threading.Lock()
LAST_MTIME = 0.0


def latest_source_mtime(manifest_name: str) -> float:
    newest = 0.0
    for pattern in ("notes/*.md", "essays/*.md", "published/*.md", manifest_name, "scripts/build_blyg.py"):
        for p in ROOT.glob(pattern):
            try:
                mt = p.stat().st_mtime
                if mt > newest:
                    newest = mt
            except OSError:
                pass
    return newest


def ensure_fresh_build(manifest_name: str, out_dir: Path, origin: str) -> None:
    global LAST_MTIME
    newest = latest_source_mtime(manifest_name)
    if out_dir.exists() and (out_dir / "index.html").exists() and newest <= LAST_MTIME:
        return
    with BUILD_LOCK:
        newest = latest_source_mtime(manifest_name)
        if out_dir.exists() and (out_dir / "index.html").exists() and newest <= LAST_MTIME:
            return
        t0 = time.time()
        subprocess.run(
            [
                "python3",
                str(ROOT / "scripts/build_blyg.py"),
                "--root",
                str(ROOT),
                "--manifest",
                manifest_name,
                "--origin",
                origin,
                "--out",
                str(out_dir),
            ],
            cwd=str(ROOT),
            check=True,
        )
        # Optional PWA assets (drop manifest.webmanifest + icons in assets_pwa/ to install as a phone app icon)
        assets = ROOT / "assets_pwa"
        if assets.exists():
            for fn in ("manifest.webmanifest", "icon-192.png", "icon-512.png"):
                src = assets / fn
                if src.exists():
                    shutil.copy2(src, out_dir / fn)
            pwa_tags = (
                '  <link rel="manifest" href="/manifest.webmanifest">\n'
                '  <link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png">\n'
                '  <link rel="apple-touch-icon" href="/icon-192.png">\n'
                '  <meta name="theme-color" content="#182230">\n'
                '</head>'
            )
            for hf in out_dir.rglob("*.html"):
                ht = hf.read_text(encoding="utf-8", errors="ignore")
                if "manifest.webmanifest" not in ht and "</head>" in ht:
                    hf.write_text(ht.replace("</head>", pwa_tags, 1), encoding="utf-8")
        LAST_MTIME = newest
        print(f"[live-blyg] Rebuilt {out_dir} in {time.time() - t0:.2f}s", flush=True)


def make_handler(manifest_name: str, out_dir: Path, origin: str):
    class LiveBlygHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(out_dir), **kwargs)

        def do_GET(self):
            clean_path = self.path.split("?", 1)[0]
            if not clean_path.endswith((".css", ".js", ".ico", ".png", ".jpg", ".svg")):
                try:
                    ensure_fresh_build(manifest_name, out_dir, origin)
                except Exception as exc:
                    print(f"[live-blyg] Rebuild warning: {exc}", flush=True)
            super().do_GET()

        def end_headers(self):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            super().end_headers()

        def log_message(self, fmt, *args):
            pass

    return LiveBlygHandler


def main() -> None:
    ap = argparse.ArgumentParser(description="Real-time zero-cache local Blyg preview server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8788)
    ap.add_argument("--manifest", default="blyg_manifest.json")
    ap.add_argument("--origin", default=None, help="Origin URL (e.g. https://your-box.your-tailnet.ts.net)")
    ap.add_argument("--out", default=str(ROOT / "dist_blyg_local"))
    args = ap.parse_args()

    origin = args.origin or f"http://{args.host}:{args.port}"
    out_dir = Path(args.out)
    ensure_fresh_build(args.manifest, out_dir, origin)

    class ReusableTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True

    handler = make_handler(args.manifest, out_dir, origin)
    with ReusableTCPServer((args.host, args.port), handler) as httpd:
        print(f"[live-blyg] Serving {out_dir} on http://{args.host}:{args.port} (origin={origin})", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
