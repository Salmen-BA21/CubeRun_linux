# Browser Session Import Instructions

This file explains how to import browser session data (cookies + saved passwords) from an `AllBrowsers-*.zip` export into another Chromium-based browser (Brave, Chrome, Edge, Opera, Opera GX, Vivaldi, Chromium) on the same Windows user account.

## What's in the zip

```
AllBrowsers-*.zip/
├── manifest.json                    # export manifest (browsers exported/skipped)
├── Chrome/
│   ├── Local State                  # source os_crypt encryption key
│   ├── source_key.b64               # raw 32-byte Chromium key (base64)
│   ├── SOURCE.json                  # metadata (format, version, profile)
│   ├── EXPORT.json                  # per-browser stats
│   └── Default/
│       ├── Login Data               # saved passwords (encrypted)
│       └── Network/
│           └── Cookies              # session cookies (encrypted)
├── Opera/
│   └── (same structure as Chrome)
├── OperaGX/
│   └── (same structure as Chrome)
└── Brave/
    └── (same structure as Chrome)
```

## Prerequisites

- **Python 3.8+** installed
- Python packages: `cryptography`, `pywin32` (install via `pip install -r requirements.txt`)
- **Same Windows user account** — the encryption key is DPAPI-bound to your OS user
- **Target browser must be CLOSED** during import (the import script writes directly into its SQLite databases)

## Repo structure

```
CubeRun-main/
├── App/Core/CubeRunPhysics.py         # import engine (decrypt + re-encrypt)
├── App/Core/CubeRunMapBuilder.py      # export engine (creates the zip)
├── requirements.txt                 # Python dependencies
└── IMPORT.md                        # this file
```

## Step-by-step: Import into Brave (example)

### 1. Close all browsers

Close Chrome, Brave, Edge, Opera, Opera GX completely (including system tray icons). The import writes directly into Brave's `Cookies` and `Login Data` SQLite files.

### 2. Extract the zip

Extract `AllBrowsers-*.zip` to a temp folder, e.g.:

```
C:\Temp\browsermig\extracted\
├── Chrome/
├── Opera/
├── OperaGX/
└── manifest.json
```

### 3. Run the import tool

Open PowerShell or CMD and run `CubeRunPhysics.py` for each source browser you want to import:

```powershell
# Import from Chrome
python App\Core\CubeRunPhysics.py `
  --source-root C:\Temp\browsermig\extracted\Chrome `
  --target-root "C:\Users\ELITE\AppData\Local\BraveSoftware\Brave-Browser\User Data" `
  --source-profile Default `
  --target-profile Default

# Import from Opera
python App\Core\CubeRunPhysics.py `
  --source-root C:\Temp\browsermig\extracted\Opera `
  --target-root "C:\Users\ELITE\AppData\Local\BraveSoftware\Brave-Browser\User Data" `
  --source-profile Default `
  --target-profile Default

# Import from Opera GX
python App\Core\CubeRunPhysics.py `
  --source-root C:\Temp\browsermig\extracted\OperaGX `
  --target-root "C:\Users\ELITE\AppData\Local\Brave-Browser\User Data" `
  --source-profile Default `
  --target-profile Default
```

### 4. Restart the target browser

Launch Brave. Your sessions and passwords from the source browsers should now be available.

## How it works

1. **Decrypt** — `CubeRunPhysics.py` reads each source browser's `os_crypt.encrypted_key` from `Local State`, unwraps it via Windows DPAPI to get the raw 32-byte AES key, then decrypts `Login Data` (passwords) and `Network/Cookies` (session cookies).
2. **Re-encrypt** — It reads the **target** browser's `os_crypt.encrypted_key`, unwraps it, and re-encrypts each decrypted value with the target browser's key.
3. **Write** — It inserts the re-encrypted values directly into the target browser's SQLite databases (`Login Data`, `Network/Cookies`), backing up the originals first.

## Supported browsers

| Source → Target | Chrome | Brave | Edge | Opera | Opera GX | Vivaldi | Chromium |
|-----------------|--------|-------|------|-------|----------|---------|----------|
| Chrome | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Brave | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Edge | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Opera | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Opera GX | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Vivaldi | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Chromium | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

## NOT supported

| Item | Reason |
|------|--------|
| Firefox | Completely different storage format |
| Safari | Completely different storage format (macOS) |
| Chrome v20 app-bound cookies | Requires Windows Hello / app-bound token decryption; skipped by design |
| Different Windows user | Encryption key is DPAPI-bound to the OS user account |
| Bookmarks / History / Autofill addresses | Not captured by this exporter (only Login Data + Cookies) |

## Troubleshooting

| Problem | Cause | Fix |
|---------|-------|-----|
| `Permission denied` on target Cookies/Login Data | Target browser is running | Close all browser processes, retry |
| `skipped_v20: N` | Chrome v20 app-bound cookies | Cannot decrypt; these sites require relogin |
| `skipped_blacklisted: N` | Password marked blacklisted in source | Expected; those passwords are intentionally excluded |
| Passwords don't appear after import | Wrong target key or browser was open | Close browser, re-run import |
| Cookies imported but sites still show login | Session cookies expired or site re-validates | Log in once; browser will remember going forward |

## Export (create your own zip)

To create a new `AllBrowsers-*.zip` from your current browsers:

```powershell
python App\Core\CubeRunMapBuilder.py `
  --output "C:\Users\ELITE\Documents\AllBrowsers-EXPORT.zip" `
  --profile auto
```

This silently closes all browsers, exports cookies + passwords from Chrome, Brave, Edge, Opera, Opera GX, Vivaldi, and Chromium, and writes the zip.

## Backups

The import tool automatically backs up the target browser's `Cookies` and `Login Data` before overwriting them. Backups are stored in:

```
%TEMP%\BrowserToBrowserTransferBackups\YYYYMMDD-HHMMSS\
```

## Files needed for import (minimum per source browser)

```
SourceBrowser/
├── Local State          ← required (has os_crypt key)
├── source_key.b64       ← required (raw 32-byte key)
├── Default/
│   ├── Login Data       ← required (saved passwords)
│   └── Network/
│       └── Cookies      ← required (session cookies)
└── SOURCE.json          ← optional metadata
```

Without `Local State` / `source_key.b64`, the encrypted values cannot be decrypted and re-encrypted for the target browser.
