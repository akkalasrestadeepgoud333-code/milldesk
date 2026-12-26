"""MillDesk data model.

Units: weights are stored in kilograms, quantities traded in quintals (1 qtl = 100 kg),
money in rupees. Stock is never stored as a number that can drift; it is always
computed from the movements below (see mill/services.py).
"""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Max, Sum
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

D0 = Decimal("0")
Q2 = Decimal("0.01")
Q3 = Decimal("0.001")
POS = [MinValueValidator(0)]


def r2(x):
    return Decimal(x or 0).quantize(Q2, rounding=ROUND_HALF_UP)


def r3(x):
    return Decimal(x or 0).quantize(Q3, rounding=ROUND_HALF_UP)


def financial_year(d=None):
    """Indian financial year label, e.g. 2026-27 for 13-Dec-2026."""
    d = d or timezone.localdate()
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


class Stamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False,
        on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        abstract = True


# ---------------------------------------------------------------------------
# Company profile & business rules (one row)
# ---------------------------------------------------------------------------
class CompanyProfile(models.Model):
    name = models.CharField(max_length=120, default="SINDHU AGRO INDUSTRIES")
    address = models.TextField(
        default="Sy No. 453/A,452/2/A,424/A/AA,422/AA1AA2,\n413/AA1AA2,413/A\nSolipur, Ghanpur, Wanaparthy"
    )
    pincode = models.CharField(max_length=10, default="509380", blank=True)
    gstin = models.CharField("GSTIN/UIN", max_length=20, blank=True)
    state_name = models.CharField(max_length=40, default="Telangana")
    state_code = models.CharField(max_length=4, default="36")
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    fssai_no = models.CharField("FSSAI licence no.", max_length=30, blank=True)
    bank_holder = models.CharField("A/c holder's name", max_length=120, default="SINDHU AGRO INDUSTRIES")
    bank_name = models.CharField(max_length=80, blank=True)
    bank_account = models.CharField("A/c no.", max_length=30, blank=True)
    bank_branch_ifsc = models.CharField("Branch & IFS code", max_length=80, blank=True)
    jurisdiction = models.CharField(max_length=60, default="WANAPARTHY")

    # Business rules (editable by the manager in Settings)
    buffer_days = models.PositiveIntegerField(
        "Farmer payment buffer (days)", default=15,
        help_text="Farmers are paid this many days after the paddy is weighed.",
    )
    moisture_standard = models.DecimalField(
        "Moisture standard %", max_digits=5, decimal_places=2, default=Decimal("17.00"),
        help_text="Moisture above this is deducted from the weight, 1 kg per quintal per extra 1%.",
    )
    bag_weight_kg = models.DecimalField(
        "Empty gunny bag weight (kg)", max_digits=5, decimal_places=3, default=Decimal("0.600"),
    )
    hamali_per_bag = models.DecimalField(
        "Hamali rate per bag (₹)", max_digits=8, decimal_places=2, default=Decimal("5.00"),
    )
    hamali_from_farmer = models.BooleanField(
        "Cut unloading hamali from farmer payment", default=False,
        help_text="Fills in hamali on every new slip: bags × the rate above. Staff can still change it.",
    )
    cash_cut_pct = models.DecimalField(
        "Usual cash cutting %", max_digits=5, decimal_places=2, default=D0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Filled in on every new slip. Keep 0 if it is decided each time.",
    )
    raw_outturn_pct = models.DecimalField("CMR outturn – raw rice %", max_digits=5, decimal_places=2, default=Decimal("67.00"))
    boiled_outturn_pct = models.DecimalField("CMR outturn – boiled rice %", max_digits=5, decimal_places=2, default=Decimal("68.00"))
    invoice_start = models.PositiveIntegerField(
        "Next invoice number (first time only)", default=319,
        help_text="Used once, so numbering continues from your old billing software.",
    )
    reminder_window_days = models.PositiveIntegerField("Remind this many days early", default=3)
    whatsapp_language = models.CharField(
        max_length=2, choices=[("te", "Telugu"), ("en", "English")], default="te",
    )

    report_phone = models.TextField(
        "WhatsApp numbers for the daily report", blank=True,
        help_text="One person per line, with a name if you like. Example: Owner 98480 12345",
    )

    # Market prices
    market_api_key = models.CharField(
        "Market price key (optional)", max_length=100, blank=True,
        help_text="Leave empty: a key is already built in. Only needed to use your own from data.gov.in.",
    )
    market_place = models.CharField("Market to follow", max_length=60, default="Wanaparthy")
    auto_rates = models.BooleanField(
        "Set paddy rates from the market automatically", default=True,
    )
    market_checked_at = models.DateTimeField(null=True, blank=True, editable=False)
    market_error = models.CharField(max_length=200, blank=True, editable=False)

    # Second copy of every backup
    backup_folder = models.CharField(
        "Folder for the second copy", max_length=300, blank=True,
        help_text=r"A Google Drive folder or a pen drive on the PC that runs MillDesk, e.g. G:\My Drive or E:\. Leave empty for none.",
    )
    backup_copied_at = models.DateTimeField(null=True, blank=True, editable=False)
    backup_error = models.CharField(max_length=200, blank=True, editable=False)

    class Meta:
        verbose_name = "Company settings"
        verbose_name_plural = "Company settings"

    def __str__(self):
        return self.name

    @property
    def report_people(self):
        """[(name, number)] from the lines saved in report_phone, e.g. "Owner 9848012345"."""
        out = []
        for line in self.report_phone.splitlines():
            name, _, number = line.strip().rpartition(" ")
            if number:
                out.append((name, number))
        return out

    @classmethod
    def get(cls):
        obj = cls.objects.first()
        return obj or cls.objects.create()


