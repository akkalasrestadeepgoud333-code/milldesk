"""Opens the main screens once without a browser. The updater uses it to decide whether to keep a new version."""
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import Client

PAGES = ["/dashboard/", "/daybook/", "/purchases/", "/purchases/new/", "/milling/new/", "/sales/new/", "/stock/", "/payments/run/",
         "/reports/", "/settings/", "/owner/"]


class Command(BaseCommand):
    help = "Check that MillDesk opens. Changes nothing."

    def handle(self, *args, **o):
        call_command("check")
        settings.ALLOWED_HOSTS = ["*"]
        settings.MARKET_KEY = ""  # no internet calls from here
        c = Client()
        if c.get("/login/").status_code != 200:
            raise CommandError("The login page does not open")
        boss = User.objects.filter(is_superuser=True, is_active=True).first()
        if boss:
            with transaction.atomic():
                c.force_login(boss)
                for page in PAGES:
                    code = c.get(page).status_code
                    if code != 200:
                        raise CommandError(f"{page} answered {code}")
                transaction.set_rollback(True)
        self.stdout.write(self.style.SUCCESS("MillDesk opens correctly."))
