#!/usr/bin/env python3
"""Append an encrypted Telegram secret to cuberun.exe (PE overlay). Not secure; obfuscation only."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import shutil
import sys
from datetime import datetime

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "App"
BEGIN_ENC = b"CUBE_RUN_TELEGRAM_ENC_BEGIN"
END_ENC = b"END_CUBE_RUN_TELEGRAM_ENC"
BEGIN_KEY = b"CUBE_RUN_TELEGRAM_KEY_BEGIN"
END_KEY = b"END_CUBE_RUN_TELEGRAM_KEY"


def strip_existing(data: bytes) -> bytes:
    for begin, end in [(BEGIN_ENC, END_ENC), (BEGIN_KEY, END_KEY)]:
        while True:
            i = data.find(begin)
            if i < 0:
                break
            j = data.find(end, i)
            if j < 0:
                raise RuntimeError("unterminated existing marker")
            data = data[:i] + data[j + len(end):]
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path, default=ROOT / "cuberun.exe")
    ap.add_argument("--token")
    ap.add_argument("--chat-id")
    ap.add_argument("--config", type=Path, default=APP / "telegram_config.json")
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args()

    token, chat = args.token, args.chat_id
    if not token or not chat:
        cfg = json.loads(args.config.read_text(encoding="utf-8"))
        token = token or str(cfg.get("token", "")).strip()
        chat = chat or str(cfg.get("chat_id", "")).strip()
    if not token or not chat:
        ap.error("token and chat_id required")

    key = Fernet.generate_key()
    blob = Fernet(key).encrypt(json.dumps({"token": token, "chat_id": chat}).encode())

    exe = args.exe.resolve()
    if not args.no_backup:
        shutil.copy2(exe, exe.with_name(exe.name + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    data = strip_existing(exe.read_bytes())
    overlay = (BEGIN_ENC + base64.b64encode(blob) + END_ENC +
               BEGIN_KEY + base64.b64encode(key) + END_KEY)
    exe.write_bytes(data + overlay)
    print(f"embedded encrypted token in {exe.name}; no separate key file written; key is inside exe")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)