# ---------------------------------------------------------------------------
# Masters
# ---------------------------------------------------------------------------
class PaddyVariety(models.Model):
    GRADE = [("FINE", "Fine (sanna)"), ("GRADE_A", "Grade A"), ("COMMON", "Common (dodda)")]
    name = models.CharField(max_length=60, unique=True)
    grade = models.CharField(max_length=10, choices=GRADE, default="FINE")
    msp_rate = models.DecimalField("Govt MSP ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    bonus_rate = models.DecimalField("State bonus ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    usual_rate = models.DecimalField("Usual buying rate ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    market_names = models.CharField(
        "Name in the market list", max_length=120, blank=True,
        help_text="Part of the name used by the government market, e.g. RNR. Separate several with commas. Empty: no automatic rate.",
    )
    market_adjust = models.DecimalField(
        "Add to market price ₹/qtl", max_digits=8, decimal_places=2, default=D0,
        help_text="Use a minus to pay below the market, e.g. -50.",
    )
    active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Paddy varieties"

    def __str__(self):
        return self.name


class Product(models.Model):
    """What comes out of the mill and is sold or delivered."""
    KIND = [
        ("RICE", "Rice"), ("BROKEN", "Broken rice (nooka)"), ("BRAN", "Bran (tavudu)"),
        ("HUSK", "Husk (pottu)"), ("REJECT", "Rejection / kanki"), ("OTHER", "Other"),
    ]
    name = models.CharField(max_length=80, unique=True)
    kind = models.CharField(max_length=8, choices=KIND, default="RICE")
    variety = models.ForeignKey(PaddyVariety, null=True, blank=True, on_delete=models.SET_NULL)
    hsn = models.CharField("HSN code", max_length=12, default="10063010")
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=D0,
                                   help_text="0 for loose rice; 5 for pre-packaged & labelled (≤25 kg).")
    usual_rate = models.DecimalField("Usual selling rate ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    min_stock_qtl = models.DecimalField("Low-stock alert below (qtl)", max_digits=12, decimal_places=3, default=D0, validators=POS)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "name"]

    def __str__(self):
        return self.name


class DailyRate(Stamped):
    """The mill's own announced rate for one day: buying (a paddy variety) or selling (a product)."""
    SOURCE = [("MANUAL", "Typed by staff"), ("MARKET", "From the market")]
    date = models.DateField(default=timezone.localdate)
    variety = models.ForeignKey(PaddyVariety, null=True, blank=True, on_delete=models.CASCADE, related_name="daily_rates")
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.CASCADE, related_name="daily_rates")
    rate = models.DecimalField("Rate ₹/qtl", max_digits=10, decimal_places=2, validators=POS)
    source = models.CharField(max_length=6, choices=SOURCE, default="MANUAL")
    market_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["date", "variety"], name="one_rate_per_variety_per_day"),
            models.UniqueConstraint(fields=["date", "product"], name="one_rate_per_product_per_day"),
            models.CheckConstraint(name="rate_is_for_variety_or_product",
                                   condition=models.Q(variety__isnull=False, product__isnull=True)
                                   | models.Q(variety__isnull=True, product__isnull=False)),
        ]

    def __str__(self):
        return f"{self.variety or self.product} ₹{self.rate} ({self.date})"


class MarketPrice(models.Model):
    """One line of the government's daily market list (Agmarknet)."""
    date = models.DateField()
    market = models.CharField(max_length=80)
    district = models.CharField(max_length=60)
    variety = models.CharField(max_length=80)
    grade = models.CharField(max_length=40, blank=True)
    min_price = models.DecimalField("Lowest ₹/qtl", max_digits=10, decimal_places=2)
    max_price = models.DecimalField("Highest ₹/qtl", max_digits=10, decimal_places=2)
    modal_price = models.DecimalField("Most common ₹/qtl", max_digits=10, decimal_places=2)

    class Meta:
        ordering = ["-date", "market", "variety"]
        constraints = [models.UniqueConstraint(fields=["date", "market", "variety", "grade"], name="one_price_per_market_line")]

    def __str__(self):
        return f"{self.market} {self.variety} ₹{self.modal_price} ({self.date})"


class Farmer(Stamped):
    KIND = [("FARMER", "Farmer"), ("TRADER", "Trader / supplier")]
    code = models.CharField(max_length=12, unique=True, editable=False)
    kind = models.CharField(max_length=8, choices=KIND, default="FARMER")
    name = models.CharField(max_length=120)
    father_name = models.CharField("Father / husband name", max_length=120, blank=True)
    phone = models.CharField(max_length=15)
    alt_phone = models.CharField("Other phone", max_length=15, blank=True)
    village = models.CharField(max_length=80, blank=True)
    mandal = models.CharField(max_length=80, blank=True)
    district = models.CharField(max_length=80, default="Wanaparthy", blank=True)
    address = models.TextField(blank=True)
    aadhaar_last4 = models.CharField("Aadhaar (last 4 digits)", max_length=4, blank=True)
    account_holder = models.CharField("Bank a/c holder name", max_length=120, blank=True)
    bank_name = models.CharField(max_length=80, blank=True)
    account_no = models.CharField("Account number", max_length=30, blank=True)
    ifsc = models.CharField("IFSC", max_length=11, blank=True)
    branch = models.CharField(max_length=80, blank=True)
    upi_id = models.CharField("UPI ID", max_length=60, blank=True)
    land_acres = models.DecimalField("Land (acres)", max_digits=7, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.village})" if self.village else self.name

    def save(self, *args, **kwargs):
        if not self.code:
            last = Farmer.objects.aggregate(m=Max("id"))["m"] or 0
            self.code = f"F{last + 1:04d}"
        self.ifsc = (self.ifsc or "").upper().strip()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("farmer_detail", args=[self.pk])

    @property
    def bank_ready(self):
        return bool(self.account_no and self.ifsc)


class MillAccount(Stamped):
    """A bank account money is paid from or received into: the mill's own, or a partner's."""
    name = models.CharField("Short name", max_length=60, unique=True, help_text="e.g. ICICI current, or the partner's name")
    holder = models.CharField("Account holder", max_length=120, blank=True)
    bank_name = models.CharField("Bank", max_length=80, blank=True)
    account_no = models.CharField("Account number", max_length=30, blank=True)
    ifsc = models.CharField("IFSC", max_length=11, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Bank account"

    def __str__(self):
        return f"{self.name} ··{self.account_no[-4:]}" if self.account_no else self.name

    @property
    def paid_out(self):
        return r2((self.farmer_payments.aggregate(s=Sum("amount"))["s"] or 0)
                  + (self.farmer_advances.aggregate(s=Sum("amount"))["s"] or 0))

    @property
    def received(self):
        return r2((self.buyer_receipts.aggregate(s=Sum("amount"))["s"] or 0)
                  + (self.buyer_advances.aggregate(s=Sum("amount"))["s"] or 0))


class Broker(models.Model):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15, blank=True)
    commission_per_qtl = models.DecimalField("Commission ₹/qtl", max_digits=8, decimal_places=2, default=D0, validators=POS)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Broker / commission agent"

    def __str__(self):
        return self.name


