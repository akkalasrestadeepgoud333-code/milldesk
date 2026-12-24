import io
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import market
from . import models as m
from .models import D0
from . import services as s
from .utils import amount_in_words, inr


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("setup_mill", manager="boss", password="pass1234", stdout=io.StringIO())
        cls.manager = User.objects.get(username="boss")
        cls.clerk = User.objects.create_user("clerk", password="pass1234", first_name="Clerk")
        cls.clerk.groups.set([Group.objects.get(name="Clerk")])
        cls.owner = User.objects.create_user("owner", password="pass1234", first_name="Owner")
        cls.owner.groups.set([Group.objects.get(name="Owner")])
        cls.v = m.PaddyVariety.objects.get(name="RNR 15048 (Telangana Sona)")
        cls.rice = m.Product.objects.get(name="RNR Rice")
        cls.husk = m.Product.objects.get(name="Rice Husk (Ooka)")
        cls.farmer = m.Farmer.objects.create(name="Bandi Ramulu", phone="9848011111", village="Solipur",
                                             account_no="12345678901", ifsc="SBIN0020731", bank_name="SBI")
        cls.buyer = m.Buyer.objects.create(name="Test Traders", credit_days=10, phone="9999988888")


class CalculationTests(Base):
    def test_amount_in_words_matches_client_invoice(self):
        # From the client's invoice no. 318
        self.assertEqual(amount_in_words(D("847080")), "INR Eight Lakh Forty Seven Thousand Eighty Only")
        self.assertEqual(amount_in_words(D("12500000.50")), "INR One Crore Twenty Five Lakh and Fifty paise Only")
        self.assertEqual(inr(D("847080")), "8,47,080.00")
        self.assertEqual(inr(D("1234567.5")), "12,34,567.50")

    def test_purchase_deductions(self):
        p = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, bags=100, gross_kg=D(12000),
                                           tare_kg=D(7000), moisture_pct=D(19), rate_per_qtl=D(3000),
                                           hamali_charged=D(500))
        self.assertEqual(p.net_weight_kg, D("5000.00"))
        self.assertEqual(p.bag_deduction_kg, D("60.00"))           # 100 × 0.6 kg
        self.assertEqual(p.moisture_deduction_kg, D("98.80"))      # (5000-60) × 2% above 17%
        self.assertEqual(p.final_weight_kg, D("4841.20"))
        self.assertEqual(p.gross_amount, D("145236.00"))           # 48.412 qtl × 3000
        self.assertEqual(p.net_payable, D("144736.00"))
        self.assertEqual(p.due_date, p.date + timedelta(days=15))
        self.assertEqual(p.status, "DUE")

    def test_payment_status_and_no_overpay(self):
        p = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(10100), tare_kg=D(100),
                                           rate_per_qtl=D(3000))
        m.FarmerPayment.objects.create(purchase=p, amount=D(100000), reference="X1")
        p.refresh_from_db()
        self.assertEqual(p.status, "PART")
        self.client.force_login(self.clerk)
        r = self.client.post(reverse("purchase_pay", args=[p.pk]),
                             {"date": timezone.localdate(), "amount": "999999", "mode": "NEFT", "reference": "X2"})
        self.assertContains(r, "pending on this slip")
        r = self.client.post(reverse("purchase_pay", args=[p.pk]),
                             {"date": timezone.localdate(), "amount": str(p.balance), "mode": "NEFT", "reference": "X2"})
        p.refresh_from_db()
        self.assertEqual(p.status, "PAID")

    def test_cmr_paddy_is_not_paid(self):
        a = m.CMRAllotment.objects.create(season="K", order_no="O1", paddy_allotted_qtl=D(100))
        p = m.PaddyPurchase.objects.create(source="CMR", cmr_allotment=a, variety=self.v, gross_kg=D(10000),
                                           tare_kg=D(0), rate_per_qtl=D(3000))
        self.assertEqual(p.net_payable, 0)
        self.assertEqual(p.status, "NA")
        self.assertEqual(a.outturn_pct, D("67.00"))
        self.assertEqual(a.rice_due_qtl, D("67.000"))

    def test_stock_flow_and_rejected_lot_comes_back(self):
        m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(20000), tare_kg=D(0), rate_per_qtl=D(1))
        b = m.MillingBatch.objects.create(variety=self.v, paddy_qtl=D(150))
        m.MillingOutput.objects.create(batch=b, product=self.rice, qty_qtl=D(100))
        self.assertEqual(s.variety_balance(self.v), D("50.000"))
        self.assertEqual(b.outturn_pct, D("66.67"))
        self.assertTrue(b.below_standard)
        a = m.CMRAllotment.objects.create(season="K", order_no="O1", paddy_allotted_qtl=D(100))
        d = m.CMRDelivery.objects.create(allotment=a, lot_no="L1", depot="FCI", product=self.rice, qty_qtl=D(40))
        self.assertEqual(s.product_balance(self.rice), D("60.000"))
        d.status, d.rejection_reason = "REJECTED", "Broken too high"
        d.save()
        self.assertEqual(s.product_balance(self.rice), D("100.000"))
        sale = m.Sale.objects.create(buyer=self.buyer)
        m.SaleItem.objects.create(sale=sale, product=self.rice, qty_qtl=D(30), rate_per_qtl=D(5430))
        sale.recalc()
        self.assertEqual(sale.grand_total, D("162900.00"))
        self.assertEqual(sale.doc_title, "Bill of Supply")
        self.assertEqual(s.product_balance(self.rice), D("70.000"))
        m.StockHold.objects.create(product=self.rice, qty_qtl=D(20))
        row = next(r for r in s.product_stock() if r["product"] == self.rice)
        self.assertEqual(row["available"], D("50.000"))

    def test_invoice_numbering_continues_from_tally(self):
        s1 = m.Sale.objects.create(buyer=self.buyer)
        s2 = m.Sale.objects.create(buyer=self.buyer)
        self.assertEqual((s1.number, s2.number), (319, 320))

    def test_reminders_and_whatsapp(self):
        p = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(5000), tare_kg=D(0),
                                           rate_per_qtl=D(3000), date=timezone.localdate() - timedelta(days=20))
        items = s.reminders()
        mine = [i for i in items if i["group"] == "Farmer payments"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["level"], "red")
        self.assertTrue(mine[0]["whatsapp"].startswith("https://wa.me/919848011111?text="))
        self.assertIn(p.number, s.farmer_due_message(p, p.balance))

    @override_settings(MILLDESK_DEMO=True)
    def test_demo_whatsapp_is_not_addressed_to_anyone(self):
        self.assertEqual(s.whatsapp_link("9848011111", "hi"), "https://wa.me/?text=hi")


