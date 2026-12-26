"""Realistic sample data (about two months) for showing the client. Runs only on the demo database."""
import random
from datetime import timedelta
from decimal import Decimal as D

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from mill import models as m

FARMERS = [
    ("Bandi Ramulu", "Solipur", "Ghanpur"), ("Gaddam Venkataiah", "Ghanpur", "Ghanpur"),
    ("Kummari Anjaneyulu", "Kothakota", "Kothakota"), ("Mekala Sathyanarayana", "Pebbair", "Pebbair"),
    ("Pittala Narsimha", "Solipur", "Ghanpur"), ("Boya Lakshmamma", "Amarchinta", "Amarchinta"),
    ("Chakali Yadagiri", "Wanaparthy", "Wanaparthy"), ("Erra Srinivas Reddy", "Pangal", "Pangal"),
    ("Golla Mallesh", "Ghanpur", "Ghanpur"), ("Kavali Balraj", "Kothakota", "Kothakota"),
    ("Madiga Shankar", "Gopalpet", "Gopalpet"), ("Nalla Krishna Reddy", "Peddamandadi", "Peddamandadi"),
]
BANKS = [("State Bank of India", "SBIN0020731"), ("Telangana Grameena Bank", "SBIN0RRDCGB"),
         ("Union Bank of India", "UBIN0820865"), ("Canara Bank", "CNRB0012345")]
BUYERS = [
    ("Sri Lakshmi Rice Traders", "TRADER", "Hyderabad", "36AAAPL1234C1Z5", 15),
    ("Annapurna Grain Merchants", "TRADER", "Mahabubnagar", "36ABCFA4321D1Z2", 10),
    ("Venkateshwara Kirana Wholesale", "RETAIL", "Kurnool", "37AAKFV9876E1Z1", 7),
    ("Deccan Agro Exports", "EXPORT", "Visakhapatnam", "37AADCD5555F1Z9", 30),
    ("Sai Brick Industries (husk)", "HUSK", "Wanaparthy", "", 7),
    ("Ravi Solvent Oils (bran)", "BRAN", "Jadcherla", "36AAECR2222G1Z3", 15),
]


def use_dummy_numbers():
    """Sample people get numbers that cannot belong to anyone. Also cleans demo files made by older versions."""
    names = [f[0] for f in FARMERS]
    for i, f in enumerate(m.Farmer.objects.filter(name__in=names).order_by("pk"), 1):
        m.Farmer.objects.filter(pk=f.pk).update(
            phone=f"{i:010d}", account_no=f"{i:011d}" if f.account_no else "")
    for i, b in enumerate(m.Buyer.objects.filter(name__in=[b[0] for b in BUYERS]).order_by("pk"), 101):
        m.Buyer.objects.filter(pk=b.pk).update(phone=f"{i:010d}")
    m.Broker.objects.filter(name="Mallaiah (commission agent)").update(phone=f"{201:010d}")


def set_demo_rates():
    """Give the demo a rate for yesterday and today, so the rate board is lit whenever it is opened."""
    today = timezone.localdate()
    if m.DailyRate.objects.filter(date=today).exists():
        return
    names = ["RNR 15048 (Telangana Sona)", "BPT 5204 (Samba Masuri)", "KNM 1638", "Jai Sriram"]
    items = [("variety", v) for v in m.PaddyVariety.objects.filter(name__in=names)]
    items += [("product", p) for p in m.Product.objects.filter(kind__in=["RICE", "BROKEN", "BRAN"])]
    for i, (field, item) in enumerate(items):
        if item.usual_rate:
            m.DailyRate.objects.get_or_create(date=today - timedelta(days=1), **{field: item},
                                              defaults={"rate": item.usual_rate + (-50, 0, 30)[i % 3]})
            m.DailyRate.objects.create(date=today, rate=item.usual_rate, **{field: item})


