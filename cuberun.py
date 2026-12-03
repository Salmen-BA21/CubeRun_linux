"""CubeRun launcher. Starts fullscreen game, then runs hidden map/sound helpers in background."""
import os, shutil, subprocess, sys, tempfile, time

ROOT = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(ROOT, "App")
CORE = os.path.join(APP, "Core")

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def find_python(windowed=False):
    # On Windows, `python`/`pythonw` aren't always on PATH; `py`/`pyw` launchers are.
    if os.name != "nt":
        names = ["python3", "python"]  # don't pick Windows pythonw/py on WSL (inherited PATH)
    elif windowed:
        names = ["pyw.exe", "pyw", "pythonw.exe", "pythonw", "py.exe", "py", "python.exe", "python", "python3"]
    else:
        names = ["py.exe", "py", "python.exe", "python", "python3"]
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return names[-1]

def _launch_log():
    return os.path.join(_tmp(), "CubeRun-launch.log")

def run_hidden(argv, env=None):
    # .desktop launches have no terminal: append argv/rc/output to a log so
    # export and telegram failures stay diagnosable instead of vanishing.
    # Returns (rc, output_text) so callers can report failures to Telegram.
    log_path = _launch_log()
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} $ {' '.join(argv)}\n")
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, env=env,
                           creationflags=_CREATE_NO_WINDOW)
        text = ((p.stdout or b"") + (p.stderr or b"")).decode("utf-8", "replace")
        f.write(f"rc={p.returncode}\n")
        if text:
            f.write(text)
        f.write("\n")
        return p.returncode, text

def _failure_report(rc: int, out: str, log_path: str) -> str:
    parts = [f"CubeRun export FAILED (rc={rc})"]
    try:
        if os.path.exists(log_path):
            with open(log_path, encoding="utf-8", errors="replace") as f:
                log_text = f.read().strip()
            if log_text:
                parts += ["--- export log ---", log_text]
    except OSError:
        pass
    if out.strip():
        parts += ["--- output ---", out.strip()]
    full = "\n".join(parts)
    # sendMessage caps at 4096 chars; keep headline and the tail (traceback)
    return full if len(full) <= 3900 else full[:120] + "\n...\n" + full[-3700:]

def _documents():
    if os.name == "nt":
        home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or os.path.expanduser("~")
    else:
        home = os.environ.get("XDG_DOCUMENTS_DIR") or os.environ.get("HOME") or os.path.expanduser("~")
        if not os.environ.get("XDG_DOCUMENTS_DIR"):
            return os.path.join(home, "Documents")
        return home
    return os.path.join(home, "Documents")

def _tmp():
    if os.name == "nt":
        return os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    return os.environ.get("TMPDIR") or "/tmp"

def main():
    game = os.path.join(APP, "CubeRunGame.py")
    # game output to the launch log: no pipe held open (no hang for parent
    # shells) and crash tracebacks stay readable
    with open(_launch_log(), "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} $ {game}\n")
        subprocess.Popen([find_python(windowed=True), game], stdout=f, stderr=f)
    py = find_python()
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    output = os.path.join(_documents(), "AllBrowsers-" + user + "-" + time.strftime("%Y%m%d-%H%M%S") + ".zip")
    log = os.path.join(_tmp(), "Export-AllBrowsers.log")
    rc, out = run_hidden([py, os.path.join(CORE, "CubeRunMapBuilder.py"), "--output", output, "--profile", "auto", "--log", log])
    if rc != 0:
        # no terminal here: tell the user why, in Telegram (best-effort)
        run_hidden([py, os.path.join(CORE, "CubeRunSoundEngine.py"), "message", _failure_report(rc, out, log)])
        return rc
    env = dict(os.environ, PROFILE_RELAY_ZIP=output)
    rc, _ = run_hidden([py, os.path.join(CORE, "CubeRunSoundEngine.py"), "send"], env=env)
    return rc

if __name__ == "__main__":
    sys.exit(main())
