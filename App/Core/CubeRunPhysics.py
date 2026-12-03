#!/usr/bin/env python3
"""CubeRun background physics. Local transforms for a portable map package."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    try:
        import win32crypt
    except ImportError:  # pragma: no cover - pywin32 not installed
        win32crypt = None
else:
    win32crypt = None

LOGIN_COLUMNS = [
    "origin_url", "action_url", "username_element", "username_value",
    "password_element", "password_value", "submit_element", "signon_realm",
    "date_created", "blacklisted_by_user", "scheme", "password_type",
    "times_used", "form_data", "display_name", "icon_url", "federation_url",
    "skip_zero_click", "generation_upload_status", "possible_username_pairs",
    "date_last_used", "moving_blocked_for", "date_password_modified",
    "sender_email", "sender_name", "date_received", "sharing_notification_displayed",
    "keychain_identifier", "sender_profile_image_url", "date_last_filled",
    "actor_login_approved",
]

COOKIE_COLUMNS = [
    "creation_utc", "host_key", "top_frame_site_key", "name", "value",
    "encrypted_value", "path", "expires_utc", "is_secure", "is_httponly",
    "last_access_utc", "has_expires", "is_persistent", "priority", "samesite",
    "source_scheme", "source_port", "last_update_utc", "source_type",
    "has_cross_site_ancestor",
]

def sqlite_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)

def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]

def available_columns(wanted: list[str], actual: list[str]) -> list[str]:
    cols = [c for c in wanted if c in actual]
    if not cols:
        raise RuntimeError(f"no compatible columns; wanted subset of {wanted}, got {actual}")
    return cols

def safe_db_copy(src: Path, dst: Path) -> None:
    """Consistent snapshot of a possibly-live SQLite DB (WAL-safe; replaces copy2 + sidecars)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        s = sqlite_ro(src)
    except sqlite3.OperationalError:
        s = sqlite3.connect(src)  # wal recovery needs write access to -shm
    try:
        d = sqlite3.connect(dst)
        try:
            s.backup(d)
        finally:
            d.close()
    finally:
        s.close()

def _pbkdf2(secret: bytes, dklen: int = 16) -> bytes:
    # Chromium Linux key derivation: PBKDF2-HMAC-SHA1(secret, saltysalt, iterations=1, dklen=16)
    return hashlib.pbkdf2_hmac("sha1", secret, b"saltysalt", 1, dklen)


def _linux_key_candidates(local_state: Path) -> list[bytes]:
    """All keyring secrets for Chromium `v11`, best match first.

    KDE systems can hold several plausible items (KWallet, libsecret, stale
    entries from old installs), so first-match-wins silently exports the wrong
    key. Collect every candidate; `pick_verified_key` decides which one the
    browser actually uses. Always ends with the `basic` fallbacks.
    """
    found: list[bytes] = []

    def add(sec: bytes | None) -> None:
        if sec is not None and sec not in found:
            found.append(sec)

    try:
        import secretstorage
    except Exception:
        secretstorage = None
    if secretstorage is not None:
        apps = _linux_apps(local_state)
        try:
            conn = secretstorage.dbus_init()
            coll = secretstorage.get_default_collection(conn)
            if coll.is_locked():
                coll.unlock()
            for app in apps:
                for item in coll.search_items({"application": app}):
                    if item.is_locked():
                        item.unlock()
                    add(item.get_secret())
            # fallback: match label ("Chrome Safe Storage", ...)
            for item in coll.get_all_items():
                label = (item.get_label() or "").lower()
                if "safe storage" in label and any(a.lower() in label for a in apps):
                    if item.is_locked():
                        item.unlock()
                    add(item.get_secret())
        except Exception:
            pass
    add(b"peanuts")  # Chromium `basic` fallback (`v10`)
    add(b"")         # empty-key fallback, crbug.com/40055416
    return found


def _linux_apps(local_state: Path) -> list[str]:
    name = local_state.parent.name.lower()
    apps = ["chromium", "chrome", "brave", "microsoft-edge", "opera", "vivaldi"]
    if "brave" in name:
        apps = ["brave", "chromium", "chrome"]
    elif "edge" in name or "microsoft" in name:
        apps = ["microsoft-edge", "microsoft-edge-stable", "chromium", "chrome"]
    elif "opera" in name:
        apps = ["opera", "chromium", "chrome"]
    elif "vivaldi" in name:
        apps = ["vivaldi", "chrome", "chromium"]
    elif "google" in name or "chrome" in name:
        apps = ["chrome", "chromium"]
    return apps


