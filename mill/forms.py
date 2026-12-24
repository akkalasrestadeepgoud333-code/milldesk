import re
from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.db.models import Q
from django.forms import inlineformset_factory
from django.utils.html import format_html

from .utils import inr
from . import models as m
from .services import product_balance, variety_balance


class LookupWidget(forms.Widget):
    """A text box that searches as you type (see static/js/lookup.js) and keeps the chosen record's id hidden."""

    def __init__(self, kind, placeholder="", new_label="", attrs=None):
        super().__init__(attrs)
        self.kind, self.placeholder, self.new_label, self.typed = kind, placeholder, new_label, ""
        self.is_new = False  # the person pressed "Add as new", even if someone has the same name

    def value_from_datadict(self, data, files, name):
        self.typed = (data.get(name + "_text") or "").strip()
        self.is_new = bool(self.new_label) and data.get(name + "_new") == "1"
        return None if self.is_new else data.get(name) or None

    def render(self, name, value, attrs=None, renderer=None):
        from .lookup import KINDS
        model, _, item = KINDS[self.kind]
        obj = model.objects.filter(pk=value).first() if value not in (None, "") else None
        info = item(obj) if obj else None
        text = info["label"] if info else self.typed
        id_ = (attrs or {}).get("id") or f"id_{name}"
        sub = format_html('<span class="lookup-sub">{}</span>', info["sub"]) if info else ""
        warn = format_html('<span class="lookup-warn">{}</span>', info["warn"]) if info and info["warn"] else ""
        return format_html(
            '<div class="lookup" data-kind="{}" data-new="{}">'
            '<input type="text" id="{}" name="{}_text" value="{}" placeholder="{}" autocomplete="off" spellcheck="false" '
            'role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="{}_list">'
            '<input type="hidden" name="{}" value="{}" data-id>'
            '<input type="hidden" name="{}_new" value="{}" data-flag>'
            '<button type="button" class="lookup-add">+ {}</button>'
            '<ul class="lookup-list" id="{}_list" role="listbox" hidden></ul>'
            '<div class="lookup-info" aria-live="polite">{}{}</div></div>',
            self.kind, self.new_label, id_, name, text, self.placeholder, id_, name, obj.pk if obj else "",
            name, "1" if self.is_new else "", self.new_label, id_, sub, warn)


EMPTY_LABELS = {"broker": "No broker (direct)", "cmr_allotment": "Choose allotment", "redelivery_of": "Not a re-delivery",
                "purchase": "Not linked to a slip", "sale": "Not linked to an invoice", "farmer": "Not for a farmer",
                "machine": "Choose machine"}


