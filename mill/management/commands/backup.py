"""Safe copy of the live database (SQLite online backup — works while people are using the app)."""
import sqlite3
from datetime import datetime

from django.conf import settings
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Back up the database into the backups folder (keeps the last 60)."

    def handle(self, *args, **o):
        src = Path(str(settings.DATABASES["default"]["NAME"]))
        if not src.is_file():
            raise CommandError(f"Database file not found: {src}")
        folder = settings.BASE_DIR / "backups"
        folder.mkdir(exist_ok=True)
        dest = folder / f"{src.stem}-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        a, b = sqlite3.connect(src), sqlite3.connect(dest)
        try:
            a.backup(b)
        finally:
            b.close()
            a.close()
        old = sorted(folder.glob(f"{src.stem}-*.sqlite3"))[:-60]
        for f in old:
            f.unlink()
        self.stdout.write(self.style.SUCCESS(f"Backup saved: {dest}"))