class PageTests(Base):
    def setUp(self):
        m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(20000), tare_kg=D(0), rate_per_qtl=D(3000))
        b = m.MillingBatch.objects.create(variety=self.v, paddy_qtl=D(100))
        m.MillingOutput.objects.create(batch=b, product=self.rice, qty_qtl=D(67))
        sale = m.Sale.objects.create(buyer=self.buyer)
        m.SaleItem.objects.create(sale=sale, product=self.rice, qty_qtl=D(10), rate_per_qtl=D(5430))
        sale.recalc()
        a = m.CMRAllotment.objects.create(season="K", order_no="O1", paddy_allotted_qtl=D(100))
        m.CMRDelivery.objects.create(allotment=a, lot_no="L1", depot="FCI", product=self.rice, qty_qtl=D(5))
        self.ids = {"p": m.PaddyPurchase.objects.first().pk, "b": b.pk, "s": sale.pk, "a": a.pk,
                    "d": m.CMRDelivery.objects.first().pk, "f": self.farmer.pk, "bu": self.buyer.pk,
                    "l": m.Labourer.objects.first().pk}

    def staff_urls(self):
        i = self.ids
        return ["/dashboard/", "/reminders/", "/daybook/", "/purchases/", "/purchases/new/", f"/purchases/{i['p']}/",
                f"/purchases/{i['p']}/slip/", f"/purchases/{i['p']}/pay/", f"/purchases/{i['p']}/edit/",
                "/payments/run/", "/payments/", "/farmers/", "/farmers/new/", f"/farmers/{i['f']}/",
                f"/farmers/{i['f']}/edit/", "/milling/", "/milling/new/", f"/milling/{i['b']}/", f"/milling/{i['b']}/edit/",
                "/cmr/", "/cmr/new/", f"/cmr/{i['a']}/", f"/cmr/{i['a']}/deliver/", f"/cmr/delivery/{i['d']}/",
                "/deliveries/", "/sales/", "/sales/new/", f"/sales/{i['s']}/", f"/sales/{i['s']}/print/",
                f"/sales/{i['s']}/edit/", f"/sales/{i['s']}/receive/", "/buyers/", "/buyers/new/", f"/buyers/{i['bu']}/",
                "/stock/", "/stock/hold/", "/stock/adjust/", "/labour/", "/labour/work/", "/labour/pay/",
                f"/labourers/{i['l']}/", "/labourers/", "/labour-work/", "/expenses/", "/expenses/new/",
                "/maintenance/", "/maintenance/new/", "/machines/", "/maintenance-log/", "/documents/", "/documents/new/",
                "/purchases/?export=csv", "/sales/?q=Test&status=DUE"]

    def test_every_staff_page_as_manager(self):
        self.client.force_login(self.manager)
        for url in self.staff_urls() + ["/reports/", "/settings/", "/settings/users/new/", "/varieties/", "/products/",
                                        "/brokers/", "/database/", "/database/mill/paddypurchase/", "/database/mill/sale/",
                                        "/owner/", "/owner/money/", "/owner/stock/", "/owner/govt/", "/owner/profit/?p=year"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_clerk_cannot_see_profit_or_delete(self):
        self.client.force_login(self.clerk)
        for url in self.staff_urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/reports/").status_code, 403)
        self.assertEqual(self.client.get("/settings/").status_code, 403)
        self.assertEqual(self.client.get(f"/farmers/{self.farmer.pk}/delete/").status_code, 403)
        self.assertNotEqual(self.client.get("/database/").status_code, 200)
        self.assertEqual(self.client.get("/owner/").status_code, 403)

    def test_owner_sees_only_owner_app(self):
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.get("/dashboard/"), "/owner/")
        for url in ("/owner/", "/owner/money/", "/owner/stock/", "/owner/govt/", "/owner/profit/"):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.get("/owner/"), "రైతులకు ఇవ్వాల్సింది")

    def test_login_required(self):
        self.assertEqual(self.client.get("/dashboard/").status_code, 302)
        self.assertEqual(self.client.get("/owner/").status_code, 302)

    def test_create_purchase_through_form(self):
        self.client.force_login(self.clerk)
        r = self.client.post("/purchases/new/", {
            "date": timezone.localdate(), "source": "PRIVATE", "farmer": self.farmer.pk, "variety": self.v.pk,
            "bags": 50, "gross_kg": "9500", "tare_kg": "7000", "moisture_pct": "17", "other_deduction_kg": "0",
            "rate_per_qtl": "3400", "hamali_charged": "0", "other_charges": "0", "buffer_days": "10", "add_hamali": "1"})
        self.assertEqual(r.status_code, 302)
        p = m.PaddyPurchase.objects.order_by("-id").first()
        self.assertEqual(p.final_weight_kg, D("2470.00"))
        self.assertEqual(p.created_by, self.clerk)
        self.assertTrue(p.labourwork_set.exists())

    def test_sale_form_blocks_selling_more_than_stock(self):
        self.client.force_login(self.clerk)
        data = {"date": timezone.localdate(), "buyer": self.buyer.pk, "sale_type": "DOMESTIC", "currency": "INR",
                "fx_rate": "1", "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000", "items-0-product": self.rice.pk, "items-0-qty_qtl": "500",
                "items-0-rate_per_qtl": "5430", "items-0-gst_rate": "0", "items-0-bags": "0"}
        r = self.client.post("/sales/new/", data)
        self.assertContains(r, "is in stock")
        data["items-0-qty_qtl"] = "20"
        r = self.client.post("/sales/new/", data)
        self.assertEqual(r.status_code, 302)
        sale = m.Sale.objects.order_by("-id").first()
        self.assertEqual(sale.grand_total, D("108600.00"))
        self.assertContains(self.client.get(f"/sales/{sale.pk}/print/"), "One Lakh Eight Thousand Six Hundred Only")

    def test_record_rejection_requires_reason(self):
        self.client.force_login(self.clerk)
        d = m.CMRDelivery.objects.first()
        base = {"lot_no": d.lot_no, "sent_on": d.sent_on, "depot": "FCI", "product": self.rice.pk, "bags": 0,
                "qty_qtl": "5", "frk_blended": "on", "accepted_qtl": "0", "value_cut": "0"}
        r = self.client.post(f"/cmr/delivery/{d.pk}/", {**base, "status": "REJECTED"})
        self.assertContains(r, "Write why FCI rejected")
        r = self.client.post(f"/cmr/delivery/{d.pk}/", {**base, "status": "ACCEPTED", "ack_no": "ACK1"})
        self.assertEqual(r.status_code, 302)
        d.refresh_from_db()
        self.assertEqual((d.status, d.accepted_qtl), ("ACCEPTED", D("5.000")))