class StyledForm(forms.ModelForm):
    """Every form in the app: native date pickers, numeric keypads on phones, limit dropdowns to active items."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        for name, f in self.fields.items():
            if isinstance(f, forms.DateField):
                f.widget = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
            elif isinstance(f, forms.DecimalField):
                f.widget.attrs.update({"inputmode": "decimal", "step": "any"})
            elif isinstance(f.widget, forms.Textarea):
                f.widget.attrs.setdefault("rows", 3)
            if name in ("phone", "alt_phone", "vendor_phone"):
                f.widget.attrs.update({"inputmode": "tel", "autocomplete": "tel"})
            qs = getattr(f, "queryset", None)
            if qs is not None and hasattr(qs.model, "active") and not self.instance.pk:
                f.queryset = qs.filter(active=True)
            if isinstance(f, forms.ModelChoiceField):
                f.empty_label = EMPTY_LABELS.get(name, f"Choose {f.label.lower()}")


class FarmerForm(StyledForm):
    account_no_again = forms.CharField(label="Account number again", required=False,
                                       help_text="Type it once more. One wrong digit sends money to someone else.",
                                       widget=forms.TextInput(attrs={"autocomplete": "off", "inputmode": "numeric"}))
    field_order = ["kind", "name", "father_name", "phone", "alt_phone", "village", "mandal", "district", "address",
                   "aadhaar_last4", "account_holder", "bank_name", "account_no", "account_no_again", "ifsc", "branch",
                   "upi_id", "land_acres", "notes", "active"]

    class Meta:
        model = m.Farmer
        fields = ["kind", "name", "father_name", "phone", "alt_phone", "village", "mandal", "district", "address",
                  "aadhaar_last4", "account_holder", "bank_name", "account_no", "ifsc", "branch", "upi_id",
                  "land_acres", "notes", "active"]

    def clean_phone(self):
        return clean_mobile(self.cleaned_data["phone"])

    def clean_ifsc(self):
        v = (self.cleaned_data.get("ifsc") or "").upper().strip()
        if v and (len(v) != 11 or v[4] != "0"):
            raise forms.ValidationError("IFSC has 11 characters and the 5th is zero, e.g. SBIN0001234.")
        return v

    def clean_aadhaar_last4(self):
        v = self.cleaned_data.get("aadhaar_last4") or ""
        if v and (len(v) != 4 or not v.isdigit()):
            raise forms.ValidationError("Only the last 4 digits — never store the full Aadhaar number.")
        return v

    def clean(self):
        data = super().clean()
        acct = data.get("account_no")
        if acct and not data.get("ifsc"):
            self.add_error("ifsc", "Add the IFSC so the payment can be sent.")
        if acct and not acct.isdigit():
            self.add_error("account_no", "Account number should have digits only.")
        if acct and acct != (self.instance.account_no or "") and acct != (data.get("account_no_again") or "").strip():
            self.add_error("account_no_again", "The two account numbers don't match. Check the passbook again.")
        name, phone = (data.get("name") or "").strip(), data.get("phone")
        if name and phone:
            same = m.Farmer.objects.filter(name__iexact=name, phone=phone).exclude(pk=self.instance.pk).first()
            if same:
                self.add_error("name", f"{same.name} with this phone is already added as {same.code}. "
                                       "Open that farmer instead of adding again.")
        return data


def clean_mobile(raw):
    digits = "".join(c for c in (raw or "") if c.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        raise forms.ValidationError("Enter a 10-digit mobile number.")
    if digits[0] not in "6789" and not settings.MILLDESK_DEMO:  # demo people have dummy numbers
        raise forms.ValidationError("Mobile numbers start with 6, 7, 8 or 9. Check the number.")
    return digits


GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]")
STATES = {"01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
          "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
          "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
          "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
          "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu",
          "27": "Maharashtra", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
          "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh"}


def clean_gst(raw):
    v = "".join((raw or "").upper().split())
    if v and (not GSTIN.fullmatch(v) or v[:2] not in STATES):
        raise forms.ValidationError("Check the GSTIN: 15 characters, like 36ABCDE1234F1Z5.")
    return v


class PurchaseForm(StyledForm):
    new_farmer_phone = forms.CharField(label="Phone", required=False,
                                       widget=forms.TextInput(attrs={"inputmode": "tel", "placeholder": "10-digit mobile"}))
    new_farmer_village = forms.CharField(label="Village", required=False)
    new_farmer_father = forms.CharField(label="Father / husband name", required=False)
    new_farmer_shared = forms.BooleanField(label="Different person, same family phone", required=False)

    class Meta:
        model = m.PaddyPurchase
        fields = ["date", "source", "farmer", "cmr_allotment", "variety", "broker", "vehicle_no", "weighbridge_slip",
                  "bags", "gross_kg", "tare_kg", "awaiting_tare", "moisture_pct", "other_deduction_kg", "rate_per_qtl",
                  "hamali_charged", "other_charges", "buffer_days", "quality_notes"]
        widgets = {"farmer": LookupWidget("farmer", "Type name, phone, village or code", "Add as new farmer")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.new_farmer = None
        self.show_new_farmer = self.is_bound and bool(self.data.get("new_farmer_phone") or self.data.get("farmer_new"))
        self.ask_shared = self.is_bound and bool(self.data.get("new_farmer_shared"))
        self.fields["cmr_allotment"].queryset = m.CMRAllotment.objects.filter(status="OPEN")
        self.fields["vehicle_no"].widget.attrs.update({"placeholder": "TS32T1234", "style": "text-transform:uppercase"})
        self.fields["tare_kg"].required = False  # may come later (second weighing after unloading)
        if not self.instance.pk and not self.is_bound:
            # Start empty, not "0": staff type straight in without deleting a zero first.
            for n in ("bags", "tare_kg", "moisture_pct"):
                self.fields[n].initial = None
                self.initial.pop(n, None)
        self.fields["bags"].required = True
        self.fields["moisture_pct"].required = True
        if not self.instance.pk:
            self.fields["buffer_days"].initial = m.CompanyProfile.get().buffer_days

    def clean_vehicle_no(self):
        return "".join((self.cleaned_data.get("vehicle_no") or "").upper().split())

    def _resolve_farmer(self, d):
        from .lookup import resolve_typed
        typed = self.fields["farmer"].widget.typed
        found = None if self.fields["farmer"].widget.is_new else resolve_typed("farmer", typed)
        if found:
            d["farmer"] = found
            return
        if not typed:
            self.add_error("farmer", "Type the farmer's name or phone number and pick them from the list.")
            return
        phone = self.data.get("new_farmer_phone", "").strip()
        if not phone:
            self.show_new_farmer = True
            self.add_error("new_farmer_phone", f"“{typed}” is not in the farmer list. Enter their phone number to add them, "
                                               "or pick an existing farmer above.")
            return
        try:
            phone = clean_mobile(phone)
        except forms.ValidationError as e:
            self.show_new_farmer = True
            self.add_error("new_farmer_phone", e)
            return
        people = m.Farmer.objects.filter(Q(phone=phone) | Q(alt_phone=phone))
        same = people.filter(name__iexact=typed).first() or people.first()
        # Families often share one phone, so the same number is allowed for a different name once confirmed.
        if same and not (d.get("new_farmer_shared") and same.name.lower() != typed.lower()):
            self.ask_shared = same.name.lower() != typed.lower()
            self.show_new_farmer = True
            self.add_error("new_farmer_phone", f"This number belongs to {same.name} ({same.code}, {same.village or 'no village'}). "
                                               "If it is the same person, pick them from the list."
                                               + (" If not, tick “Different person” below." if self.ask_shared else ""))
            return
        self.new_farmer = {"name": typed.title() if typed.islower() else typed, "phone": phone,
                           "village": d.get("new_farmer_village", "").strip(),
                           "father_name": d.get("new_farmer_father", "").strip()}

    def clean(self):
        d = super().clean()
        if d.get("source") == "PRIVATE":
            if not d.get("farmer"):
                self._resolve_farmer(d)
            if not d.get("rate_per_qtl"):
                self.add_error("rate_per_qtl", "Enter the agreed rate per quintal.")
            d["cmr_allotment"] = None
        elif d.get("source") == "CMR":
            d["farmer"] = None
            if not d.get("cmr_allotment"):
                self.add_error("cmr_allotment", "Choose which CMR allotment this govt paddy belongs to.")
        g, t = d.get("gross_kg"), d.get("tare_kg") or 0
        d["tare_kg"] = t or Decimal(0)
        if t:
            d["awaiting_tare"] = False
        if g is not None and t and g <= t:
            self.add_error("tare_kg", "Empty weight must be less than the loaded (gross) weight. Check the two readings.")
        if g is not None and not t and not d.get("awaiting_tare"):
            self.add_error("tare_kg", "Enter the empty vehicle weight, or tick “Empty weight after unloading” "
                                      "if the truck will be weighed again later.")
        mp = d.get("moisture_pct")
        if mp is not None and mp > 30:
            self.add_error("moisture_pct", "Moisture above 30% is not realistic. Please re-check the meter reading.")
        return d

    def save_new_farmer(self, user):
        """Create the farmer typed in on the inward screen (call inside the same transaction as the slip)."""
        if self.new_farmer:
            f = m.Farmer.objects.create(created_by=user, **self.new_farmer)
            self.instance.farmer = f
            return f


class FarmerPaymentForm(StyledForm):
    class Meta:
        model = m.FarmerPayment
        fields = ["date", "amount", "mode", "reference", "paid_from", "notes"]

    def __init__(self, *args, purchase=None, farmer=None, **kwargs):
        self.purchase = purchase
        self.farmer = farmer or (purchase.farmer if purchase else None)
        super().__init__(*args, **kwargs)
        if purchase and not self.instance.pk:
            self.fields["amount"].initial = purchase.balance

    def clean_amount(self):
        amt = self.cleaned_data["amount"]
        if self.purchase and amt > self.purchase.balance + Decimal("0.01"):
            raise forms.ValidationError(f"Only ₹{inr(self.purchase.balance)} is pending on this slip.")
        return amt

    def clean(self):
        d = super().clean()
        if d.get("mode") in ("NEFT", "UPI", "CHEQUE") and not d.get("reference"):
            self.add_error("reference", "Add the UTR / cheque number so the payment can be traced later.")
        ref = (d.get("reference") or "").strip()
        if ref and d.get("mode") != "CASH" and self.farmer:
            other = (m.FarmerPayment.objects.filter(reference__iexact=ref).exclude(purchase__farmer=self.farmer)
                     .select_related("purchase__farmer").first())
            if other:
                self.add_error("reference", f"This number was already used for {other.purchase.farmer.name} on "
                                            f"{other.date:%d %b %Y}. Check the bank statement.")
        return d


class BuyerForm(StyledForm):
    class Meta:
        model = m.Buyer
        fields = ["name", "kind", "gstin", "contact_person", "phone", "address", "city", "pincode", "state_name",
                  "state_code", "country", "credit_days", "opening_balance", "notes", "active"]

    def clean_gstin(self):
        return clean_gst(self.cleaned_data.get("gstin"))

    def clean(self):
        d = super().clean()
        if d.get("gstin"):  # the first two digits are the state, so the invoice always prints the right one
            d["state_code"], d["state_name"] = d["gstin"][:2], STATES[d["gstin"][:2]]
        return d


class SaleForm(StyledForm):
    new_buyer_city = forms.CharField(label="City / town", required=False)
    new_buyer_phone = forms.CharField(label="Phone", required=False, widget=forms.TextInput(attrs={"inputmode": "tel"}))
    new_buyer_gstin = forms.CharField(label="GSTIN (if registered)", required=False, max_length=15)

    class Meta:
        model = m.Sale
        fields = ["date", "buyer", "sale_type", "vehicle_no", "eway_bill_no", "eway_distance_km", "transporter",
                  "lr_no", "buyer_order_no", "destination", "payment_terms", "port", "country", "shipping_bill_no",
                  "container_no", "currency", "fx_rate", "notes"]
        widgets = {"buyer": LookupWidget("buyer", "Type buyer name, town or GSTIN", "Add as new buyer")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.new_buyer = None
        self.show_new_buyer = self.is_bound and any(self.data.get(k) for k in ("new_buyer_city", "new_buyer_phone", "buyer_new"))
        self.fields["vehicle_no"].widget.attrs.update({"style": "text-transform:uppercase"})
        self.fields["buyer"].required = False  # checked in clean(): a new buyer can be added from this screen

    def clean_vehicle_no(self):
        return "".join((self.cleaned_data.get("vehicle_no") or "").upper().split())

    def clean(self):
        from .lookup import resolve_typed
        d = super().clean()
        if not d.get("buyer") and "buyer" not in self.errors:
            typed = self.fields["buyer"].widget.typed
            found = None if self.fields["buyer"].widget.is_new else resolve_typed("buyer", typed)
            city, phone = d.get("new_buyer_city", "").strip(), d.get("new_buyer_phone", "").strip()
            try:
                gstin, gst_error = clean_gst(d.get("new_buyer_gstin")), None
            except forms.ValidationError as e:
                gstin, gst_error = "", e
            if found:
                d["buyer"] = found
            elif not typed:
                self.add_error("buyer", "Type the buyer's name and pick them from the list.")
            elif not (city or phone):
                self.show_new_buyer = True
                self.add_error("new_buyer_city", f"Enter {typed}'s city or phone to add them as a new buyer, "
                                                 "or pick an existing buyer from the list above.")
            elif gst_error:
                self.show_new_buyer = True
                self.add_error("new_buyer_gstin", gst_error)
            elif gstin and m.Buyer.objects.filter(gstin=gstin).exists():
                self.show_new_buyer = True
                self.add_error("new_buyer_gstin", f"{m.Buyer.objects.filter(gstin=gstin).first().name} already has this GSTIN. "
                                                  "Pick them from the list.")
            else:
                self.new_buyer = {"name": typed, "city": city, "phone": phone, "gstin": gstin,
                                  "state_code": gstin[:2] or "36", "state_name": STATES[gstin[:2] or "36"]}
        return d

    def save_new_buyer(self, user):
        if self.new_buyer:
            b = m.Buyer.objects.create(created_by=user, **self.new_buyer) if hasattr(m.Buyer, "created_by") \
                else m.Buyer.objects.create(**self.new_buyer)
            self.instance.buyer = b
            return b


class SaleItemForm(StyledForm):
    class Meta:
        model = m.SaleItem
        fields = ["product", "description", "bags", "qty_qtl", "rate_per_qtl", "gst_rate"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}


class BaseSaleItemFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        need = {}
        rows = 0
        for f in self.forms:
            if not getattr(f, "cleaned_data", None) or f.cleaned_data.get("DELETE"):
                continue
            rows += 1
            p, q = f.cleaned_data.get("product"), f.cleaned_data.get("qty_qtl") or 0
            if p:
                need[p] = need.get(p, 0) + q
        if not rows:
            raise forms.ValidationError("Add at least one item.")
        sale = self.instance if self.instance.pk else None
        for p, q in need.items():
            have = product_balance(p, exclude_sale=sale)
            if q > have:
                raise forms.ValidationError(
                    f"Only {have} qtl of {p} is in stock, but this invoice has {q} qtl. "
                    "Record the milling batch first, or add opening stock in Stock → Adjust.")


SaleItemFormSet = inlineformset_factory(m.Sale, m.SaleItem, form=SaleItemForm, formset=BaseSaleItemFormSet,
                                        extra=1, can_delete=True)


class BuyerReceiptForm(StyledForm):
    class Meta:
        model = m.BuyerReceipt
        fields = ["date", "amount", "mode", "reference", "notes"]

    def __init__(self, *args, sale=None, **kwargs):
        self.sale = sale
        super().__init__(*args, **kwargs)
        if sale and not self.instance.pk:
            self.fields["amount"].initial = sale.balance

    def clean_amount(self):
        amt = self.cleaned_data["amount"]
        if self.sale and amt > self.sale.balance + Decimal("0.01"):
            raise forms.ValidationError(f"Only ₹{inr(self.sale.balance)} is pending on this invoice.")
        return amt


class MillingBatchForm(StyledForm):
    class Meta:
        model = m.MillingBatch
        fields = ["date", "variety", "rice_type", "paddy_qtl", "cmr_allotment", "machine_hours", "power_units", "notes"]

    def clean(self):
        d = super().clean()
        v, q = d.get("variety"), d.get("paddy_qtl")
        if v and q:
            have = variety_balance(v, exclude_batch=self.instance if self.instance.pk else None)
            if q > have:
                self.add_error("paddy_qtl", f"Only {have} qtl of {v} paddy is in stock.")
        return d


class MillingOutputForm(StyledForm):
    class Meta:
        model = m.MillingOutput
        fields = ["product", "qty_qtl", "bags"]


class BaseOutputFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        total = sum((f.cleaned_data.get("qty_qtl") or 0) for f in self.forms
                    if getattr(f, "cleaned_data", None) and not f.cleaned_data.get("DELETE"))
        paddy = getattr(self, "paddy_qtl", None)
        if paddy and total > paddy:
            raise forms.ValidationError(f"Outputs add up to {total} qtl, more than the {paddy} qtl of paddy milled.")


MillingOutputFormSet = inlineformset_factory(m.MillingBatch, m.MillingOutput, form=MillingOutputForm,
                                             formset=BaseOutputFormSet, extra=0, can_delete=True)


class CMRAllotmentForm(StyledForm):
    class Meta:
        model = m.CMRAllotment
        fields = ["season", "agency", "order_no", "order_date", "variety", "rice_type", "paddy_allotted_qtl",
                  "outturn_pct", "delivery_due", "milling_charge_per_qtl", "bank_guarantee_amount",
                  "bank_guarantee_expiry", "status", "notes"]


class CMRDeliveryForm(StyledForm):
    class Meta:
        model = m.CMRDelivery
        fields = ["lot_no", "sent_on", "depot", "vehicle_no", "product", "bags", "qty_qtl", "frk_blended",
                  "status", "result_on", "ack_no", "moisture_pct", "broken_pct", "damaged_pct", "accepted_qtl",
                  "value_cut", "rejection_reason", "redelivery_of"]

    def __init__(self, *args, allotment=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.allotment = allotment or getattr(self.instance, "allotment", None)
        if self.allotment:
            self.fields["redelivery_of"].queryset = self.allotment.deliveries.filter(status="REJECTED")

    def clean(self):
        d = super().clean()
        st = d.get("status")
        if st == "REJECTED" and not d.get("rejection_reason"):
            self.add_error("rejection_reason", "Write why FCI rejected the lot — needed for the appeal and re-delivery.")
        if st in ("ACCEPTED", "CUT") and not d.get("ack_no"):
            self.add_error("ack_no", "Enter the acceptance note (ACK) number from the depot.")
        if st == "CUT" and not d.get("accepted_qtl"):
            self.add_error("accepted_qtl", "Enter the quantity accepted after the cut.")
        if d.get("accepted_qtl") and d.get("qty_qtl") and d["accepted_qtl"] > d["qty_qtl"]:
            self.add_error("accepted_qtl", "Accepted quantity cannot be more than what was sent.")
        p, q = d.get("product"), d.get("qty_qtl")
        if p and q and st != "REJECTED" and not self.instance.pk:
            have = product_balance(p)
            if q > have:
                self.add_error("qty_qtl", f"Only {have} qtl of {p} is in stock.")
        return d


class StockHoldForm(StyledForm):
    class Meta:
        model = m.StockHold
        fields = ["product", "qty_qtl", "held_on", "rate_today", "target_rate", "review_on", "reason"]

    def clean(self):
        d = super().clean()
        p, q = d.get("product"), d.get("qty_qtl")
        if p and q:
            held = m.StockHold.objects.filter(product=p, released_on__isnull=True).exclude(pk=self.instance.pk)
            already = sum((h.qty_qtl for h in held), Decimal(0))
            free = product_balance(p) - already
            if q > free:
                self.add_error("qty_qtl", f"Only {free} qtl of {p} is free to hold.")
        return d


class StockReleaseForm(StyledForm):
    class Meta:
        model = m.StockHold
        fields = ["released_on", "release_note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["released_on"].required = True


class StockAdjustmentForm(StyledForm):
    class Meta:
        model = m.StockAdjustment
        fields = ["date", "variety", "product", "qty_qtl", "reason", "notes"]

    def clean(self):
        d = super().clean()
        if bool(d.get("variety")) == bool(d.get("product")):
            raise forms.ValidationError("Choose either a paddy variety or a product (one of them).")
        return d


class LabourerForm(StyledForm):
    class Meta:
        model = m.Labourer
        fields = ["name", "gang", "phone", "pay_type", "rate", "account_no", "ifsc", "active"]


class LabourWorkForm(StyledForm):
    class Meta:
        model = m.LabourWork
        fields = ["date", "labourer", "work", "bags", "days", "rate", "purchase", "sale", "notes"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["purchase"].queryset = m.PaddyPurchase.objects.order_by("-id")[:200]
        self.fields["sale"].queryset = m.Sale.objects.order_by("-id")[:200]

    def clean(self):
        d = super().clean()
        lab = d.get("labourer")
        if lab and lab.pay_type == "HAMALI" and not d.get("bags"):
            self.add_error("bags", "Enter the number of bags handled.")
        if lab and lab.pay_type != "HAMALI" and not d.get("days"):
            self.add_error("days", "Enter the days worked (0.5 for half day).")
        return d


class LabourPaymentForm(StyledForm):
    class Meta:
        model = m.LabourPayment
        fields = ["date", "labourer", "amount", "mode", "notes"]


class ExpenseForm(StyledForm):
    class Meta:
        model = m.Expense
        fields = ["date", "category", "description", "amount", "paid_to", "mode", "reference", "bill"]


class MachineForm(StyledForm):
    class Meta:
        model = m.Machine
        fields = ["name", "section", "make_model", "installed_on", "service_every_days", "service_every_hours",
                  "vendor_phone", "active"]


class MaintenanceForm(StyledForm):
    class Meta:
        model = m.MaintenanceLog
        fields = ["machine", "date", "kind", "work_done", "cost", "done_by", "downtime_hours"]


class DocumentForm(StyledForm):
    class Meta:
        model = m.Document
        fields = ["title", "category", "file", "number", "issued_on", "expires_on", "farmer", "buyer", "notes"]

    def clean_file(self):
        f = self.cleaned_data.get("file")
        if f and hasattr(f, "name"):
            ext = f.name.rsplit(".", 1)[-1].lower()
            if ext not in ("pdf", "jpg", "jpeg", "png", "webp", "doc", "docx", "xls", "xlsx"):
                raise forms.ValidationError("Upload a PDF, photo, Word or Excel file.")
        return f


class ReminderForm(StyledForm):
    class Meta:
        model = m.Reminder
        fields = ["title", "due_on", "notes"]


class CompanyForm(StyledForm):
    class Meta:
        model = m.CompanyProfile
        fields = "__all__"


class VarietyForm(StyledForm):
    class Meta:
        model = m.PaddyVariety
        fields = ["name", "grade", "msp_rate", "bonus_rate", "usual_rate", "market_names", "market_adjust", "notes", "active"]


class ProductForm(StyledForm):
    class Meta:
        model = m.Product
        fields = ["name", "kind", "variety", "hsn", "gst_rate", "usual_rate", "min_stock_qtl", "active"]


class BrokerForm(StyledForm):
    class Meta:
        model = m.Broker
        fields = ["name", "phone", "commission_per_qtl", "active"]


ROLE_CHOICES = [("Manager", "Manager — everything, including database & profit"),
                ("Clerk", "Clerk — data entry and printing only"),
                ("Owner", "Owner — owner app (read-only summary)")]


class UserForm(forms.Form):
    first_name = forms.CharField(label="Name", max_length=60)
    username = forms.CharField(label="Login ID", max_length=30)
    role = forms.ChoiceField(choices=ROLE_CHOICES)
    password = forms.CharField(widget=forms.PasswordInput, min_length=6, required=False,
                               help_text="At least 6 characters. Leave blank to keep the current password.")
    is_active = forms.BooleanField(label="Can log in", required=False, initial=True)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if user is None:
            self.fields["password"].required = True

    def clean_username(self):
        u = self.cleaned_data["username"].strip().lower()
        qs = User.objects.filter(username=u)
        if self.user:
            qs = qs.exclude(pk=self.user.pk)
        if qs.exists():
            raise forms.ValidationError("That login ID is taken.")
        return u

    def save(self):
        u = self.user or User()
        u.username = self.cleaned_data["username"]
        u.first_name = self.cleaned_data["first_name"]
        u.is_active = self.cleaned_data["is_active"]
        role = self.cleaned_data["role"]
        u.is_staff = role == "Manager"  # managers may open the Database screen
        if self.cleaned_data.get("password"):
            u.set_password(self.cleaned_data["password"])
        u.save()
        u.groups.set([Group.objects.get_or_create(name=role)[0]])
        if role == "Manager":
            from django.contrib.auth.models import Permission
            u.user_permissions.set(Permission.objects.filter(content_type__app_label="mill"))
        else:
            u.user_permissions.clear()
        return u
