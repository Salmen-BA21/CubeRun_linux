#!/bin/sh
# CubeRun-Linux double-click: full workflow (game + export + Telegram + auto-deps).
set -eu
SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)
exec sh "$SCRIPT_DIR/cuberun.sh" "$@"
