"""Brings the newest published MillDesk to this PC. start.bat runs it before MillDesk opens.

What it never touches: data (the books and uploaded documents), backups, the secret key and the market key.
It backs up first, tries the new version, and puts the old one back if anything fails.
Uses only what comes with Python, so it works even when the app itself does not.
"""
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

BASE = Path(__file__).resolve().parent
REPO = "akkalasrestadeepgoud333-code/milldesk"
VERSION_URL = os.environ.get("MILLDESK_VERSION_URL", f"https://raw.githubusercontent.com/{REPO}/main/VERSION")
ZIP_URL = os.environ.get("MILLDESK_ZIP_URL", f"https://codeload.github.com/{REPO}/zip/refs/tags/v{{version}}")
KEEP_TOP = {"data", "backups", "staticfiles", "updates", ".secret_key", ".git"}
KEEP_FILES = {"config/market_key.py"}
WORK = BASE / "updates"
STATE, OLD, DB_COPY, FAILS = WORK / "in_progress.json", WORK / "previous", WORK / "before.sqlite3", WORK / "failed.json"
DB = BASE / "data" / "milldesk.sqlite3"
MAX_TRIES = 3
ALREADY_OPEN = 3  # exit code: start.bat then only opens the browser
LOCK_PORT = 47853  # held while this runs, so a second start.bat cannot disturb an update


def number(text):
    """'2026.12.26.1' -> (2026, 12, 26, 1), so versions compare in the right order."""
    parts = text.strip().split(".")
    if not 1 <= len(parts) <= 5 or not all(p.isdigit() for p in parts):
        raise ValueError(f"Not a version number: {text[:40]!r}")
    return tuple(int(p) for p in parts)


def fetch(url, seconds):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MillDesk"}), timeout=seconds) as r:
        return r.read()


def copy_db(src, dest):
    a, b = sqlite3.connect(src), sqlite3.connect(dest)
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()


def run(*args):
    env = {k: v for k, v in os.environ.items() if k != "MILLDESK_DB"}
    r = subprocess.run([sys.executable, *args], cwd=BASE, env=env, capture_output=True, text=True, errors="replace", timeout=600)
    if r.returncode:
        raise RuntimeError(f"{' '.join(args)}: {(r.stderr or r.stdout).strip()[-400:]}")


def read_release(blob, version):
    """{path: bytes} of the program files in the download, after checking that it is complete and safe."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    if z.testzip():
        raise ValueError("The download is damaged")
    files = {}
    for i in z.infolist():
        parts = PurePosixPath(i.filename).parts[1:]  # GitHub puts everything inside one folder
        if i.is_dir() or not parts:
            continue
        rel = "/".join(parts)
        if ".." in parts or ":" in rel or "\\" in rel:
            raise ValueError(f"Unsafe file name in the download: {rel}")
        if parts[0] not in KEEP_TOP and rel not in KEEP_FILES:
            files[rel] = z.read(i)
    if "manage.py" not in files or files.get("VERSION", b"").decode().strip() != version:
        raise ValueError("The download is not the expected version")
    return files


def put_back():
    """Return to the version before the update, including the books exactly as they were."""
    state = json.loads(STATE.read_text(encoding="utf-8"))
    for rel in state["new"]:
        (BASE / rel).unlink(missing_ok=True)
    for rel in state["changed"]:
        shutil.copyfile(OLD / rel, BASE / rel)
    if state["db"]:
        for extra in ("-wal", "-shm"):
            Path(f"{DB}{extra}").unlink(missing_ok=True)
        shutil.copyfile(DB_COPY, DB)
    STATE.unlink()


def install(files):
    run("manage.py", "backup") if DB.is_file() and DB.stat().st_size else None
    shutil.rmtree(OLD, ignore_errors=True)
    changed, new = [], []
    for rel, body in files.items():
        now = BASE / rel
        if not now.is_file():
            new.append(rel)
        elif now.read_bytes() != body:
            changed.append(rel)
            (OLD / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(now, OLD / rel)
    has_db = DB.is_file()
    if has_db:
        DB_COPY.unlink(missing_ok=True)
        copy_db(DB, DB_COPY)
    needs_packages = "requirements.txt" in changed
    # Written before the first change: if the power fails halfway, the next start puts the old version back.
    part = STATE.with_suffix(".part")
    part.write_text(json.dumps({"new": new, "changed": changed, "db": has_db}), encoding="utf-8")
    os.replace(part, STATE)
    try:
        for rel in changed + new:
            (BASE / rel).parent.mkdir(parents=True, exist_ok=True)
            (BASE / rel).write_bytes(files[rel])
        if needs_packages:
            run("-m", "pip", "install", "-q", "-r", "requirements.txt")
        run("manage.py", "migrate", "--noinput")
        run("manage.py", "collectstatic", "--noinput")
        run("manage.py", "selfcheck")
    except BaseException:
        put_back()
        raise
    STATE.unlink()


def latest_version():
    """The published version. When Windows has just started, the Wi-Fi gets up to 45 seconds to connect."""
    until = time.time() + (45 if "auto" in sys.argv[1:] else 0)
    while True:
        try:
            return fetch(VERSION_URL, 6).decode().strip()
        except OSError:
            if time.time() >= until:
                raise
            time.sleep(3)


def is_open():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", 8000)) == 0


def main():
    if is_open():
        sys.exit(ALREADY_OPEN)
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        print("MillDesk is already starting in another window.")
        sys.exit(ALREADY_OPEN)
    try:
        update()
    finally:
        lock.close()


def update():
    if STATE.exists():
        put_back()
        print("The last update was interrupted. MillDesk went back to the version before it.")
    if (BASE / ".git").exists() or os.environ.get("MILLDESK_NO_UPDATE") == "1":
        return  # the developer's own copy
    mine = (BASE / "VERSION").read_text(encoding="utf-8").strip()
    try:
        latest = latest_version()
        if number(latest) <= number(mine):
            return
    except (OSError, ValueError):
        return  # no internet: open as usual
    WORK.mkdir(exist_ok=True)
    fails = json.loads(FAILS.read_text(encoding="utf-8")) if FAILS.is_file() else {}
    if fails.get(latest, 0) >= MAX_TRIES:
        return
    print(f"New version {latest} found. Updating, please wait and keep this window open ...")
    try:
        files = read_release(fetch(ZIP_URL.format(version=latest), 60), latest)
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        print(f"Could not download it now ({e}). MillDesk will try again next time.")
        return
    try:
        install(files)
    except Exception as e:
        FAILS.write_text(json.dumps({latest: fails.get(latest, 0) + 1}), encoding="utf-8")
        print(f"The update did not work, so your earlier version was kept. Your data is safe.\nReason: {e}")
        return
    FAILS.unlink(missing_ok=True)
    print(f"Updated to version {latest}. Your data is unchanged.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # whatever happens here, MillDesk must still open
        print(f"Update check skipped: {e}")
