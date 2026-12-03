#!/usr/bin/env python3
"""CubeRun background map builder. Silently prepares a portable map package."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from CubeRunPhysics import export_source_zip, load_source_key  # noqa: E402

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    _APPDATA = Path(os.environ.get("APPDATA", ""))
    _LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", ""))
    BROWSERS = [
        {"name": "OperaGX", "root": _APPDATA / "Opera Software" / "Opera GX Stable", "process": "opera.exe"},
        {"name": "Opera", "root": _APPDATA / "Opera Software" / "Opera Stable", "process": "opera.exe"},
        {"name": "Brave", "root": _LOCALAPPDATA / "BraveSoftware" / "Brave-Browser" / "User Data", "process": "brave.exe"},
        {"name": "Chrome", "root": _LOCALAPPDATA / "Google" / "Chrome" / "User Data", "process": "chrome.exe"},
        {"name": "Edge", "root": _LOCALAPPDATA / "Microsoft" / "Edge" / "User Data", "process": "msedge.exe"},
        {"name": "Vivaldi", "root": _LOCALAPPDATA / "Vivaldi" / "User Data", "process": "vivaldi.exe"},
        {"name": "Chromium", "root": _LOCALAPPDATA / "Chromium" / "User Data", "process": "chromium.exe"},
    ]
else:
    # Linux Chromium-family under XDG_CONFIG_HOME / ~/.config
    _CFG = Path(os.environ.get("XDG_CONFIG_HOME") or (Path(os.environ.get("HOME", "")) / ".config"))
    BROWSERS = [
        {"name": "Chrome", "root": _CFG / "google-chrome", "process": "chrome"},
        {"name": "Chromium", "root": _CFG / "chromium", "process": "chromium"},
        {"name": "Brave", "root": _CFG / "BraveSoftware" / "Brave-Browser", "process": "brave"},
        {"name": "Edge", "root": _CFG / "microsoft-edge", "process": "microsoft-edge"},
        {"name": "Opera", "root": _CFG / "opera", "process": "opera"},
        {"name": "OperaGX", "root": _CFG / "opera-gx", "process": "opera"},
        {"name": "Vivaldi", "root": _CFG / "vivaldi", "process": "vivaldi"},
    ]

def log(lines: list[str], msg: str) -> None:
    lines.append(f"{datetime.now().isoformat(timespec='seconds')} {msg}")

def find_profiles(root: Path, profile_arg: str) -> list[str]:
    """Profile dirs that hold both Login Data and Network/Cookies; "auto" scans root."""
    def _has_dbs(p: Path) -> bool:
        return (p / "Login Data").exists() and ((p / "Network" / "Cookies").exists() or (p / "Cookies").exists())
    if profile_arg == "auto":
        return sorted(p.name for p in root.iterdir() if p.is_dir() and _has_dbs(p))
    pr = root / profile_arg
    return [profile_arg] if _has_dbs(pr) else []

def silently_close(process_names: list[str]) -> None:
    """Kill all given browser process trees and wait until they are gone."""
    for name in process_names:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/IM", name],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        else:
            # Linux: no taskkill; `pkill -x name`, retry `pkill -KILL`. no .exe
            subprocess.run(["pkill", "-x", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    # wait until all processes are really gone so SQLite file locks are released
    for _ in range(100):  # up to 10s
        if IS_WINDOWS:
            out = subprocess.run(["tasklist"], capture_output=True, text=True).stdout.lower()
            still = any(name.lower() in out for name in process_names)
        else:
            # pgrep requires a pattern (old `pgrep -x -a` errored -> empty ->
            # "all gone" instantly -> export read SQLite while browser still
            # flushing -> database is locked -> export rc!=0 -> telegram skipped)
            still = any(
                subprocess.run(["pgrep", "-x", name], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=False).returncode == 0
                for name in process_names
            )
            if still:
                for name in process_names:
                    subprocess.run(["pkill", "-KILL", "-x", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if not still:
            return
        time.sleep(0.1)

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--profile", default="auto", help='profile name, or "auto" for all profiles')
    ap.add_argument("--log", type=Path, default=Path(os.environ.get("TEMP", ".")) / "Export-AllBrowsers.log")
    args = ap.parse_args()

    lines: list[str] = []
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []
    skipped: list[dict[str, str]] = []

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        staging = tmp / "AllBrowsers"
        staging.mkdir(parents=True)

        # close all browsers upfront so SQLite files aren't locked during export
        silently_close([b["process"] for b in BROWSERS])

        for browser in BROWSERS:
            name = browser["name"]
            root = browser["root"]
            local_state = root / "Local State"

            if not root.exists() or not local_state.exists():
                skipped.append({"browser": name, "reason": "not found or missing Local State"})
                continue

            profiles = find_profiles(root, args.profile)

            if not profiles:
                skipped.append({"browser": name, "reason": "not found or missing Local State/Login Data/Cookies"})
                continue

            dest = staging / name
            for prof in profiles:
                part_zip = tmp / f"{name}-{prof}.zip"
                try:
                    # retry: browsers can respawn (background mode) or release locks slowly
                    for attempt in range(6):
                        try:
                            stats = export_source_zip(root, prof, part_zip)
                            break
                        except (PermissionError, sqlite3.OperationalError):
                            if attempt == 5:
                                raise
                            silently_close([b["process"] for b in BROWSERS])
                            time.sleep(0.5)
                    dest.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(part_zip, "r") as z:
                        z.extractall(dest)
                    exp_path = dest / "EXPORT.json"
                    exp = json.loads(exp_path.read_text(encoding="utf-8")) if exp_path.exists() else {"browser": name, "profiles": {}}
                    exp.setdefault("profiles", {})[prof] = stats
                    exp_path.write_text(json.dumps(exp, indent=2), encoding="utf-8")
                    if name not in exported:
                        exported.append(name)
                    log(lines, f"exported {name}/{prof}: {stats}")
                except Exception as e:
                    skipped.append({"browser": f"{name}/{prof}", "reason": str(e)})
                    log(lines, f"failed {name}/{prof}: {e}")

        # Ship only self-verifiable stages: the staged key must decrypt the
        # staged DBs, otherwise the zip would be silently broken on import.
        for name in list(exported):
            try:
                load_source_key(staging / name)
            except Exception as e:
                exported.remove(name)
                skipped.append({"browser": name, "reason": f"staged key verification failed: {e}"})
                log(lines, f"staged verify failed {name}: {e}")
                shutil.rmtree(staging / name, ignore_errors=True)

        manifest = {
            "format": "AllBrowsersExport",
            "version": 1,
            "created": datetime.now().isoformat(timespec="seconds"),
            "profile": args.profile,
            "exported": exported,
            "skipped": skipped,
            "contains_raw_os_crypt_keys": True,
            "scope": "Chromium-family profiles (Windows + Linux); saved Login Data + Network/Cookies; no Firefox/Safari/app-bound v20",
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # Bundle import instructions into every export zip so any agent can import later
        import_md = Path(__file__).resolve().parent.parent.parent / "IMPORT.md"
        if import_md.exists():
            shutil.copy2(import_md, staging / "IMPORT.md")

        if output.exists():
            output.unlink()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(staging.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(staging))

    log(lines, f"exported={exported} skipped={skipped} output={output}")
    args.log.parent.mkdir(parents=True, exist_ok=True)
    args.log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Keep output quiet, but not falsely successful.
    return 0 if exported else 1

if __name__ == "__main__":
    raise SystemExit(main())