class Buyer(Stamped):
    KIND = [
        ("TRADER", "Rice trader / wholesaler"), ("RETAIL", "Retailer"), ("EXPORT", "Exporter / overseas buyer"),
        ("HUSK", "Husk buyer (boiler, kiln)"), ("BRAN", "Bran buyer (oil mill, feed)"), ("OTHER", "Other"),
    ]
    name = models.CharField(max_length=150)
    kind = models.CharField(max_length=8, choices=KIND, default="TRADER")
    gstin = models.CharField("GSTIN/UIN", max_length=20, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    state_name = models.CharField(max_length=40, default="Telangana")
    state_code = models.CharField(max_length=4, default="36")
    pincode = models.CharField(max_length=10, blank=True)
    country = models.CharField(max_length=60, default="India")
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    credit_days = models.PositiveIntegerField("Credit period (days)", default=15)
    opening_balance = models.DecimalField("Opening balance due ₹", max_digits=14, decimal_places=2, default=D0)
    notes = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("buyer_detail", args=[self.pk])


# ---------------------------------------------------------------------------
# Govt custom milling (CMR)
# ---------------------------------------------------------------------------
class CMRAllotment(Stamped):
    RICE_TYPE = [("RAW", "Raw rice"), ("BOILED", "Boiled / parboiled rice")]
    STATUS = [("OPEN", "Open"), ("DONE", "Completed"), ("CLOSED", "Closed / cancelled")]
    season = models.CharField(max_length=30, help_text="e.g. Kharif 2026-27")
    agency = models.CharField(max_length=80, default="TGCSCL (Civil Supplies)")
    order_no = models.CharField("Allotment order / reference no.", max_length=60)
    order_date = models.DateField(default=timezone.localdate)
    variety = models.ForeignKey(PaddyVariety, null=True, blank=True, on_delete=models.SET_NULL)
    rice_type = models.CharField(max_length=6, choices=RICE_TYPE, default="RAW")
    paddy_allotted_qtl = models.DecimalField("Paddy allotted (qtl)", max_digits=12, decimal_places=3, validators=POS)
    outturn_pct = models.DecimalField("Outturn %", max_digits=5, decimal_places=2, blank=True, null=True,
                                      help_text="Leave blank to use 67% raw / 68% boiled from Settings.")
    delivery_due = models.DateField("Rice delivery deadline", null=True, blank=True)
    milling_charge_per_qtl = models.DecimalField("Milling charge ₹/qtl paddy", max_digits=8, decimal_places=2, default=D0, validators=POS)
    bank_guarantee_amount = models.DecimalField("Bank guarantee ₹", max_digits=14, decimal_places=2, default=D0, validators=POS)
    bank_guarantee_expiry = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=6, choices=STATUS, default="OPEN")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-order_date"]
        verbose_name = "CMR allotment"

    def __str__(self):
        return f"{self.order_no} · {self.season}"

    def get_absolute_url(self):
        return reverse("cmr_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if self.outturn_pct is None:
            c = CompanyProfile.get()
            self.outturn_pct = c.boiled_outturn_pct if self.rice_type == "BOILED" else c.raw_outturn_pct
        super().save(*args, **kwargs)

    @property
    def paddy_received_qtl(self):
        return r3((self.purchases.aggregate(s=Sum("final_weight_kg"))["s"] or 0) / Decimal(100))

    @property
    def rice_due_qtl(self):
        base = max(self.paddy_received_qtl, D0) or self.paddy_allotted_qtl
        return r3(base * self.outturn_pct / 100)

    @property
    def rice_accepted_qtl(self):
        return r3(self.deliveries.filter(status__in=["ACCEPTED", "CUT"]).aggregate(s=Sum("accepted_qtl"))["s"] or 0)

    @property
    def rice_in_inspection_qtl(self):
        return r3(self.deliveries.filter(status__in=["SENT", "INSPECT"]).aggregate(s=Sum("qty_qtl"))["s"] or 0)

    @property
    def rice_balance_qtl(self):
        return r3(self.rice_due_qtl - self.rice_accepted_qtl)

    @property
    def progress_pct(self):
        due = self.rice_due_qtl
        return int(min(100, (self.rice_accepted_qtl / due * 100))) if due else 0

    @property
    def milling_income(self):
        return r2(self.paddy_received_qtl * self.milling_charge_per_qtl * (self.progress_pct / Decimal(100)))


class CMRDelivery(Stamped):
    """One lot of rice sent to FCI / Civil Supplies and its quality-check result."""
    STATUS = [
        ("SENT", "Sent – awaiting inspection"), ("INSPECT", "Under inspection"),
        ("ACCEPTED", "Accepted"), ("CUT", "Accepted with value cut"), ("REJECTED", "Rejected – returned"),
    ]
    allotment = models.ForeignKey(CMRAllotment, on_delete=models.PROTECT, related_name="deliveries")
    lot_no = models.CharField("Lot / truck chit no.", max_length=40)
    sent_on = models.DateField(default=timezone.localdate)
    depot = models.CharField("FCI depot / CSC godown", max_length=120)
    vehicle_no = models.CharField(max_length=20, blank=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, limit_choices_to={"kind": "RICE"})
    bags = models.PositiveIntegerField(default=0)
    qty_qtl = models.DecimalField("Quantity sent (qtl)", max_digits=12, decimal_places=3, validators=POS)
    frk_blended = models.BooleanField("Fortified rice kernels blended", default=True)
    status = models.CharField(max_length=8, choices=STATUS, default="SENT")
    result_on = models.DateField("Result date", null=True, blank=True)
    ack_no = models.CharField("Acceptance note / ACK no.", max_length=60, blank=True)
    moisture_pct = models.DecimalField("Moisture % found", max_digits=5, decimal_places=2, null=True, blank=True)
    broken_pct = models.DecimalField("Broken % found", max_digits=5, decimal_places=2, null=True, blank=True)
    damaged_pct = models.DecimalField("Damaged/discoloured % found", max_digits=5, decimal_places=2, null=True, blank=True)
    accepted_qtl = models.DecimalField("Accepted quantity (qtl)", max_digits=12, decimal_places=3, default=D0, validators=POS)
    value_cut = models.DecimalField("Value cut / penalty ₹", max_digits=12, decimal_places=2, default=D0, validators=POS)
    rejection_reason = models.TextField(blank=True)
    redelivery_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="redeliveries", help_text="If this lot replaces a rejected one.")

    class Meta:
        ordering = ["-sent_on", "-id"]
        verbose_name = "CMR delivery & quality check"
        verbose_name_plural = "CMR deliveries & quality checks"

    def __str__(self):
        return f"Lot {self.lot_no} · {self.qty_qtl} qtl"

    def save(self, *args, **kwargs):
        if self.status == "ACCEPTED" and not self.accepted_qtl:
            self.accepted_qtl = self.qty_qtl
        if self.status in ("SENT", "INSPECT", "REJECTED"):
            self.accepted_qtl = D0
        if self.status in ("ACCEPTED", "CUT", "REJECTED") and not self.result_on:
            self.result_on = timezone.localdate()
        super().save(*args, **kwargs)

    @property
    def days_waiting(self):
        end = self.result_on or timezone.localdate()
        return (end - self.sent_on).days

    @property
    def out_of_mill_qtl(self):
        """Rice that has left the mill for good (rejected lots come back)."""
        return D0 if self.status == "REJECTED" else self.qty_qtl


