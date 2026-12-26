"""Safe copy of the live database (SQLite online backup, works while people are using the app)."""
from django.core.management.base import BaseCommand, CommandError

from mill import backups


class Command(BaseCommand):
    help = "Back up the database into the backups folder (keeps the last 60), and to the second folder if one is set."

    def handle(self, *args, **o):
        try:
            dest = backups.make()
        except FileNotFoundError as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(f"Backup saved: {dest}"))
        error = backups.copy_second(dest)
        if error:
            self.stdout.write(self.style.WARNING(f"Second copy failed: {error}"))
        elif error == "":
            self.stdout.write(self.style.SUCCESS("Second copy saved."))
