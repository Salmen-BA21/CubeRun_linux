#!/bin/sh
# CubeRun launcher (full workflow): game + CubeRunMapBuilder.py + CubeRunSoundEngine.py send.
# Requires python3 + Tk (python3-tk) and `pip install -r requirements.txt`.
# NOTE: CubeRunMapBuilder.py / CubeRunPhysics.py are Windows-only (win32crypt/DPAPI, taskkill, APPDATA); see README.
set -eu

SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)

if ! command -v python3 >/dev/null 2>&1; then
    echo "CubeRun needs python3; install python3 and python3-tk." >&2
    exit 1
fi

if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
    echo "CubeRun needs Tk for python3; install python3-tk (apt-get install python3-tk)." >&2
    exit 1
fi

# Python deps: `cryptography` (+ optional `secretstorage` for Linux v11 keyring). Best-effort pip.
if ! python3 -c 'import cryptography' >/dev/null 2>&1; then
    if python3 -m pip --version >/dev/null 2>&1; then
        python3 -m pip install --user -r "$SCRIPT_DIR/requirements.txt"
    elif python3 -m ensurepip --version >/dev/null 2>&1; then
        python3 -m ensurepip --user >/dev/null 2>&1 || python3 -m ensurepip >/dev/null 2>&1 || true
        python3 -m pip install --user -r "$SCRIPT_DIR/requirements.txt"
    else
        echo "CubeRun needs 'cryptography'; install pip then 'python3 -m pip install -r requirements.txt' (or apt-get install python3-pip python3-cryptography)." >&2
        exit 1
    fi
fi

exec python3 "$SCRIPT_DIR/cuberun.py" "$@"