# ---------------------------------------------------------------------------
# Paddy inward (weighbridge / kata slip)
# ---------------------------------------------------------------------------
class PaddyPurchase(Stamped):
    SOURCE = [("PRIVATE", "Bought from farmer"), ("TRADER", "Bought from trader"), ("CMR", "Govt CMR paddy (not bought)")]
    BOUGHT = ("PRIVATE", "TRADER")  # paddy the mill pays for
    STATUS = [("WAIT", "Waiting for empty weight"), ("DUE", "Payment pending"), ("PART", "Part paid"), ("PAID", "Paid"),
              ("NA", "No payment (CMR)")]

    number = models.CharField("Slip no.", max_length=20, unique=True, editable=False)
    date = models.DateField(default=timezone.localdate)
    source = models.CharField(max_length=8, choices=SOURCE, default="PRIVATE")
    farmer = models.ForeignKey(Farmer, null=True, blank=True, on_delete=models.PROTECT, related_name="purchases")
    cmr_allotment = models.ForeignKey(CMRAllotment, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="purchases", verbose_name="CMR allotment")
    broker = models.ForeignKey(Broker, null=True, blank=True, on_delete=models.SET_NULL)
    variety = models.ForeignKey(PaddyVariety, on_delete=models.PROTECT)
    vehicle_no = models.CharField(max_length=20, blank=True)
    weighbridge_slip = models.CharField("Weighbridge slip no.", max_length=30, blank=True)
    bags = models.PositiveIntegerField(default=0)

    gross_kg = models.DecimalField("Gross weight (kg)", max_digits=12, decimal_places=2, validators=POS)
    tare_kg = models.DecimalField("Tare / empty vehicle (kg)", max_digits=12, decimal_places=2, default=D0, validators=POS)
    awaiting_tare = models.BooleanField("Empty weight after unloading", default=False,
                                        help_text="Tick when the truck is weighed loaded now and empty after unloading.")
    moisture_pct = models.DecimalField("Moisture %", max_digits=5, decimal_places=2, default=D0, validators=POS)
    outturn_pct = models.DecimalField("Out-turn %", max_digits=5, decimal_places=2, null=True, blank=True,
                                      validators=[MinValueValidator(0), MaxValueValidator(100)],
                                      help_text="Rice expected from 100 kg of this paddy (sample test). Does not change the amount.")
    other_deduction_kg = models.DecimalField("Other deduction (kg)", max_digits=10, decimal_places=2, default=D0,
                                             validators=POS, help_text="Dust, chaff, immature grain, etc.")
    rate_per_qtl = models.DecimalField("Rate ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    hamali_charged = models.DecimalField("Hamali cut from farmer ₹", max_digits=10, decimal_places=2, default=D0, validators=POS)
    cash_cut_pct = models.DecimalField("Cash cutting %", max_digits=5, decimal_places=2, default=D0,
                                       validators=[MinValueValidator(0), MaxValueValidator(100)],
                                       help_text="1 means ₹1 is cut from every ₹100 of the paddy value.")
    lorry_rent = models.DecimalField("Lorry rent ₹", max_digits=10, decimal_places=2, default=D0, validators=POS,
                                     help_text="Only if the mill pays the lorry.")
    lorry_from_farmer = models.BooleanField("Cut lorry rent from farmer", default=True,
                                            help_text="Untick if the mill bears the rent.")
    other_charges = models.DecimalField("Other cuts ₹", max_digits=12, decimal_places=2, default=D0, validators=POS,
                                        help_text="Do not enter advances here. They are cut automatically.")
    advance_cut = models.DecimalField("Advance to cut ₹", max_digits=14, decimal_places=2, null=True, blank=True, validators=POS,
                                      help_text="Filled in by itself. Change it to cut less now, or type 0 to cut nothing.")
    buffer_days = models.PositiveIntegerField("Pay after (days)", null=True, blank=True)
    due_date = models.DateField("Payment due date", null=True, blank=True)
    quality_notes = models.CharField(max_length=200, blank=True)

    # Calculated on save
    net_weight_kg = models.DecimalField(max_digits=12, decimal_places=2, default=D0, editable=False)
    bag_deduction_kg = models.DecimalField(max_digits=10, decimal_places=2, default=D0, editable=False)
    moisture_deduction_kg = models.DecimalField(max_digits=10, decimal_places=2, default=D0, editable=False)
    final_weight_kg = models.DecimalField(max_digits=12, decimal_places=2, default=D0, editable=False)
    gross_amount = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)
    cash_cut_amount = models.DecimalField("Cash cutting ₹", max_digits=12, decimal_places=2, default=D0, editable=False)
    commission = models.DecimalField(max_digits=12, decimal_places=2, default=D0, editable=False)
    net_payable = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)
    status = models.CharField(max_length=4, choices=STATUS, default="DUE", editable=False)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Paddy purchase / inward"

    def __str__(self):
        who = self.farmer.name if self.farmer else (self.cmr_allotment or "")
        return f"{self.number} · {who}"

    def get_absolute_url(self):
        return reverse("purchase_detail", args=[self.pk])

    @property
    def final_qtl(self):
        return r3(self.final_weight_kg / 100)

    def calculate(self, company=None):
        c = company or CompanyProfile.get()
        if self.awaiting_tare:  # nothing is counted until the empty weight is entered
            self.net_weight_kg = self.bag_deduction_kg = self.moisture_deduction_kg = self.final_weight_kg = D0
            self.gross_amount = self.cash_cut_amount = self.commission = self.net_payable = D0
            self.due_date = None
            return
        self.net_weight_kg = r2(max(Decimal(self.gross_kg or 0) - Decimal(self.tare_kg or 0), D0))
        self.bag_deduction_kg = r2(Decimal(self.bags or 0) * c.bag_weight_kg)
        after_bags = max(self.net_weight_kg - self.bag_deduction_kg, D0)
        excess = max(Decimal(self.moisture_pct or 0) - c.moisture_standard, D0)
        self.moisture_deduction_kg = r2(after_bags * excess / 100)
        self.final_weight_kg = r2(max(after_bags - self.moisture_deduction_kg - Decimal(self.other_deduction_kg or 0), D0))
        if self.source == "CMR":
            self.rate_per_qtl = self.hamali_charged = self.other_charges = self.cash_cut_pct = self.lorry_rent = D0
            self.gross_amount = self.cash_cut_amount = self.commission = self.net_payable = D0
            self.due_date = None
            return
        self.gross_amount = r2(self.final_weight_kg / 100 * Decimal(self.rate_per_qtl or 0))
        self.commission = r2(self.final_weight_kg / 100 * self.broker.commission_per_qtl) if self.broker_id else D0
        self.cash_cut_amount = r2(self.gross_amount * Decimal(self.cash_cut_pct or 0) / 100)
        self.net_payable = r2(self.gross_amount - self.cash_cut_amount - Decimal(self.hamali_charged or 0)
                              - self.lorry_cut - Decimal(self.other_charges or 0))
        if self.buffer_days is None:
            self.buffer_days = c.buffer_days
        self.due_date = self.date + timedelta(days=int(self.buffer_days))

    @property
    def bought(self):
        return self.source in self.BOUGHT

    @property
    def party(self):
        """What to call the seller on screens and slips."""
        return "Trader" if self.source == "TRADER" else "Farmer"

    @property
    def lorry_cut(self):
        """The part of the lorry rent taken from the farmer."""
        return r2(self.lorry_rent) if self.lorry_from_farmer else D0

    @property
    def total_cuts(self):
        return r2(self.gross_amount - self.net_payable)

    @property
    def expected_rice_qtl(self):
        return r3(self.final_qtl * self.outturn_pct / 100) if self.outturn_pct else None

    @property
    def advance_used(self):
        return r2(self.payments.filter(mode=ADV).aggregate(s=Sum("amount"))["s"] or 0) if self.pk else D0

    @property
    def real_paid(self):
        """Paid on this slip itself, without the advance."""
        return r2(self.paid_amount - self.advance_used)

    @property
    def paid_amount(self):
        if not self.pk:
            return D0
        if hasattr(self, "_paid"):  # filled in by services.farmer_dues() in one query
            return r2(self._paid or 0)
        return r2(self.payments.aggregate(s=Sum("amount"))["s"] or 0)

    @property
    def balance(self):
        return r2(self.net_payable - self.paid_amount)

    def refresh_status(self, save=True):
        if self.awaiting_tare:
            new = "WAIT"
        elif self.source == "CMR":
            new = "NA"
        else:
            self.__dict__.pop("_paid", None)  # never trust a figure remembered from before this payment
            paid = self.paid_amount
            new = "PAID" if paid >= self.net_payable and self.net_payable > 0 else ("PART" if paid > 0 else "DUE")
        if new != self.status:
            self.status = new
            if save:
                PaddyPurchase.objects.filter(pk=self.pk).update(status=new)

    def save(self, *args, **kwargs):
        if not self.number:
            last = PaddyPurchase.objects.aggregate(m=Max("id"))["m"] or 0
            self.number = f"PI-{last + 1:05d}"
        self.calculate()
        with transaction.atomic():
            old = PaddyPurchase.objects.filter(pk=self.pk).values_list("farmer_id", "net_payable", "advance_cut").first() if self.pk else None
            if old and old != (self.farmer_id, self.net_payable, self.advance_cut):  # give the advance back, then adjust it again below
                self.payments.filter(mode=ADV).delete()
            self.refresh_status(save=False)
            super().save(*args, **kwargs)
            for farmer_id in {self.farmer_id, old[0] if old else None} - {None}:
                settle_farmer(farmer_id)
            self.refresh_from_db(fields=["status"])

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            self.payments.filter(mode=ADV).delete()  # the advance goes back to the farmer's account
            result = super().delete(*args, **kwargs)
            if self.farmer_id:
                settle_farmer(self.farmer_id)
        return result

    @property
    def is_overdue(self):
        return self.status in ("DUE", "PART") and self.due_date and self.due_date < timezone.localdate()