class RealWorkflowTests(Base):
    """How the weighbridge clerk actually works: typing names, new farmers, two weighings, one payment for many slips."""

    def inward(self, **extra):
        data = {"date": timezone.localdate().isoformat(), "source": "PRIVATE", "variety": self.v.pk, "bags": 100,
                "gross_kg": "12000", "tare_kg": "7000", "moisture_pct": "17", "rate_per_qtl": "3000",
                "hamali_charged": "0", "other_charges": "0", "other_deduction_kg": "0", "buffer_days": "15"}
        data.update(extra)
        self.client.force_login(self.clerk)
        return self.client.post(reverse("purchases_new"), data)

    def test_lookup_finds_farmer_by_name_phone_or_village(self):
        self.client.force_login(self.clerk)
        for q in ("bandi", "ramulu", "11111", "solipur", "F0001"):
            r = self.client.get(reverse("lookup", args=["farmer"]), {"q": q}).json()["results"]
            self.assertEqual([x["id"] for x in r], [self.farmer.pk], q)
        self.assertEqual(self.client.get(reverse("lookup", args=["farmer"]), {"q": "zzz"}).json()["results"], [])

    def test_typed_name_without_clicking_suggestion_still_works(self):
        self.inward(farmer_text="bandi ramulu")
        self.assertEqual(m.PaddyPurchase.objects.get().farmer, self.farmer)

    def test_unknown_name_asks_for_phone_then_adds_new_farmer(self):
        r = self.inward(farmer_text="Kotla Narsimha")
        self.assertContains(r, "is not in the farmer list")
        self.assertFalse(m.PaddyPurchase.objects.exists())
        self.inward(farmer_text="Kotla Narsimha", new_farmer_phone="98490 22222", new_farmer_village="Ghanpur")
        p = m.PaddyPurchase.objects.get()
        self.assertEqual((p.farmer.name, p.farmer.phone, p.farmer.village), ("Kotla Narsimha", "9849022222", "Ghanpur"))
        self.assertEqual(p.farmer.created_by, self.clerk)

    def test_new_farmer_with_existing_phone_is_refused(self):
        r = self.inward(farmer_text="B. Ramulu", new_farmer_phone="9848011111")
        self.assertContains(r, "This number belongs to Bandi Ramulu")
        self.assertEqual(m.Farmer.objects.count(), 1)

    def test_two_stage_weighing(self):
        r = self.inward(farmer=self.farmer.pk, tare_kg="", awaiting_tare="on")
        p = m.PaddyPurchase.objects.get()
        self.assertEqual((p.status, p.final_weight_kg, p.net_payable), ("WAIT", D0, D0))
        self.assertEqual(s.farmer_dues(), [])
        self.assertTrue(any(x["group"] == "Empty weight pending" for x in s.reminders()))
        self.assertRedirects(self.client.get(reverse("purchase_slip", args=[p.pk])), reverse("purchases_edit", args=[p.pk]))
        self.assertRedirects(self.client.get(reverse("purchase_pay", args=[p.pk])), p.get_absolute_url())
        # after unloading
        self.client.post(reverse("purchases_edit", args=[p.pk]), {
            "date": p.date.isoformat(), "source": "PRIVATE", "farmer": self.farmer.pk, "variety": self.v.pk, "bags": 100,
            "gross_kg": "12000", "tare_kg": "7000", "awaiting_tare": "on", "moisture_pct": "17", "rate_per_qtl": "3000",
            "hamali_charged": "0", "other_charges": "0", "other_deduction_kg": "0", "buffer_days": "15"})
        p.refresh_from_db()
        self.assertEqual((p.status, p.awaiting_tare, p.final_weight_kg), ("DUE", False, D("4940.00")))

    def test_missing_empty_weight_is_explained(self):
        r = self.inward(farmer=self.farmer.pk, tare_kg="")
        self.assertContains(r, "Empty weight after unloading")
        self.assertFalse(m.PaddyPurchase.objects.exists())

    def test_one_payment_for_several_slips_oldest_first(self):
        old = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(10100), tare_kg=D(100),
                                             rate_per_qtl=D(1000), date=timezone.localdate() - timedelta(days=20))
        new = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(5100), tare_kg=D(100),
                                             rate_per_qtl=D(1000), date=timezone.localdate() - timedelta(days=16))
        self.client.force_login(self.clerk)
        url = reverse("farmer_pay", args=[self.farmer.pk])
        r = self.client.post(url, {"slip": [old.pk, new.pk], "date": timezone.localdate().isoformat(),
                                   "amount": "999999", "mode": "NEFT", "reference": "UTR9"})
        self.assertContains(r, "add up to")
        self.client.post(url, {"slip": [old.pk, new.pk], "date": timezone.localdate().isoformat(),
                               "amount": "120000", "mode": "NEFT", "reference": "UTR9"})
        old.refresh_from_db(); new.refresh_from_db()
        self.assertEqual((old.status, new.status), ("PAID", "PART"))
        self.assertEqual(new.balance, D("30000.00"))
        self.assertEqual(set(m.FarmerPayment.objects.values_list("reference", flat=True)), {"UTR9"})

    def test_new_buyer_from_invoice_screen(self):
        self.client.force_login(self.clerk)
        m.StockAdjustment.objects.create(product=self.husk, qty_qtl=D(50), reason="OPENING")
        data = {"date": timezone.localdate().isoformat(), "buyer_text": "Sri Venkateswara Boilers", "sale_type": "DOMESTIC",
                "new_buyer_city": "Kurnool", "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0",
                "items-0-product": self.husk.pk, "items-0-qty_qtl": "10", "items-0-rate_per_qtl": "500",
                "items-0-gst_rate": "0", "items-0-bags": "20", "add_hamali": "1", "currency": "INR", "fx_rate": "1"}
        self.client.post(reverse("sales_new"), data)
        sale = m.Sale.objects.get()
        self.assertEqual((sale.buyer.name, sale.buyer.city, sale.grand_total), ("Sri Venkateswara Boilers", "Kurnool", D("5000.00")))
        self.assertTrue(m.LabourWork.objects.filter(sale=sale, work="LOAD", bags=20).exists())

    def test_search_box(self):
        p = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(10100), tare_kg=D(100),
                                           rate_per_qtl=D(1000), vehicle_no="TS32T4321")
        self.client.force_login(self.clerk)
        self.assertRedirects(self.client.get(reverse("search"), {"q": "ts32t 4321"}), p.get_absolute_url())
        self.assertRedirects(self.client.get(reverse("search"), {"q": "9848011111"}), f"/farmers/{self.farmer.pk}/")
        self.assertContains(self.client.get(reverse("search"), {"q": "nobody"}), "Nothing found")