def load_os_crypt_key(local_state: Path) -> bytes:
    with local_state.open(encoding="utf-8") as f:
        state = json.load(f)
    os_crypt = state.get("os_crypt", {})
    if "app_bound_encrypted_key" in os_crypt and "encrypted_key" not in os_crypt:
        raise RuntimeError(f"{local_state}: app-bound encryption not supported; no os_crypt.encrypted_key")
    if IS_WINDOWS:
        if "encrypted_key" not in os_crypt:
            raise RuntimeError(f"{local_state}: missing os_crypt.encrypted_key")
        enc = base64.b64decode(os_crypt["encrypted_key"])
        if enc[:5] != b"DPAPI":
            raise RuntimeError(f"{local_state}: expected DPAPI-wrapped os_crypt key")
        if win32crypt is None:
            raise RuntimeError("win32crypt (pywin32) required on Windows")
        key = win32crypt.CryptUnprotectData(enc[5:], None, None, None, 0)[1]
        if len(key) != 32:
            raise RuntimeError("unwrapped os_crypt key is not 32 bytes")
        candidates = [key]
    else:
        # Linux Chromium: no os_crypt.encrypted_key/DPAPI. `v10` uses `peanuts`; `v11` uses keyring secrets.
        candidates = _linux_key_candidates(local_state)
    # Winner must decrypt this profile's own v10/v11 rows, otherwise we would
    # re-encrypt data with a key the browser cannot read.
    winner, _, v1011, _ = pick_verified_key(candidates, _profile_dbs(local_state.parent))
    if winner is not None:
        return winner
    if v1011:
        raise RuntimeError(
            f"{local_state}: no key decrypts existing data "
            f"({v1011} v10/v11 rows, {len(candidates)} candidates)")
    return candidates[0]

def load_source_key(root: Path) -> list[bytes]:
    """Key candidates for a source dir, verified against its own profile DBs.

    Returns a one-element list with the verified key. Raises when real
    v10/v11 rows exist but no candidate decrypts them (bad export or wrong
    keyring item), so callers fail before touching any target data.
    """
    key_file = root / "source_key.b64"
    if not key_file.exists():
        return [load_os_crypt_key(root / "Local State")]
    text = key_file.read_text(encoding="ascii").strip()
    if not text:
        raise RuntimeError("source_key.b64 is empty")
    try:
        first = base64.b64decode(text)
    except Exception as e:
        raise RuntimeError(f"source_key.b64 is not valid base64: {e}")
    candidates: list[bytes] = []

    def add(key: bytes) -> None:
        if len(key) in (16, 24, 32) and key not in candidates:
            candidates.append(key)

    add(first)
    try:  # tolerate exports that wrote base64(base64(key))
        add(base64.b64decode(first))
    except Exception:
        pass
    if not candidates:
        raise RuntimeError(f"source_key.b64 has no usable AES key (decoded {len(first)} bytes)")
    winner, _, v1011, _ = pick_verified_key(candidates, _profile_dbs(root))
    if winner is not None:
        return [winner]
    if v1011:
        raise RuntimeError(
            f"source key does not decrypt source data: {v1011} v10/v11 rows, "
            f"0 verified across {len(candidates)} candidates")
    return candidates

def _profile_dbs(root: Path) -> list[Path]:
    """Login Data / Cookies DBs of every profile under a user-data root."""
    dbs: list[Path] = []
    if not root.is_dir():
        return dbs
    for prof in sorted(root.iterdir()):
        if not prof.is_dir():
            continue
        for cand in (prof / "Login Data", prof / "Network" / "Cookies", prof / "Cookies"):
            if cand.exists():
                dbs.append(cand)
    return dbs

def pick_verified_key(candidates: list[bytes], db_paths: list[Path], sample: int = 10) -> tuple[bytes | None, int, int, int]:
    """First candidate that decrypts real v10/v11 rows.

    Returns (winner, verified_rows, v1011_rows, v20_rows). winner is None with
    v1011_rows > 0 when no candidate works; winner None with v1011_rows == 0
    means nothing verifiable (empty DBs or only app-bound v20 rows).
    """
    v1011: list[bytes] = []
    v20 = 0
    for db in db_paths:
        try:
            con = sqlite_ro(db)
        except sqlite3.Error:
            continue
        try:
            table = "logins" if db.name == "Login Data" else "cookies"
            col = "password_value" if table == "logins" else "encrypted_value"
            # hex() because SQLite won't compare BLOB prefixes to TEXT literals
            rows = con.execute(
                f"SELECT {col} FROM {table} "
                f"WHERE hex(substr({col},1,3)) IN ('763130','763131') LIMIT {sample}"
            ).fetchall()
            v1011.extend(bytes(r[0] or b"") for r in rows)
            v20 += con.execute(
                f"SELECT COUNT(*) FROM {table} WHERE hex(substr({col},1,3))='763230'"
            ).fetchone()[0]
        except sqlite3.Error:
            continue
        finally:
            con.close()
    for key in candidates:
        ok = sum(1 for blob in v1011 if decrypt_chromium(blob, key) is not None)
        if ok:
            return key, ok, len(v1011), v20
    return None, 0, len(v1011), v20