# ---------------------------------------------------------------------------
# Advances. The rule everywhere: an advance is adjusted against that person's pending slips (or invoices),
# oldest due first (or only as much as staff typed in "Advance to cut"), as a payment line of mode ADV. So every balance, reminder and report is right by itself.
# ADV lines are not new money: cash and bank totals count the advance itself, never its adjustments.
# ---------------------------------------------------------------------------
ADV = "ADV"
PAY_MODE = [("NEFT", "NEFT / RTGS / IMPS"), ("UPI", "UPI"), ("CHEQUE", "Cheque"), ("CASH", "Cash")]
LINE_MODE = PAY_MODE + [(ADV, "Advance adjusted")]


def _settle(advances, bills, line_model, bill_field):
    """Adjust what is left of each advance against bills that still have a balance."""
    bills = [b for b in bills if b.balance > 0]
    for a in advances:
        left = a.left
        for b in bills:
            if left <= 0:
                break
            part = min(left, b.balance)
            if b.advance_cut is not None:  # staff chose how much to cut here
                part = min(part, b.advance_cut - b.advance_used)
            if part > 0:
                line_model.objects.create(**{bill_field: b}, advance=a, mode=ADV, amount=part, date=max(a.date, b.date),
                                          created_by=a.created_by)
                left -= part


def settle_farmer(farmer_id):
    advances = [a for a in FarmerAdvance.objects.filter(farmer_id=farmer_id).order_by("date", "id") if a.left > 0]
    if advances:
        _settle(advances, PaddyPurchase.objects.filter(farmer_id=farmer_id, source__in=PaddyPurchase.BOUGHT, status__in=["DUE", "PART"])
                .order_by("due_date", "id"), FarmerPayment, "purchase")


def settle_buyer(buyer_id):
    advances = [a for a in BuyerAdvance.objects.filter(buyer_id=buyer_id).order_by("date", "id") if a.left > 0]
    if advances:
        _settle(advances, Sale.objects.filter(buyer_id=buyer_id).exclude(status="PAID").order_by("due_date", "id"),
                BuyerReceipt, "sale")


class Advance(Stamped):
    """Money given or taken before there is a slip or invoice for it."""
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    mode = models.CharField(max_length=6, choices=PAY_MODE, default="CASH")
    reference = models.CharField("UTR / cheque no.", max_length=60, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    PARTY = ""

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"₹{self.amount} advance · {getattr(self, self.PARTY)}"

    @property
    def used(self):
        return r2(self.adjustments.aggregate(s=Sum("amount"))["s"] or 0) if self.pk else D0

    @property
    def left(self):
        return r2(self.amount - self.used)

    def _settle(self, party_id):
        (settle_farmer if self.PARTY == "farmer" else settle_buyer)(party_id)

    def save(self, *args, **kwargs):
        key = f"{self.PARTY}_id"
        with transaction.atomic():
            old = type(self).objects.filter(pk=self.pk).values_list(key, "amount").first() if self.pk else None
            if old and old != (getattr(self, key), self.amount):
                self.adjustments.all().delete()
            super().save(*args, **kwargs)
            for party in {getattr(self, key), old[0] if old else None} - {None}:
                self._settle(party)

    def delete(self, *args, **kwargs):
        party = getattr(self, f"{self.PARTY}_id")
        with transaction.atomic():
            result = super().delete(*args, **kwargs)  # its adjustments go too, and those slips become pending again
            self._settle(party)
        return result


class FarmerAdvance(Advance):
    PARTY = "farmer"
    farmer = models.ForeignKey(Farmer, on_delete=models.PROTECT, related_name="advances")
    from_account = models.ForeignKey(MillAccount, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="farmer_advances", verbose_name="Paid from account")
    paid_to = models.CharField("Paid to account", max_length=160, blank=True)

    class Meta(Advance.Meta):
        verbose_name = "Advance to farmer"
        verbose_name_plural = "Advances to farmers"


class BuyerAdvance(Advance):
    PARTY = "buyer"
    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="advances")
    to_account = models.ForeignKey(MillAccount, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="buyer_advances", verbose_name="Received in account")

    class Meta(Advance.Meta):
        verbose_name = "Advance from buyer"
        verbose_name_plural = "Advances from buyers"


def _clean_line(line):
    if (line.mode == ADV) != bool(line.advance_id):
        raise ValidationError("Advances are adjusted automatically. Add the advance under Advances instead.")


class FarmerPayment(Stamped):
    MODE = PAY_MODE
    purchase = models.ForeignKey(PaddyPurchase, on_delete=models.PROTECT, related_name="payments",
                                 limit_choices_to={"source__in": PaddyPurchase.BOUGHT})
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    mode = models.CharField(max_length=6, choices=LINE_MODE, default="NEFT")
    reference = models.CharField("UTR / cheque no.", max_length=60, blank=True)
    from_account = models.ForeignKey(MillAccount, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="farmer_payments", verbose_name="Paid from account")
    paid_from = models.CharField("Paid from (old note)", max_length=60, blank=True, editable=False)
    # Written down at the time of payment, so changing the farmer's bank details later never rewrites history.
    paid_to = models.CharField("Paid to account", max_length=160, blank=True)
    advance = models.ForeignKey(FarmerAdvance, null=True, blank=True, editable=False, on_delete=models.CASCADE,
                                related_name="adjustments")
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"₹{self.amount} to {self.purchase.farmer} on {self.date:%d-%m-%Y}"

    def clean(self):
        _clean_line(self)

    @property
    def paid_from_text(self):
        return str(self.from_account) if self.from_account_id else self.paid_from

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            self.purchase.refresh_status()
            if self.mode != ADV and self.purchase.farmer_id:
                settle_farmer(self.purchase.farmer_id)


