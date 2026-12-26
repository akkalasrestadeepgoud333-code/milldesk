"""First-time setup: roles, company profile, Telangana paddy varieties, products, machines, first manager login."""
from decimal import Decimal

from django.contrib.auth.models import Group, Permission, User
from django.core.management.base import BaseCommand

from mill import models as m

# Kharif 2026-27 Telangana: MSP common ₹2,441, Grade A ₹2,461; ₹500/qtl state bonus on notified fine varieties.
VARIETIES = [
    ("RNR 15048 (Telangana Sona)", "FINE", "2461", "500"),
    ("BPT 5204 (Samba Masuri)", "FINE", "2461", "500"),
    ("KNM 1638", "FINE", "2461", "500"),
    ("KNM 7715", "FINE", "2461", "500"),
    ("WGL 44", "FINE", "2461", "500"),
    ("HMT Sona", "FINE", "2461", "500"),
    ("Jai Sriram", "FINE", "2461", "500"),
    ("Sona Masuri", "FINE", "2461", "0"),
    ("MTU 1010", "COMMON", "2441", "0"),
    ("Common (dodda) paddy", "COMMON", "2441", "0"),
]
# HSN: 10063010 as on the client's current invoices; 10064000 broken rice; 23024000 bran; 12130000 husk.
PRODUCTS = [
    ("RNR Rice", "RICE", "RNR 15048 (Telangana Sona)", "10063010"),
    ("Sona Masuri Rice", "RICE", "BPT 5204 (Samba Masuri)", "10063010"),
    ("Boiled Rice", "RICE", None, "10063010"),
    ("Broken Rice - Normal (Milling)", "BROKEN", None, "10064000"),
    ("Broken Rice - Sortex", "BROKEN", None, "10064000"),
    ("Rice Bran (Tavudu)", "BRAN", None, "23024000"),
    ("Rice Husk (Ooka)", "HUSK", None, "12130000"),
    ("Rejection Rice / Kanki", "REJECT", None, "10064000"),
]
MACHINES = [
    ("Pre-cleaner", "Cleaning", 90), ("De-stoner", "Cleaning", 90), ("Paddy husker (rubber roll)", "Husking", 30),
    ("Paddy separator", "Husking", 90), ("Whitener / polisher", "Polishing", 60), ("Silky polisher", "Polishing", 60),
    ("Colour sorter", "Sorting", 90), ("Length grader", "Grading", 120), ("Dryer", "Drying", 120),
    ("Boiler", "Parboiling", 180), ("Weighbridge", "Weighing", 365), ("Generator", "Power", 90),
]


# Part of each variety's name as the government market list writes it (spaces and dashes are ignored).
MARKET_NAMES = {"RNR 15048 (Telangana Sona)": "RNR", "BPT 5204 (Samba Masuri)": "BPT", "KNM 1638": "1638",
                "KNM 7715": "7715", "WGL 44": "WGL", "HMT Sona": "HMT", "Jai Sriram": "Sriram", "MTU 1010": "1010",
                "Sona Masuri": "Sona Masuri",  # what Wanaparthy itself reports: "Sona Masuri (OLD)"
               
                "Common (dodda) paddy": "Common, Coarse"}


class Command(BaseCommand):
    help = "Prepare MillDesk for first use (safe to run again)."

    def add_arguments(self, parser):
        parser.add_argument("--manager", default="manager", help="Login ID for the first manager")
        parser.add_argument("--password", default=None, help="Password for the first manager")
        parser.add_argument("--ask", action="store_true", help="Let the person at the keyboard choose the password")

    def ask_password(self, login):
        """Typed letters stay visible on purpose: a hidden prompt looks frozen to someone new to it."""
        self.stdout.write(f"\nChoose a password for the manager login (ID: {login}). At least 6 characters.")
        while True:
            try:
                pw = input("Type the password and press Enter: ").strip()
            except EOFError:  # nobody at the keyboard: a random password is made instead
                return None
            if len(pw) >= 6:
                return pw
            self.stdout.write("Too short. Use at least 6 characters.")

    def handle(self, *args, **o):
        for name in ("Manager", "Clerk", "Owner"):
            Group.objects.get_or_create(name=name)
        m.CompanyProfile.get()

        for name, grade, msp, bonus in VARIETIES:
            m.PaddyVariety.objects.get_or_create(name=name, defaults={
                "grade": grade, "msp_rate": Decimal(msp), "bonus_rate": Decimal(bonus),
                "market_names": MARKET_NAMES.get(name, "")})
        for name, kind, variety, hsn in PRODUCTS:
            v = m.PaddyVariety.objects.filter(name=variety).first() if variety else None
            m.Product.objects.get_or_create(name=name, defaults={"kind": kind, "variety": v, "hsn": hsn})
        for name, section, days in MACHINES:
            m.Machine.objects.get_or_create(name=name, defaults={"section": section, "service_every_days": days})
        if not m.Labourer.objects.exists():
            m.Labourer.objects.create(name="Hamali gang 1", gang="Gang 1", pay_type="HAMALI",
                                      rate=m.CompanyProfile.get().hamali_per_bag)

        if not User.objects.filter(is_superuser=True).exists():
            pw = o["password"]
            chosen = bool(pw)
            if not pw and o["ask"]:
                pw = self.ask_password(o["manager"])
                chosen = bool(pw)
            if not pw:
                import secrets
                pw = secrets.token_urlsafe(6)
            u = User.objects.create_superuser(o["manager"], password=pw, first_name="Manager")
            u.groups.set([Group.objects.get(name="Manager")])
            u.user_permissions.set(Permission.objects.filter(content_type__app_label="mill"))
            self.stdout.write(self.style.SUCCESS(f"Manager login created. ID: {o['manager']}  password: {pw}"))
            self.stdout.write("Write this down and keep it safe." if chosen
                              else "Write this down, then change it in Settings > Logins.")
        elif o["ask"]:
            self.stdout.write("A manager login already exists, so its password was not changed.")
        self.stdout.write(self.style.SUCCESS("MillDesk is ready."))