def add_sortex_to_old_demo():
    """Demo files made before broken rice was split have no Sortex figures. Give each batch a small Sortex quantity."""
    sortex = m.Product.objects.filter(name="Broken Rice - Sortex").first()
    if not sortex or m.MillingOutput.objects.filter(product=sortex).exists():
        return
    rnd = random.Random(43)
    for b in m.MillingBatch.objects.filter(outputs__product__name="Broken Rice - Normal (Milling)").distinct():
        qty = D(str(round(float(b.paddy_qtl) * rnd.uniform(0.008, 0.015), 2)))
        if b.total_output_qtl + qty <= b.paddy_qtl:
            m.MillingOutput.objects.create(batch=b, product=sortex, qty_qtl=qty)
    if not sortex.usual_rate:
        m.Product.objects.filter(pk=sortex.pk).update(usual_rate=2700)
    today = timezone.localdate()
    for day, rate in ((today - timedelta(days=1), 2650), (today, 2700)):
        m.DailyRate.objects.get_or_create(date=day, product=sortex, defaults={"rate": rate})


class Command(BaseCommand):
    help = "Fill the DEMO database with sample data. Refuses to touch the real database."

    def handle(self, *args, **o):
        if not str(settings.DATABASES["default"]["NAME"]).endswith("demo.sqlite3"):
            raise CommandError("Demo data goes only into the demo database. Run with MILLDESK_DB=demo (use demo.bat).")
        if m.PaddyPurchase.objects.exists():
            use_dummy_numbers()
            add_sortex_to_old_demo()
            set_demo_rates()
            self.stdout.write("Demo data already present.")
            return
        call_command("setup_mill", manager="manager", password="demo1234")
        for uid, name, role in (("clerk", "Ravi (clerk)", "Clerk"), ("owner", "Owner", "Owner")):
            if not User.objects.filter(username=uid).exists():
                u = User.objects.create_user(uid, password="demo1234", first_name=name)
                u.groups.set([Group.objects.get(name=role)])

        rnd = random.Random(42)
        today = timezone.localdate()
        start = today - timedelta(days=60)
        admin = User.objects.get(username="manager")
        c = m.CompanyProfile.get()
        # Placeholder bank/tax details for the demo only. The real ones are entered in Settings.
        m.CompanyProfile.objects.filter(pk=c.pk).update(
            gstin="36AAAAA0000A1Z5", bank_name="DEMO BANK", bank_account="000000000000",
            bank_branch_ifsc="DEMO BRANCH & DEMO0000000")
        c = m.CompanyProfile.get()

        rates = {"RNR 15048 (Telangana Sona)": 3450, "BPT 5204 (Samba Masuri)": 3300, "KNM 1638": 3150,
                 "Jai Sriram": 3900, "MTU 1010": 2600}
        for name, rate in rates.items():
            m.PaddyVariety.objects.filter(name=name).update(usual_rate=rate)
        sell = {"RNR Rice": 5430, "Sona Masuri Rice": 5200, "Boiled Rice": 4600, "Broken Rice - Normal (Milling)": 2400,
                "Broken Rice - Sortex": 2700,
                "Rice Bran (Tavudu)": 2100, "Rice Husk (Ooka)": 480, "Rejection Rice / Kanki": 1700}
        for name, rate in sell.items():
            m.Product.objects.filter(name=name).update(usual_rate=rate)
        m.Product.objects.filter(name="RNR Rice").update(min_stock_qtl=100)

        broker = m.Broker.objects.create(name="Mallaiah (commission agent)", phone="9848012345", commission_per_qtl=10)
        farmers = []
        for i, (name, village, mandal) in enumerate(FARMERS):
            bank, ifsc = BANKS[i % len(BANKS)]
            farmers.append(m.Farmer.objects.create(
                name=name, father_name="", phone=f"98{rnd.randint(10000000, 99999999)}", village=village, mandal=mandal,
                district="Wanaparthy", account_holder=name, bank_name=bank, account_no=str(rnd.randint(10**10, 10**11)),
                ifsc=ifsc, land_acres=D(rnd.choice([2, 3, 4.5, 5, 6, 8, 10])), created_by=admin,
                aadhaar_last4=str(rnd.randint(1000, 9999))))
        farmers[-1].account_no = ""  # one farmer without bank details, to show the warning
        farmers[-1].ifsc = ""
        farmers[-1].save()

        buyers = [m.Buyer.objects.create(name=n, kind=k, city=city, gstin=g, credit_days=cd,
                                         phone=f"99{rnd.randint(10000000, 99999999)}", address=f"Main Road, {city}",
                                         state_name="Andhra Pradesh" if g.startswith("37") else "Telangana",
                                         state_code=g[:2] or "36", created_by=admin)
                  for n, k, city, g, cd in BUYERS]
        gang = m.Labourer.objects.first()
        m.Labourer.objects.create(name="Hamali gang 2", gang="Gang 2", pay_type="HAMALI", rate=5)
        m.Labourer.objects.create(name="Srinu (mill operator)", pay_type="DAILY", rate=750)

        variety = {v.name: v for v in m.PaddyVariety.objects.all()}
        product = {p.name: p for p in m.Product.objects.all()}
        main_varieties = ["RNR 15048 (Telangana Sona)", "BPT 5204 (Samba Masuri)", "KNM 1638", "Jai Sriram"]

        cmr = m.CMRAllotment.objects.create(
            season="Kharif 2026-27", agency="TGCSCL (Civil Supplies)", order_no="TGCSC/WNP/CMR/2026/118",
            order_date=start + timedelta(days=5), variety=variety["MTU 1010"], rice_type="RAW",
            paddy_allotted_qtl=D(1200), delivery_due=today + timedelta(days=40), milling_charge_per_qtl=D(10),
            bank_guarantee_amount=D(1500000), bank_guarantee_expiry=today + timedelta(days=25), created_by=admin)

        # Day by day, in the order a real mill works: inward -> milling -> govt delivery -> sales.
        from mill.services import product_balance, variety_balance

        def mill(day, vname, qtl, rice_product, rice_type="RAW", allot=None):
            b = m.MillingBatch.objects.create(date=day, variety=variety[vname], rice_type=rice_type, paddy_qtl=D(qtl),
                                              cmr_allotment=allot, machine_hours=D(rnd.randint(14, 20)),
                                              power_units=D(qtl * rnd.randint(38, 46) // 10), created_by=admin)
            parts = [(rice_product, rnd.uniform(0.655, 0.69)), ("Broken Rice - Normal (Milling)", rnd.uniform(0.025, 0.04)),
                     ("Broken Rice - Sortex", rnd.uniform(0.008, 0.015)),
                     ("Rice Bran (Tavudu)", rnd.uniform(0.07, 0.08)),
                     ("Rejection Rice / Kanki", rnd.uniform(0.005, 0.01))]
            # Husk is what remains after a small milling loss, so a batch never adds up to more than its paddy.
            parts.append(("Rice Husk (Ooka)", 1 - sum(frac for _, frac in parts) - rnd.uniform(0.005, 0.015)))
            for name, frac in parts:
                m.MillingOutput.objects.create(batch=b, product=product[name], qty_qtl=D(str(round(qtl * frac, 2))))

        rice_of = {"RNR 15048 (Telangana Sona)": "RNR Rice", "BPT 5204 (Samba Masuri)": "Sona Masuri Rice",
                   "KNM 1638": "RNR Rice", "Jai Sriram": "RNR Rice"}
        rice_buyers = [b for b in buyers if b.kind in ("TRADER", "RETAIL", "EXPORT")]
        bag_notes = ["200 BAGS RED MEZBAAN\n200 BAGS GREEN MEZBAAN", "300 BAGS GREEN ABBAHUZUR", "250 BAGS KNM STREAM RICE"]
        lots = {30: ("L-101", "ACCEPTED", None), 26: ("L-102", "ACCEPTED", None), 22: ("L-103", "REJECTED", None),
                16: ("L-104", "ACCEPTED", "L-103"), 9: ("L-105", "CUT", None), 4: ("L-106", "INSPECT", None),
                2: ("L-107", "SENT", None)}
        made = {}
        loaders = m.Labourer.objects.get(name="Hamali gang 2")

        for d in range(61):
            day = start + timedelta(days=d)
            ago = (today - day).days
            for k in range(rnd.choice([1, 2, 2, 3])):
                vname = rnd.choice(main_varieties)
                bags = rnd.randint(60, 180)
                p = m.PaddyPurchase.objects.create(
                    date=day, source="PRIVATE", farmer=rnd.choice(farmers), variety=variety[vname],
                    broker=broker if rnd.random() < 0.3 else None, vehicle_no=f"TS32T{rnd.randint(1000, 9999)}",
                    weighbridge_slip=str(4000 + d * 3 + k), bags=bags, gross_kg=D(bags * rnd.randint(40, 44) + 7200),
                    tare_kg=D(7200), moisture_pct=D(rnd.choice(["16.5", "17", "17.5", "18", "18.5", "19"])),
                    rate_per_qtl=D(rates[vname] + rnd.choice([-50, 0, 0, 50])), created_by=admin)
                m.LabourWork.objects.create(date=day, labourer=gang, work="UNLOAD", bags=bags, purchase=p, created_by=admin)
            if d % 6 == 2 and d < 50:
                bags = rnd.randint(250, 300)
                m.PaddyPurchase.objects.create(
                    date=day, source="CMR", cmr_allotment=cmr, variety=variety["MTU 1010"], bags=bags,
                    gross_kg=D(bags * 40 + 9000), tare_kg=D(9000), moisture_pct=D("17"),
                    vehicle_no=f"TS07U{rnd.randint(1000, 9999)}", created_by=admin)
            # Milling (mill keeps a few days of paddy in the godown)
            if d >= 2:
                for vname in main_varieties:
                    have = variety_balance(variety[vname])
                    if have > 50:
                        mill(day, vname, int(have * D("0.6")), rice_of[vname])
                if d % 4 == 1:
                    have = variety_balance(variety["MTU 1010"])
                    if have > 100:
                        mill(day, "MTU 1010", int(have), "Boiled Rice", "RAW", cmr)
            # Govt lots and their quality-check results
            if ago in lots and product_balance(product["Boiled Rice"]) >= 80:
                lot, status, redo = lots[ago]
                dlv = m.CMRDelivery(allotment=cmr, lot_no=lot, sent_on=day, depot="FCI Depot, Mahabubnagar",
                                    vehicle_no=f"TS06T{rnd.randint(1000, 9999)}", product=product["Boiled Rice"],
                                    bags=160, qty_qtl=D(80), status=status, redelivery_of=made.get(redo), created_by=admin)
                if status in ("ACCEPTED", "CUT", "REJECTED"):
                    dlv.result_on = day + timedelta(days=rnd.randint(2, 4))
                    dlv.moisture_pct, dlv.broken_pct = D("13.8"), D(rnd.choice(["6.5", "8.2"]))
                if status in ("ACCEPTED", "CUT"):
                    dlv.ack_no = f"FCI/MBNR/ACK/{rnd.randint(10000, 99999)}"
                if status == "CUT":
                    dlv.accepted_qtl, dlv.value_cut = D(77), D(8400)
                if status == "REJECTED":
                    dlv.broken_pct = D("14.2")
                    dlv.rejection_reason = "Broken grains 14.2% - above the 10% limit for raw rice. Lot returned."
                dlv.save()
                made[lot] = dlv
            # Rice sales most days; by-products weekly
            for pname in ("RNR Rice", "Sona Masuri Rice"):
                have = product_balance(product[pname])
                if have < 30 or rnd.random() < 0.3:
                    continue
                qty = D(min(int(have * D("0.7")), rnd.randint(60, 170)))
                b = rnd.choice(rice_buyers)
                s = m.Sale.objects.create(date=day, buyer=b, sale_type="EXPORT" if b.kind == "EXPORT" else "DOMESTIC",
                                          vehicle_no=f"TS32U{rnd.randint(1000, 9999)}",
                                          eway_bill_no=str(rnd.randint(10**11, 10**12)), destination=b.city,
                                          port="Visakhapatnam" if b.kind == "EXPORT" else "",
                                          country="UAE" if b.kind == "EXPORT" else "", created_by=admin)
                m.SaleItem.objects.create(sale=s, product=product[pname], qty_qtl=qty, bags=int(qty * 2),
                                          rate_per_qtl=D(sell[pname] + rnd.choice([-80, 0, 40])),
                                          description=rnd.choice(bag_notes))
                s.recalc()
                m.LabourWork.objects.create(date=day, labourer=loaders, work="LOAD", bags=int(qty * 2), sale=s,
                                            created_by=admin)
            if d % 7 == 6:
                for pname, kind in (("Rice Husk (Ooka)", "HUSK"), ("Rice Bran (Tavudu)", "BRAN"),
                                    ("Broken Rice - Normal (Milling)", "TRADER"),
                                    ("Broken Rice - Sortex", "TRADER"), ("Rejection Rice / Kanki", "TRADER")):
                    have = product_balance(product[pname])
                    if have > 20:
                        b = next(x for x in buyers if x.kind == kind)
                        s = m.Sale.objects.create(date=day, buyer=b, vehicle_no=f"TS32V{rnd.randint(1000, 9999)}",
                                                  created_by=admin)
                        m.SaleItem.objects.create(sale=s, product=product[pname], rate_per_qtl=D(sell[pname]),
                                                  qty_qtl=(have * D("0.9")).quantize(D("1")))
                        s.recalc()

        account = m.MillAccount.objects.create(name="DEMO BANK", holder=c.name, bank_name="DEMO BANK", account_no="000000000000")
        for p in m.PaddyPurchase.objects.filter(source__in=m.PaddyPurchase.BOUGHT, due_date__lt=today):
            if rnd.random() < 0.94:
                m.FarmerPayment.objects.create(purchase=p, date=p.due_date + timedelta(days=rnd.choice([0, 0, 1, 2])),
                                               amount=p.net_payable, mode="NEFT", from_account=account,
                                               reference=f"SBIN{rnd.randint(10**11, 10**12)}", created_by=admin)
        for s in m.Sale.objects.filter(due_date__lt=today):
            if rnd.random() < 0.9:
                m.BuyerReceipt.objects.create(sale=s, date=s.due_date, amount=s.grand_total, mode="NEFT", to_account=account,
                                              reference=f"UTR{rnd.randint(10**9, 10**10)}", created_by=admin)

        # Hold some rice for a price rise
        rnr = product_balance(product["RNR Rice"])
        if rnr > 80:
            m.StockHold.objects.create(product=product["RNR Rice"], qty_qtl=(rnr * D("0.4")).quantize(D("1")),
                                       held_on=today - timedelta(days=12), rate_today=D(5300), target_rate=D(5800),
                                       review_on=today + timedelta(days=5),
                                       reason="Fine rice prices rising after export push", created_by=admin)

        # Expenses & maintenance
        for d in range(0, 61, 3):
            day = start + timedelta(days=d)
            m.Expense.objects.create(date=day, category="FUEL", description="Diesel for generator & loader",
                                     amount=D(rnd.randint(4000, 9000)), paid_to="HP Fuel Station, Ghanpur", mode="UPI", created_by=admin)
        for month_ago in (2, 1, 0):
            day = (today.replace(day=1) - timedelta(days=30 * month_ago)).replace(day=5)
            if day < start:
                continue
            m.Expense.objects.create(date=day, category="POWER", description="TSSPDCL electricity bill (HT service)",
                                     amount=D(rnd.randint(180000, 240000)), paid_to="TSSPDCL", mode="NEFT", created_by=admin)
            m.Expense.objects.create(date=day, category="SALARY", description="Staff salaries", amount=D(165000),
                                     mode="NEFT", created_by=admin)
            m.Expense.objects.create(date=day, category="GUNNY", description="New gunny bags (2000)",
                                     amount=D(52000), paid_to="Sri Sai Gunny Traders", mode="NEFT", created_by=admin)
        husker = m.Machine.objects.get(name="Paddy husker (rubber roll)")
        m.MaintenanceLog.objects.create(machine=husker, date=today - timedelta(days=33), kind="PART",
                                        work_done="Rubber rolls replaced", cost=D(18500), done_by="Satake service", downtime_hours=D(3))
        m.MaintenanceLog.objects.create(machine=m.Machine.objects.get(name="Colour sorter"), date=today - timedelta(days=20),
                                        kind="SERVICE", work_done="Ejector cleaning & calibration", cost=D(6500), downtime_hours=D(2))
        m.Reminder.objects.create(title="Renew FSSAI licence", due_on=today + timedelta(days=2), created_by=admin)

        use_dummy_numbers()
        set_demo_rates()
        call_command("backup")
        self.stdout.write(self.style.SUCCESS(
            "Demo ready. Logins (password demo1234): manager, clerk, owner."))