class SafetyTests(Base):
    def test_account_number_must_be_typed_twice(self):
        self.client.force_login(self.clerk)
        data = {"kind": "FARMER", "name": "Kurva Anjaiah", "phone": "9000022222", "account_no": "11112222333",
                "ifsc": "SBIN0001234", "active": "on"}
        r = self.client.post(reverse("farmers_new"), {**data, "account_no_again": "11112222334"})
        self.assertContains(r, "don&#x27;t match")
        self.client.post(reverse("farmers_new"), {**data, "account_no_again": "11112222333"})
        self.assertTrue(m.Farmer.objects.filter(name="Kurva Anjaiah", account_no="11112222333").exists())

    def test_same_utr_cannot_pay_two_farmers(self):
        other = m.Farmer.objects.create(name="Other Farmer", phone="9000033333")
        p1 = m.PaddyPurchase.objects.create(farmer=self.farmer, variety=self.v, gross_kg=D(10100), tare_kg=D(100), rate_per_qtl=D(1000))
        p2 = m.PaddyPurchase.objects.create(farmer=other, variety=self.v, gross_kg=D(10100), tare_kg=D(100), rate_per_qtl=D(1000))
        m.FarmerPayment.objects.create(purchase=p1, amount=D(1000), mode="NEFT", reference="UTR555")
        self.client.force_login(self.clerk)
        r = self.client.post(reverse("purchase_pay", args=[p2.pk]), {"date": timezone.localdate().isoformat(),
                             "amount": "1000", "mode": "NEFT", "reference": "utr555"})
        self.assertContains(r, "already used for Bandi Ramulu")