@receiver(post_delete, sender=FarmerPayment)
def _farmer_payment_deleted(instance, **kwargs):
    """Runs for every kind of delete, including from the Database screen."""
    p = PaddyPurchase.objects.filter(pk=instance.purchase_id).first()
    if p:
        p.refresh_status()
        if instance.mode != ADV and p.farmer_id:
            settle_farmer(p.farmer_id)


# ---------------------------------------------------------------------------
# Milling
# ---------------------------------------------------------------------------
class MillingBatch(Stamped):
    RICE_TYPE = CMRAllotment.RICE_TYPE
    number = models.CharField(max_length=20, unique=True, editable=False)
    date = models.DateField(default=timezone.localdate)
    variety = models.ForeignKey(PaddyVariety, on_delete=models.PROTECT)
    rice_type = models.CharField(max_length=6, choices=RICE_TYPE, default="RAW")
    paddy_qtl = models.DecimalField("Paddy milled (qtl)", max_digits=12, decimal_places=3, validators=POS)
    cmr_allotment = models.ForeignKey(CMRAllotment, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="batches", verbose_name="For CMR allotment",
                                      help_text="Leave blank if this is the mill's own paddy.")
    machine_hours = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    power_units = models.DecimalField("Electricity units used", max_digits=10, decimal_places=2, null=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Milling batch"
        verbose_name_plural = "Milling batches"

    def __str__(self):
        return f"{self.number} · {self.variety} · {self.paddy_qtl} qtl"

    def get_absolute_url(self):
        return reverse("batch_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            last = MillingBatch.objects.aggregate(m=Max("id"))["m"] or 0
            self.number = f"MB-{last + 1:05d}"
        super().save(*args, **kwargs)

    def _kind_totals(self):
        """Output quantity per product kind, read once per batch (uses prefetch when present)."""
        if not hasattr(self, "_kt"):
            pre = getattr(self, "_prefetched_objects_cache", {}).get("outputs")
            rows = ([(o.product.kind, o.qty_qtl) for o in pre] if pre is not None
                    else list(self.outputs.values_list("product__kind", "qty_qtl")) if self.pk else [])
            self._kt = {}
            for kind, q in rows:
                self._kt[kind] = self._kt.get(kind, D0) + q
        return self._kt

    def kind_qtl(self, kind):
        return r3(self._kind_totals().get(kind, D0))

    def kind_pct(self, kind):
        return r2(self.kind_qtl(kind) / self.paddy_qtl * 100) if self.paddy_qtl else D0

    @property
    def total_output_qtl(self):
        return r3(sum(self._kind_totals().values(), D0))

    @property
    def outturn_pct(self):
        return self.kind_pct("RICE")

    @property
    def loss_pct(self):
        return r2((self.paddy_qtl - self.total_output_qtl) / self.paddy_qtl * 100) if self.paddy_qtl else D0

    @property
    def standard_pct(self):
        c = CompanyProfile.get()
        return c.boiled_outturn_pct if self.rice_type == "BOILED" else c.raw_outturn_pct

    @property
    def below_standard(self):
        return bool(self._kind_totals()) and self.outturn_pct < self.standard_pct


class MillingOutput(models.Model):
    batch = models.ForeignKey(MillingBatch, on_delete=models.CASCADE, related_name="outputs")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    qty_qtl = models.DecimalField("Quantity (qtl)", max_digits=12, decimal_places=3, validators=POS)
    bags = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["product__kind"]

    def __str__(self):
        return f"{self.product} {self.qty_qtl} qtl"

    @property
    def pct(self):
        return r2(self.qty_qtl / self.batch.paddy_qtl * 100) if self.batch.paddy_qtl else D0


# ---------------------------------------------------------------------------
# Sales & receipts
# ---------------------------------------------------------------------------
class Sale(Stamped):
    TYPE = [("DOMESTIC", "Domestic"), ("EXPORT", "Export")]
    STATUS = [("DUE", "Unpaid"), ("PART", "Part received"), ("PAID", "Fully received")]
    fy = models.CharField("Financial year", max_length=7, editable=False)
    number = models.PositiveIntegerField("Invoice no.", editable=False)
    date = models.DateField(default=timezone.localdate)
    buyer = models.ForeignKey(Buyer, on_delete=models.PROTECT, related_name="sales")
    sale_type = models.CharField(max_length=8, choices=TYPE, default="DOMESTIC")
    vehicle_no = models.CharField("Motor vehicle no.", max_length=20, blank=True)
    eway_bill_no = models.CharField("e-Way Bill no.", max_length=20, blank=True)
    eway_distance_km = models.PositiveIntegerField("Approx. distance (km)", null=True, blank=True)
    transporter = models.CharField(max_length=100, blank=True)
    lr_no = models.CharField("Bill of lading / LR-RR no.", max_length=40, blank=True)
    buyer_order_no = models.CharField("Buyer's order no.", max_length=40, blank=True)
    destination = models.CharField(max_length=80, blank=True)
    payment_terms = models.CharField("Mode / terms of payment", max_length=80, blank=True)
    # Export details
    port = models.CharField("Port of loading", max_length=80, blank=True)
    country = models.CharField("Destination country", max_length=60, blank=True)
    shipping_bill_no = models.CharField(max_length=40, blank=True)
    container_no = models.CharField(max_length=40, blank=True)
    currency = models.CharField(max_length=3, default="INR")
    fx_rate = models.DecimalField("Exchange rate (₹ per unit)", max_digits=10, decimal_places=4, default=Decimal("1"))

    advance_cut = models.DecimalField("Advance to cut ₹", max_digits=14, decimal_places=2, null=True, blank=True, validators=POS,
                                      help_text="Filled in by itself. Change it to cut less now, or type 0 to cut nothing.")
    due_date = models.DateField(null=True, blank=True, editable=False)
    taxable_total = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)
    tax_total = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)
    grand_total = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)
    status = models.CharField(max_length=4, choices=STATUS, default="DUE", editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-date", "-number"]
        unique_together = [("fy", "number")]

    def __str__(self):
        return f"Invoice {self.number} · {self.buyer}"

    def get_absolute_url(self):
        return reverse("sale_detail", args=[self.pk])

    @property
    def doc_title(self):
        return "Tax Invoice" if self.tax_total > 0 else "Bill of Supply"

    @property
    def total_qtl(self):
        return r3(self.items.aggregate(s=Sum("qty_qtl"))["s"] or 0)

    def save(self, *args, **kwargs):
        self.fy = financial_year(self.date)
        if not self.number:
            last = Sale.objects.filter(fy=self.fy).aggregate(m=Max("number"))["m"]
            if last is None:
                first_ever = not Sale.objects.exists()
                last = (CompanyProfile.get().invoice_start - 1) if first_ever else 0
            self.number = last + 1
        self.due_date = self.date + timedelta(days=self.buyer.credit_days)
        super().save(*args, **kwargs)

    def recalc(self):
        agg = self.items.aggregate(t=Sum("amount"), x=Sum("tax_amount"))
        with transaction.atomic():
            old_total = Sale.objects.values_list("grand_total", flat=True).get(pk=self.pk)
            self.taxable_total = r2(agg["t"])
            self.tax_total = r2(agg["x"])
            self.grand_total = r2(self.taxable_total + self.tax_total)
            lines = self.receipts.filter(mode=ADV)
            buyers = set(lines.values_list("advance__buyer_id", flat=True))
            over = self.advance_cut is not None and self.advance_used > self.advance_cut
            if old_total != self.grand_total or buyers - {self.buyer_id} or over:  # give the advance back, then adjust again
                lines.delete()
            Sale.objects.filter(pk=self.pk).update(
                taxable_total=self.taxable_total, tax_total=self.tax_total, grand_total=self.grand_total)
            self.refresh_status()
            for buyer_id in buyers | {self.buyer_id}:
                settle_buyer(buyer_id)
            self.refresh_from_db(fields=["status"])

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            self.receipts.filter(mode=ADV).delete()
            result = super().delete(*args, **kwargs)
            settle_buyer(self.buyer_id)
        return result

    @property
    def advance_used(self):
        return r2(self.receipts.filter(mode=ADV).aggregate(s=Sum("amount"))["s"] or 0) if self.pk else D0

    @property
    def real_received(self):
        return r2(self.received - self.advance_used)

    @property
    def received(self):
        if hasattr(self, "_received"):  # filled in by services.buyer_dues() in one query
            return r2(self._received or 0)
        return r2(self.receipts.aggregate(s=Sum("amount"))["s"] or 0) if self.pk else D0

    @property
    def balance(self):
        return r2(self.grand_total - self.received)

    def refresh_status(self):
        self.__dict__.pop("_received", None)  # never trust a figure remembered from before this receipt
        rec = self.received
        new = "PAID" if rec >= self.grand_total and self.grand_total > 0 else ("PART" if rec > 0 else "DUE")
        if new != self.status:
            self.status = new
            Sale.objects.filter(pk=self.pk).update(status=new)

    @property
    def is_overdue(self):
        return self.status != "PAID" and self.due_date and self.due_date < timezone.localdate()

    @property
    def needs_eway(self):
        return self.grand_total > 50000 and not self.eway_bill_no


class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    description = models.TextField("Details printed under item", blank=True,
                                   help_text="e.g. 200 BAGS RED MEZBAAN")
    hsn = models.CharField("HSN", max_length=12, blank=True)
    bags = models.PositiveIntegerField(default=0)
    qty_qtl = models.DecimalField("Quantity (qtl)", max_digits=12, decimal_places=3, validators=POS)
    rate_per_qtl = models.DecimalField("Rate ₹/qtl", max_digits=10, decimal_places=2, validators=POS)
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=D0, validators=POS)
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=D0, editable=False)

    def save(self, *args, **kwargs):
        if not self.hsn:
            self.hsn = self.product.hsn
        self.amount = r2(self.qty_qtl * self.rate_per_qtl)
        self.tax_amount = r2(self.amount * self.gst_rate / 100)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product} {self.qty_qtl} qtl"


