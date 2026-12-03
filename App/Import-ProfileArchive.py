#!/usr/bin/env python3
"""Import an AllBrowsers-*.zip into a chosen Chromium profile."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "Core"))
import CubeRunPhysics as core  # noqa: E402

LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
APPDATA = Path(os.environ.get("APPDATA", ""))
BROWSERS = {
    "Chrome": (LOCAL / "Google" / "Chrome" / "User Data", "chrome.exe"),
    "Edge": (LOCAL / "Microsoft" / "Edge" / "User Data", "msedge.exe"),
    "Brave": (LOCAL / "BraveSoftware" / "Brave-Browser" / "User Data", "brave.exe"),
    "Opera": (APPDATA / "Opera Software" / "Opera Stable", "opera.exe"),
    "OperaGX": (APPDATA / "Opera Software" / "Opera GX Stable", "opera.exe"),
    "Vivaldi": (LOCAL / "Vivaldi" / "User Data", "vivaldi.exe"),
    "Chromium": (LOCAL / "Chromium" / "User Data", "chromium.exe"),
    "Custom": (None, None),
}

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", type=Path)
    ap.add_argument("--target", default="Custom", help="target browser (case-insensitive); choices: " + ", ".join(BROWSERS))
    ap.add_argument("--target-root", type=Path)
    ap.add_argument("--target-profile")
    ap.add_argument("--backup-root", type=Path,
                    default=Path(tempfile.gettempdir()) / "BrowserToBrowserTransferBackups")
    ap.add_argument("--source", action="append", default=None,
                    help="only import this source browser inside the zip (repeatable)")
    args = ap.parse_args()

    match = next((k for k in BROWSERS if k.lower() == args.target.lower()), None)
    if not match:
        ap.error("target must be one of: " + ", ".join(BROWSERS))
    args.target = match

    zip_path = args.zip
    if not zip_path:
        incoming = Path(__file__).resolve().parent.parent / "incoming"
        zips = sorted(incoming.glob("AllBrowsers-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not zips:
            ap.error(f"no AllBrowsers-*.zip in {incoming}; pass --zip")
        zip_path = zips[0]
    zip_path = zip_path.resolve()

    target_root = args.target_root or BROWSERS[args.target][0]
    if not target_root:
        ap.error("--target-root is required with --target Custom")
    target_root = target_root.resolve()

    state = target_root / "Local State"
    if not state.exists():
        ap.error(f"missing {state}")
    last_used = json.loads(state.read_text(encoding="utf-8")).get("profile", {}).get("last_used")
    profile = args.target_profile or last_used or "Default"
    target_profile = target_root / profile

    for needed in (target_profile / "Login Data", target_profile / "Network" / "Cookies"):
        if not needed.exists():
            ap.error(f"missing {needed}; wrong target profile?")

    backup_dir = args.backup_root / time.strftime("%Y%m%d-%H%M%S")
    print(f"zip: {zip_path}")
    print(f"target: {target_root} / {profile}")
    print(f"backup: {backup_dir}")

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(tmp)
        manifest = json.loads((tmp / "manifest.json").read_text(encoding="utf-8"))
        names = manifest.get("exported") or [p.name for p in tmp.iterdir() if p.is_dir()]
        if args.source:
            wanted = {s.lower() for s in args.source}
            names = [n for n in names if n.lower() in wanted]

        # Verify every source key BEFORE closing the target: a bad zip fails
        # here, with the browser still running and no DB touched.
        src_keys: dict[str, list[bytes]] = {}
        for name in names:
            src_root = tmp / name
            if not (src_root / "Default" / "Login Data").exists():
                print(f"skip {name}: no Default/Login Data", file=sys.stderr)
                continue
            src_keys[name] = core.load_source_key(src_root)

        process = BROWSERS[args.target][1]
        if process:
            subprocess.run(["taskkill", "/F", "/IM", process],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

        dst_key = core.load_os_crypt_key(state)

        for name, src_key in src_keys.items():
            src_root = tmp / name
            logins = core.transfer_logins(
                src_root / "Default" / "Login Data",
                target_profile / "Login Data", src_key, dst_key, backup_dir)
            cookies = core.transfer_cookies(
                src_root / "Default" / "Network" / "Cookies",
                target_profile / "Network" / "Cookies", src_key, dst_key, backup_dir)
            print(f"{name} logins:", json.dumps(logins, sort_keys=True))
            print(f"{name} cookies:", json.dumps(cookies, sort_keys=True))

    print("done; restart target browser")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)