class DailyRateTests(Base):
    def post(self, **rates):
        return self.client.post(reverse("rates"), rates)

    def setUp(self):
        self.client.force_login(self.clerk)
        self.key = f"variety-{self.v.pk}"

    def test_light_is_on_only_when_set_today(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        m.DailyRate.objects.create(date=yesterday, variety=self.v, rate=D(3400))
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Not updated today")
        self.assertNotContains(page, 'class="rates on"')
        self.assertRedirects(self.post(**{self.key: "3,450"}), reverse("dashboard"))
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, 'class="rates on"')
        self.assertContains(page, "▲ ₹50 up")

    def test_change_clear_and_bad_values(self):
        self.post(**{self.key: "3450"})
        self.post(**{self.key: "3380.50"})
        self.assertEqual(m.DailyRate.objects.get(variety=self.v).rate, D("3380.50"))
        for bad in ("abc", "-5", "0", "NaN", "99999999999"):
            self.assertContains(self.post(**{self.key: bad}), "Enter a correct rate")
        self.assertEqual(m.DailyRate.objects.get(variety=self.v).rate, D("3380.50"))
        self.post(**{self.key: ""})
        self.assertFalse(m.DailyRate.objects.exists())

    def test_new_slip_and_invoice_suggest_todays_rate(self):
        self.post(**{self.key: "3456", f"product-{self.rice.pk}": "5678"})
        self.assertEqual(self.client.get(reverse("purchases_new")).context["rates"][self.v.pk], "3456.00")
        self.assertEqual(self.client.get(reverse("sales_new")).context["products"][self.rice.pk]["rate"], "5678.00")

    def test_owner_sees_rates_but_cannot_change_them(self):
        self.post(**{self.key: "3450"})
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("owner_home")), "నేటి ధర")
        self.assertContains(self.client.get(reverse("rates_board") + "?owner=1"), "₹3,450")
        self.assertRedirects(self.post(**{self.key: "1"}), reverse("owner_home"))
        self.assertEqual(m.DailyRate.objects.get().rate, D(3450))