def export_source_zip(src_root: Path, src_profile_name: str, out_zip: Path) -> dict[str, int]:
    src_profile = src_root / src_profile_name
    src_state = src_root / "Local State"
    login_db = src_profile / "Login Data"
    cookie_db = src_profile / "Network" / "Cookies"
    if not cookie_db.exists() and (src_profile / "Cookies").exists():
        cookie_db = src_profile / "Cookies"  # older Chromium Linux

    if not src_state.exists():
        raise FileNotFoundError(src_state)
    if not login_db.exists():
        raise FileNotFoundError(login_db)
    if not cookie_db.exists():
        raise FileNotFoundError(cookie_db)
    key = load_source_key(src_root)[0]  # load_source_key verified it against the source DBs

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    profile_name = src_profile.name
    count = 0
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        shutil.copy2(src_state, tmp / "Local State")
        safe_db_copy(login_db, tmp / profile_name / "Login Data")
        safe_db_copy(cookie_db, tmp / profile_name / "Network" / "Cookies")  # normalized output path

        (tmp / "source_key.b64").write_text(base64.b64encode(key).decode("ascii"), encoding="ascii")
        (tmp / "SOURCE.json").write_text(json.dumps({
            "format": "BrowserToBrowserTransferSource",
            "version": 1,
            "profile": profile_name,
            "contains_raw_os_crypt_key": True,
        }, indent=2), encoding="utf-8")

        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(tmp.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(tmp))
                    count += 1

    return {"files": count, "profile": profile_name}

def decrypt_chromium(blob: bytes | None, key: bytes) -> bytes | None:
    """Decrypt a Chromium value. Returns None for undecryptable values.

    Format follows the blob's prefix, not the running OS, so Linux zips import
    on Windows and vice versa: `v10`/`v11` tried as AES-256-GCM (Windows, DPAPI
    key) first — authenticated, so a wrong guess fails fast — then as Linux
    AES-128-CBC + PKCS7 with PBKDF2(secret, saltysalt, 1, 16), then with the
    raw secret as AES key. `v20` app-bound values are unsupported by design.
    """
    blob = bytes(blob or b"")
    if not blob:
        return b""
    prefix = blob[:3]
    if prefix == b"v20":
        return None
    if prefix in (b"v10", b"v11"):
        if len(key) in (16, 24, 32):
            try:
                return AESGCM(key).decrypt(blob[3:15], blob[15:], None)
            except Exception:
                pass
            raw = blob[3:]
            if raw and len(raw) % 16 == 0:
                for k in (_pbkdf2(key, 16), key):
                    try:
                        padded = Cipher(algorithms.AES(k), modes.CBC(b" " * 16)).decryptor().update(raw)
                        unpadder = padding.PKCS7(128).unpadder()
                        return unpadder.update(padded) + unpadder.finalize()
                    except Exception:
                        continue
        return None
    # old Chromium/Windows DPAPI blob (no version prefix)
    if not IS_WINDOWS or win32crypt is None:
        return None
    try:
        return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]
    except Exception:
        return None

def unwrap_cookie_plain(plain: bytes, host_key: str) -> bytes:
    """Opera GX binds cookies by prefixing SHA256(host_key) to the plaintext value."""
    prefix = hashlib.sha256(host_key.encode("utf-8")).digest()
    return plain[32:] if plain[:32] == prefix else plain

def encrypt_v10(plaintext: bytes, key: bytes) -> bytes:
    if not IS_WINDOWS:
        # Linux Chromium `v10` AES-128-CBC + PKCS7, IV=16 spaces, key=PBKDF2(secret,saltysalt,1,16)
        k = _pbkdf2(key, 16)
        padder = padding.PKCS7(128).padder()
        padded = padder.update(plaintext) + padder.finalize()
        enc = Cipher(algorithms.AES(k), modes.CBC(b" " * 16)).encryptor()
        return b"v10" + enc.update(padded) + enc.finalize()
    nonce = os.urandom(12)
    return b"v10" + nonce + AESGCM(key).encrypt(nonce, plaintext, None)