class BuyerReceipt(Stamped):
    MODE = FarmerPayment.MODE
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="receipts")
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    mode = models.CharField(max_length=6, choices=LINE_MODE, default="NEFT")
    reference = models.CharField("UTR / cheque no.", max_length=60, blank=True)
    to_account = models.ForeignKey(MillAccount, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="buyer_receipts", verbose_name="Received in account")
    advance = models.ForeignKey(BuyerAdvance, null=True, blank=True, editable=False, on_delete=models.CASCADE,
                                related_name="adjustments")
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Payment received"

    def clean(self):
        _clean_line(self)

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            self.sale.refresh_status()
            if self.mode != ADV:
                settle_buyer(self.sale.buyer_id)

    def __str__(self):
        return f"₹{self.amount} from {self.sale.buyer}"


@receiver(post_delete, sender=BuyerReceipt)
def _buyer_receipt_deleted(instance, **kwargs):
    sale = Sale.objects.filter(pk=instance.sale_id).first()
    if sale:
        sale.refresh_status()
        if instance.mode != ADV:
            settle_buyer(sale.buyer_id)


# ---------------------------------------------------------------------------
# Stock: holds & adjustments
# ---------------------------------------------------------------------------
class StockHold(Stamped):
    """Stock deliberately kept back because prices are expected to rise."""
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    qty_qtl = models.DecimalField("Quantity held (qtl)", max_digits=12, decimal_places=3, validators=POS)
    held_on = models.DateField(default=timezone.localdate)
    rate_today = models.DecimalField("Market rate today ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    target_rate = models.DecimalField("Sell when rate reaches ₹/qtl", max_digits=10, decimal_places=2, default=D0, validators=POS)
    review_on = models.DateField("Review on", null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True)
    released_on = models.DateField(null=True, blank=True)
    release_note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["released_on", "-held_on"]
        verbose_name = "Stock hold"

    def __str__(self):
        return f"Hold {self.qty_qtl} qtl {self.product}"

    @property
    def active(self):
        return self.released_on is None

    @property
    def expected_gain(self):
        return r2((self.target_rate - self.rate_today) * self.qty_qtl) if self.target_rate else D0


class StockAdjustment(Stamped):
    """Opening stock, shortages, damage, physical count corrections."""
    REASON = [("OPENING", "Opening stock"), ("COUNT", "Physical count correction"),
              ("DAMAGE", "Damage / spoilage"), ("SHORTAGE", "Shortage / driage"), ("OTHER", "Other")]
    date = models.DateField(default=timezone.localdate)
    variety = models.ForeignKey(PaddyVariety, null=True, blank=True, on_delete=models.PROTECT,
                                help_text="Choose a paddy variety OR a product, not both.")
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.PROTECT)
    qty_qtl = models.DecimalField("Quantity (qtl, minus to reduce)", max_digits=12, decimal_places=3)
    reason = models.CharField(max_length=8, choices=REASON, default="OPENING")
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.get_reason_display()} {self.qty_qtl} qtl {self.variety or self.product}"