class MarketTests(Base):
    """The government feed is replaced by a sample answer: tests never use the internet."""

    def setUp(self):
        self.today = timezone.localdate()
        m.CompanyProfile.get()
        m.CompanyProfile.objects.update(market_api_key="KEY")
        self.client.force_login(self.manager)

    def feed(self, *rows):
        recs = [{"state": "Telangana", "district": d, "market": mk, "commodity": "Paddy(Common)", "variety": v, "grade": "FAQ",
                 "arrival_date": day.strftime("%d/%m/%Y"), "min_price": lo, "max_price": hi, "modal_price": usual}
                for d, mk, v, day, lo, hi, usual in rows]
        return mock.patch("mill.market._download", return_value={"records": recs})

    def rnr(self, usual, day=None):
        return ("Wanaparthy", "Wanaparthy town", "Paddy RNR new", day or self.today, usual - 100, usual + 100, usual)

    def rate(self):
        return m.DailyRate.objects.filter(variety=self.v, date=self.today).first()

    def test_market_sets_rate_and_later_change_follows(self):
        for price in (2900, 2950):
            with self.feed(self.rnr(price)):
                self.assertEqual(market.refresh(), 1)
            self.assertEqual((self.rate().rate, self.rate().source), (D(price), "MARKET"))
        self.assertEqual(m.MarketPrice.objects.count(), 1)
        with mock.patch("mill.market.refresh_if_due"):
            page = self.client.get(reverse("dashboard"))
        self.assertContains(page, 'class="rates on"')
        self.assertContains(page, "₹2,950")

    def test_typed_rate_wins_and_emptying_it_returns_to_market(self):
        key = f"variety-{self.v.pk}"
        with self.feed(self.rnr(2900)):
            market.refresh()
            self.client.post(reverse("rates"), {key: "3000"})
            market.refresh()
        self.assertEqual((self.rate().rate, self.rate().source), (D(3000), "MANUAL"))
        self.client.post(reverse("rates"), {key: ""})
        self.assertEqual((self.rate().rate, self.rate().source), (D(2900), "MARKET"))

    def test_saving_other_rates_does_not_touch_automatic_ones(self):
        with self.feed(self.rnr(2900)):
            market.refresh()
        self.client.post(reverse("rates"), {f"variety-{self.v.pk}": "", f"product-{self.rice.pk}": "5000"})
        self.assertEqual(self.rate().source, "MARKET")

    def test_old_price_never_looks_live(self):
        with self.feed(self.rnr(2900, self.today - timedelta(days=1))):
            market.refresh()
        self.assertEqual(self.rate().rate, D(2900))
        self.assertFalse(s.rate_board()["set_today"])
        m.DailyRate.objects.all().delete()
        m.MarketPrice.objects.update(date=self.today - timedelta(days=10))
        market.apply_rates()
        self.assertIsNone(self.rate())

    def test_other_towns_are_shown_but_never_set_our_rate(self):
        with self.feed(("Mahbubnagar", "Mahbubnagar", "Paddy RNR new", self.today, 2800, 3000, 2900)):
            market.refresh()
        self.assertIsNone(self.rate())
        self.assertTrue(market.market_board()["near"])

    def test_big_jump_and_bad_lines_are_left_to_a_person(self):
        m.DailyRate.objects.create(variety=self.v, date=self.today - timedelta(days=1), rate=D(2900))
        with self.feed(self.rnr(5600), ("Wanaparthy", "X", "RNR", self.today, "NA", "NA", "NA")):
            self.assertEqual(market.refresh(), 1)
        self.assertIsNone(self.rate())

    def test_adjustment_and_switch_off(self):
        m.PaddyVariety.objects.filter(pk=self.v.pk).update(market_adjust=D(-50))
        with self.feed(self.rnr(2900)):
            market.refresh()
            self.assertEqual(self.rate().rate, D(2850))
            m.DailyRate.objects.all().delete()
            m.CompanyProfile.objects.update(auto_rates=False)
            market.refresh()
        self.assertIsNone(self.rate())

    def test_no_internet_is_reported_plainly_without_the_key(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("boom KEY")):
            r = self.client.post(reverse("rates_market"), follow=True)
        self.assertContains(r, "Check the internet connection")
        self.assertNotContains(r, "boom")