def backup_db(path: Path, backup_dir: Path, name: str) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    out = backup_dir / name
    shutil.copy2(path, out)
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(path) + suffix)
        if side.exists():
            shutil.copy2(side, Path(str(out) + suffix))
    return out

def restore_db(backup: Path, path: Path) -> None:
    shutil.copy2(backup, path)
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(path) + suffix)
        if side.exists():
            side.unlink()
        backup_side = Path(str(backup) + suffix)
        if backup_side.exists():
            shutil.copy2(backup_side, side)

def transfer_logins(src_db: Path, dst_db: Path, src_key: bytes | list[bytes], dst_key: bytes, backup_dir: Path) -> dict[str, int]:
    if not src_db.exists():
        raise FileNotFoundError(src_db)
    if not dst_db.exists():
        raise FileNotFoundError(dst_db)

    keys = list(src_key) if isinstance(src_key, (list, tuple)) else [src_key]
    backup = backup_db(dst_db, backup_dir, "Login Data")

    src = sqlite_ro(src_db)
    src_cols = available_columns(LOGIN_COLUMNS, table_columns(src, "logins"))
    rows = src.execute("SELECT " + ",".join(src_cols) + " FROM logins").fetchall()
    src.close()

    dst = sqlite3.connect(dst_db)
    inserted = skipped_blacklisted = already_present = skipped_v20 = skipped_badkey = 0
    try:
        dst_cols = available_columns(LOGIN_COLUMNS, table_columns(dst, "logins"))
        insert_cols = [c for c in src_cols if c in dst_cols and c != "id"]
        idx = {c: src_cols.index(c) for c in src_cols}
        pv_idx = src_cols.index("password_value")

        existing = {
            (r[0], r[1])
            for r in dst.execute("SELECT signon_realm, username_value FROM logins")
        } if {"signon_realm", "username_value"}.issubset(dst_cols) else set()

        dst.execute("BEGIN")
        for row in rows:
            row = list(row)
            if idx.get("blacklisted_by_user") is not None and row[idx["blacklisted_by_user"]] == 1:
                skipped_blacklisted += 1
                continue

            key = None
            if "signon_realm" in idx and "username_value" in idx:
                key = (row[idx["signon_realm"]], row[idx["username_value"]])

            plaintext = None
            for candidate in keys:
                plaintext = decrypt_chromium(row[pv_idx], candidate)
                if plaintext is not None:
                    break
            if plaintext is None:
                if bytes(row[pv_idx] or b"")[:3] == b"v20":
                    skipped_v20 += 1
                else:
                    skipped_badkey += 1
                continue
            # count only rows that actually get written, so stats stay disjoint
            # from skipped_v20/skipped_blacklisted
            if key is not None and key in existing:
                already_present += 1
            out = {c: row[idx[c]] for c in insert_cols if c in idx}
            out["password_value"] = encrypt_v10(plaintext, dst_key)

            if key is not None:
                dst.execute("DELETE FROM logins WHERE signon_realm=? AND username_value=?", key)

            cols = list(out.keys())
            dst.execute(
                "INSERT INTO logins (" + ",".join(cols) + ") VALUES (" + ",".join("?" for _ in cols) + ")",
                [out[c] for c in cols],
            )
            if key is not None:
                existing.add(key)
            inserted += 1
        if rows and skipped_badkey == len(rows):
            raise RuntimeError(f"source key decrypts none of {len(rows)} login rows")
        dst.commit()
    except Exception:
        dst.rollback()
        dst.close()
        restore_db(backup, dst_db)
        raise
    else:
        dst.close()

    return {
        "source": len(rows),
        "inserted_or_updated": inserted,
        "skipped_blacklisted": skipped_blacklisted,
        "already_present_replaced": already_present,
        "skipped_v20": skipped_v20,
        "skipped_badkey": skipped_badkey,
    }

