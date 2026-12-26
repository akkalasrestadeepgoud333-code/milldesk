"""Backups: one on this PC every day, and a second copy in a folder the manager chooses (Google Drive or pen drive)."""
import logging
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import DatabaseError, connection
from django.utils import timezone

log = logging.getLogger(__name__)
KEEP = 60
WARN_AFTER_DAYS = 3
SECOND = "MillDesk Backups"  # made inside the chosen folder, so nothing else in there is ever touched
_lock = threading.Lock()


def _db():
    return Path(str(settings.DATABASES["default"]["NAME"]))


def _mine(folder):
    return sorted(folder.glob(f"{_db().stem}-*.sqlite3"))


def _copy(src, dest):
    """Copy under a temporary name first, so a half-copied file never looks like a good backup."""
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, part)
    os.replace(part, dest)


def newest():
    return next(reversed(_mine(settings.BASE_DIR / "backups")), None)


def make():
    """Safe copy of the live database, even while people are using it. Returns the new file."""
    src = _db()
    if not src.is_file():
        raise FileNotFoundError(f"Database file not found: {src}")
    folder = settings.BASE_DIR / "backups"
    with _lock:
        folder.mkdir(exist_ok=True)
        dest = folder / f"{src.stem}-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        a, b = sqlite3.connect(src), sqlite3.connect(dest)
        try:
            a.backup(b)
        finally:
            b.close()
            a.close()
        for f in _mine(folder)[:-KEEP]:
            f.unlink()
    return dest


def copy_second(backup):
    """Copy a backup and the uploaded documents to the second folder.
    Returns "" when it worked, None when no folder is chosen, or what went wrong."""
    from .models import CompanyProfile
    try:
        c = CompanyProfile.get()
    except DatabaseError:  # start.bat backs up before an update is applied; the daily check copies it afterwards
        return None
    if not c.backup_folder:
        return None
    error = ""
    try:
        base = Path(c.backup_folder)
        if not base.is_dir():
            raise FileNotFoundError("The folder was not found. Is the pen drive plugged in, or Google Drive running?")
        with _lock:
            folder = base / SECOND
            folder.mkdir(exist_ok=True)
            _copy(backup, folder / backup.name)
            for f in _mine(folder)[:-KEEP]:
                f.unlink()
            uploads = Path(settings.MEDIA_ROOT)
            for f in (uploads.rglob("*") if uploads.is_dir() else ()):
                if f.is_file():
                    to = folder / "uploads" / f.relative_to(uploads)
                    if not to.is_file() or to.stat().st_size != f.stat().st_size:
                        to.parent.mkdir(parents=True, exist_ok=True)
                        _copy(f, to)
    except OSError as e:
        error = str(e.strerror or e)[:200]
    values = {"backup_error": error} if error else {"backup_error": "", "backup_copied_at": timezone.now()}
    CompanyProfile.objects.filter(pk=c.pk).update(**values)
    return error


def warning(c):
    """What to tell the staff when the second copy has not worked for some days, else None."""
    if not c.backup_folder:
        return None
    if c.backup_copied_at and timezone.now() - c.backup_copied_at < timedelta(days=WARN_AFTER_DAYS):
        return None
    when = f"Last copied on {timezone.localtime(c.backup_copied_at):%d %b}." if c.backup_copied_at else "Not copied yet."
    return f"{when} {c.backup_error or 'MillDesk was not running.'} Ask the manager to check Settings > Backups."


def run_if_due():
    """One backup a day, and one second copy a day (tried again until it works)."""
    from .models import CompanyProfile
    last, today = newest(), timezone.localdate()
    if last is None or datetime.fromtimestamp(last.stat().st_mtime).date() != today:
        last = make()
    copied = CompanyProfile.get().backup_copied_at
    if not copied or timezone.localtime(copied).date() != today:
        copy_second(last)


def _loop():
    time.sleep(20)
    while True:
        try:
            run_if_due()
        except Exception:  # a failed backup must never stop the app; it is tried again
            log.exception("Automatic backup failed")
        finally:
            connection.close()
        time.sleep(30 * 60)


def start_daily():
    """Called once by the web server. The demo has nothing worth backing up."""
    if not settings.MILLDESK_DEMO:
        threading.Thread(target=_loop, name="daily-backup", daemon=True).start()