class HardeningTests(Base):
    def setUp(self):
        self.client.force_login(self.clerk)

    def slip(self, **extra):
        data = {"date": timezone.localdate().isoformat(), "source": "PRIVATE", "variety": self.v.pk, "bags": 10,
                "gross_kg": "12000", "tare_kg": "7000", "moisture_pct": "17", "rate_per_qtl": "3000", "hamali_charged": "0",
                "other_charges": "0", "other_deduction_kg": "0", "buffer_days": "15", **extra}
        return self.client.post(reverse("purchases_new"), data)

    def test_new_farmer_with_same_name_is_not_mixed_up(self):
        self.slip(farmer_text="Bandi Ramulu", farmer_new="1", new_farmer_phone="9848022222", new_farmer_village="Pebbair")
        self.assertEqual(m.Farmer.objects.filter(name="Bandi Ramulu").count(), 2)
        self.assertEqual(m.PaddyPurchase.objects.get().farmer.phone, "9848022222")

    def test_family_can_share_a_phone_after_confirming(self):
        new = {"farmer_text": "Bandi Lakshmi", "farmer_new": "1", "new_farmer_phone": "9848011111"}
        self.assertContains(self.slip(**new), "Different person, same family phone")
        self.assertEqual(m.PaddyPurchase.objects.count(), 0)
        self.slip(**new, new_farmer_shared="on")
        self.assertEqual(m.PaddyPurchase.objects.get().farmer.name, "Bandi Lakshmi")

    def test_bad_links_do_not_break_lists(self):
        for q in ("?from=bad", "?variety=abc", "?to=2026-99-99", "?page=zzz"):
            self.assertEqual(self.client.get(reverse("purchases_list") + q).status_code, 200, q)

    def test_never_redirects_to_another_site(self):
        r = self.client.post(reverse("farmers_new") + "?next=//evil.example", {
            "kind": "FARMER", "name": "Test Person", "phone": "9000011111", "active": "on", "land_acres": "0", "district": "Wanaparthy"})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("evil", r["Location"])

    def test_password_guessing_is_slowed(self):
        cache.clear()
        self.client.logout()
        for _ in range(8):
            self.client.post(reverse("login"), {"username": "clerk", "password": "wrong"})
        r = self.client.post(reverse("login"), {"username": "clerk", "password": "pass1234"})
        self.assertContains(r, "Too many wrong tries", status_code=429)
        cache.clear()

    def test_buyer_state_follows_gstin(self):
        form = {"name": "AP Traders", "kind": "TRADER", "gstin": "37ABCDE1234F1Z5", "state_name": "Telangana", "state_code": "36",
                "country": "India", "credit_days": "10", "opening_balance": "0", "active": "on"}
        self.client.post(reverse("buyers_new"), form)
        b = m.Buyer.objects.get(name="AP Traders")
        self.assertEqual((b.state_code, b.state_name), ("37", "Andhra Pradesh"))

    def test_friendly_missing_page(self):
        self.assertContains(self.client.get("/farmers/99999/"), "Page not found", status_code=404)