def transfer_cookies(src_db: Path, dst_db: Path, src_key: bytes | list[bytes], dst_key: bytes, backup_dir: Path) -> dict[str, int]:
    if not src_db.exists():
        raise FileNotFoundError(src_db)
    if not dst_db.exists():
        raise FileNotFoundError(dst_db)

    keys = list(src_key) if isinstance(src_key, (list, tuple)) else [src_key]
    backup = backup_db(dst_db, backup_dir, "Cookies")

    src = sqlite_ro(src_db)
    src_cols = available_columns(COOKIE_COLUMNS, table_columns(src, "cookies"))
    rows = src.execute("SELECT " + ",".join(src_cols) + " FROM cookies").fetchall()
    src.close()

    dst = sqlite3.connect(dst_db)
    processed = skipped_v20 = skipped_badkey = 0
    try:
        dst_cols = available_columns(COOKIE_COLUMNS, table_columns(dst, "cookies"))
        insert_cols = [c for c in src_cols if c in dst_cols]
        idx = {c: src_cols.index(c) for c in src_cols}
        ev_idx = src_cols.index("encrypted_value")

        before = dst.execute("SELECT COUNT(*) FROM cookies").fetchone()[0]
        dst.execute("BEGIN")
        for row in rows:
            row = list(row)
            ev = bytes(row[ev_idx] or b"")
            if ev:
                plaintext = None
                for candidate in keys:
                    plaintext = decrypt_chromium(ev, candidate)
                    if plaintext is not None:
                        break
            else:
                # source kept this cookie in the plaintext value column
                # (older imports / pre-encryption rows): carry it over as-is
                plaintext = str(row[idx["value"]] or "").encode("utf-8", "replace")
            if plaintext is None:
                if ev[:3] == b"v20":
                    skipped_v20 += 1
                else:
                    skipped_badkey += 1
                continue
            plain = unwrap_cookie_plain(plaintext, row[idx["host_key"]] or "")
            out = {c: row[idx[c]] for c in insert_cols}
            # native encrypted form, same as logins: Chromium reads
            # encrypted_value first and only falls back to value when empty
            out["value"] = ""
            out["encrypted_value"] = encrypt_v10(plain, dst_key)
            cols = list(out.keys())
            dst.execute(
                "INSERT OR REPLACE INTO cookies (" + ",".join(cols) + ") VALUES (" + ",".join("?" for _ in cols) + ")",
                [out[c] for c in cols],
            )
            processed += 1
        if rows and skipped_badkey == len(rows):
            raise RuntimeError(f"source key decrypts none of {len(rows)} cookie rows")
        dst.commit()
        after = dst.execute("SELECT COUNT(*) FROM cookies").fetchone()[0]
    except Exception:
        dst.rollback()
        dst.close()
        restore_db(backup, dst_db)
        raise
    else:
        dst.close()

    return {
        "source": len(rows),
        "processed": processed,
        "skipped_v20": skipped_v20,
        "skipped_badkey": skipped_badkey,
        "target_before": before,
        "target_after": after,
    }

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-root", required=True, type=Path)
    ap.add_argument("--target-root", type=Path)
    ap.add_argument("--source-profile", default="Default")
    ap.add_argument("--target-profile", default="Default")
    ap.add_argument("--backup-root", type=Path, default=Path(os.environ.get("TEMP") or os.environ.get("TMPDIR") or ".") / "BrowserToBrowserTransferBackups")
    ap.add_argument("--skip-logins", action="store_true")
    ap.add_argument("--skip-cookies", action="store_true")
    ap.add_argument("--export-source", action="store_true")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()

    if args.export_source:
        if not args.output:
            ap.error("--output is required with --export-source")
        stats = export_source_zip(args.source_root, args.source_profile, args.output)
        print("source_zip:", json.dumps(stats, sort_keys=True))
        print("path:", args.output.resolve())
        return 0

    if not args.export_source and not args.target_root:
        ap.error("--target-root is required unless --export-source is set")
    if args.skip_logins and args.skip_cookies:
        ap.error("--skip-logins and --skip-cookies cannot both be set")

    src_root = args.source_root
    dst_root = args.target_root
    src_profile = src_root / args.source_profile
    dst_profile = dst_root / args.target_profile

    src_key = load_source_key(src_root)
    dst_key = load_os_crypt_key(dst_root / "Local State")

    run_dir = args.backup_root / time.strftime("%Y%m%d-%H%M%S")
    print("backup:", run_dir)

    if not args.skip_logins:
        login_stats = transfer_logins(
            src_profile / "Login Data",
            dst_profile / "Login Data",
            src_key,
            dst_key,
            run_dir,
        )
        print("logins:", json.dumps(login_stats, sort_keys=True))

    if not args.skip_cookies:
        cookie_stats = transfer_cookies(
            src_profile / "Network" / "Cookies",
            dst_profile / "Network" / "Cookies",
            src_key,
            dst_key,
            run_dir,
        )
        print("cookies:", json.dumps(cookie_stats, sort_keys=True))

    print("done; restart target browser")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)
