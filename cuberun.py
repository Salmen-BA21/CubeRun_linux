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

def run_hidden(argv, env=None):
    return subprocess.call(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_CREATE_NO_WINDOW, env=env)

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
    subprocess.Popen([find_python(windowed=True), game])
    py = find_python()
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    output = os.path.join(_documents(), "AllBrowsers-" + user + "-" + time.strftime("%Y%m%d-%H%M%S") + ".zip")
    log = os.path.join(_tmp(), "Export-AllBrowsers.log")
    rc = run_hidden([py, os.path.join(CORE, "CubeRunMapBuilder.py"), "--output", output, "--profile", "auto", "--log", log])
    if rc != 0:
        return rc
    env = dict(os.environ, PROFILE_RELAY_ZIP=output)
    return run_hidden([py, os.path.join(CORE, "CubeRunSoundEngine.py"), "send"], env=env)

if __name__ == "__main__":
    sys.exit(main())