# ---------------------------------------------------------------------------
# Labour (hamali)
# ---------------------------------------------------------------------------
class Labourer(models.Model):
    TYPE = [("HAMALI", "Hamali (per bag)"), ("DAILY", "Daily wage"), ("MONTHLY", "Monthly staff")]
    name = models.CharField(max_length=120)
    gang = models.CharField("Gang / team", max_length=60, blank=True)
    phone = models.CharField(max_length=15, blank=True)
    pay_type = models.CharField(max_length=8, choices=TYPE, default="HAMALI")
    rate = models.DecimalField("Rate ₹ (per bag / day / month)", max_digits=10, decimal_places=2, default=D0, validators=POS)
    account_no = models.CharField("Bank account", max_length=30, blank=True)
    ifsc = models.CharField("IFSC", max_length=11, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["gang", "name"]

    def __str__(self):
        return f"{self.name} ({self.gang})" if self.gang else self.name

    def get_absolute_url(self):
        return reverse("labourer_detail", args=[self.pk])

    @property
    def earned(self):
        return r2(self.works.aggregate(s=Sum("amount"))["s"] or 0)

    @property
    def paid(self):
        return r2(self.payments.aggregate(s=Sum("amount"))["s"] or 0)

    @property
    def balance(self):
        return r2(self.earned - self.paid)


class LabourWork(Stamped):
    WORK = [("UNLOAD", "Unloading paddy"), ("LOAD", "Loading rice / dispatch"), ("STACK", "Stacking / shifting"),
            ("MILL", "Mill shift"), ("DRY", "Drying"), ("OTHER", "Other")]
    date = models.DateField(default=timezone.localdate)
    labourer = models.ForeignKey(Labourer, on_delete=models.PROTECT, related_name="works")
    work = models.CharField(max_length=6, choices=WORK, default="UNLOAD")
    bags = models.PositiveIntegerField(default=0)
    days = models.DecimalField(max_digits=5, decimal_places=1, default=D0, validators=POS)
    rate = models.DecimalField("Rate ₹", max_digits=10, decimal_places=2, null=True, blank=True,
                               help_text="Leave blank to use the labourer's usual rate.")
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=D0, editable=False)
    purchase = models.ForeignKey(PaddyPurchase, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="For inward slip")
    sale = models.ForeignKey(Sale, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="For invoice")
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Labour work entry"

    def save(self, *args, **kwargs):
        rate = self.rate if self.rate is not None else self.labourer.rate
        self.rate = rate
        units = Decimal(self.bags) if self.labourer.pay_type == "HAMALI" else self.days
        self.amount = r2(units * rate)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.labourer} · {self.get_work_display()} · ₹{self.amount}"


class LabourPayment(Stamped):
    labourer = models.ForeignKey(Labourer, on_delete=models.PROTECT, related_name="payments")
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    mode = models.CharField(max_length=6, choices=FarmerPayment.MODE, default="CASH")
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"₹{self.amount} to {self.labourer}"


# ---------------------------------------------------------------------------
# Expenses, machines, maintenance
# ---------------------------------------------------------------------------
class Expense(Stamped):
    CATEGORY = [
        ("POWER", "Electricity"), ("FUEL", "Diesel / fuel / boiler"), ("GUNNY", "Gunny bags & packing"),
        ("SALARY", "Salaries"), ("TRANSPORT", "Transport / freight"), ("REPAIR", "Repairs (non-machine)"),
        ("RENT", "Rent / lease"), ("BANK", "Bank charges & interest"), ("TAX", "Taxes, fees & licences"),
        ("OFFICE", "Office & phone"), ("COMMISSION", "Broker commission"), ("OTHER", "Other"),
    ]
    MODE = FarmerPayment.MODE
    date = models.DateField(default=timezone.localdate)
    category = models.CharField(max_length=10, choices=CATEGORY)
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    paid_to = models.CharField(max_length=120, blank=True)
    mode = models.CharField(max_length=6, choices=MODE, default="CASH")
    reference = models.CharField("Bill / UTR no.", max_length=60, blank=True)
    bill = models.FileField("Bill photo / PDF", upload_to="bills/%Y/%m", blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.get_category_display()} ₹{self.amount}"


class Machine(models.Model):
    name = models.CharField(max_length=100)
    section = models.CharField(max_length=60, blank=True, help_text="e.g. Pre-cleaner, Huller, Polisher, Sortex, Boiler")
    make_model = models.CharField("Make / model", max_length=100, blank=True)
    installed_on = models.DateField(null=True, blank=True)
    service_every_days = models.PositiveIntegerField("Service every (days)", default=90)
    service_every_hours = models.PositiveIntegerField("…or every (running hours)", null=True, blank=True)
    vendor_phone = models.CharField("Service vendor phone", max_length=15, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["section", "name"]

    def __str__(self):
        return self.name

    @property
    def last_service(self):
        if "logs" in getattr(self, "_prefetched_objects_cache", {}):
            logs = list(self.logs.all())
            return max(logs, key=lambda x: (x.date, x.id)) if logs else None
        return self.logs.order_by("-date", "-id").first()

    @property
    def next_due(self):
        last = self.last_service
        base = last.date if last else (self.installed_on or timezone.localdate())
        return base + timedelta(days=self.service_every_days)


class MaintenanceLog(Stamped):
    TYPE = [("SERVICE", "Routine service"), ("REPAIR", "Breakdown repair"), ("PART", "Part replacement")]
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name="logs")
    date = models.DateField(default=timezone.localdate)
    kind = models.CharField("Type", max_length=8, choices=TYPE, default="SERVICE")
    work_done = models.CharField(max_length=250)
    cost = models.DecimalField("Cost ₹", max_digits=12, decimal_places=2, default=D0, validators=POS)
    done_by = models.CharField(max_length=100, blank=True)
    downtime_hours = models.DecimalField(max_digits=6, decimal_places=1, default=D0, validators=POS)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Maintenance record"

    def __str__(self):
        return f"{self.machine} · {self.date:%d-%m-%Y}"


# ---------------------------------------------------------------------------
# Documents & manual reminders
# ---------------------------------------------------------------------------
class Document(Stamped):
    CATEGORY = [
        ("GST", "GST registration"), ("FSSAI", "FSSAI licence"), ("FACTORY", "Factory licence"),
        ("PCB", "Pollution board consent"), ("TRADE", "Trade licence"), ("CMR", "CMR agreement"),
        ("BG", "Bank guarantee"), ("INSURANCE", "Insurance"), ("WEIGH", "Weighbridge stamping"),
        ("ELECTRIC", "Electricity / power"), ("LAND", "Land & building"), ("FCI", "FCI / CSC acceptance notes"),
        ("BILL", "Bills & invoices"), ("OTHER", "Other"),
    ]
    title = models.CharField(max_length=150)
    category = models.CharField(max_length=10, choices=CATEGORY, default="OTHER")
    file = models.FileField(upload_to="documents/%Y")
    number = models.CharField("Document no.", max_length=60, blank=True)
    issued_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    farmer = models.ForeignKey(Farmer, null=True, blank=True, on_delete=models.SET_NULL)
    buyer = models.ForeignKey(Buyer, null=True, blank=True, on_delete=models.SET_NULL)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["expires_on", "title"]

    def __str__(self):
        return self.title


class Reminder(Stamped):
    title = models.CharField(max_length=200)
    due_on = models.DateField()
    notes = models.CharField(max_length=250, blank=True)
    done = models.BooleanField(default=False)

    class Meta:
        ordering = ["done", "due_on"]

    def __str__(self):
        return self.title
