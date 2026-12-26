"""Type-to-search for farmers and buyers: staff type a name, phone, code or village instead of scrolling a list."""
from django.db.models import Count, Max, Q

from . import models as m


def _digits(s):
    return "".join(ch for ch in s if ch.isdigit())


def farmer_item(f):
    last = getattr(f, "_last_variety", None)
    return {
        "id": f.pk, "label": f.name,
        "kind": f.kind,
        "sub": " · ".join(x for x in ["Trader" if f.kind == "TRADER" else "", f.code, f.village, f.phone] if x),
        "warn": "" if f.bank_ready else "Bank details not added yet: add them before payment.",
        "variety": last, "advance": str(sum((a.left for a in f.advances.all()), m.D0)),
    }


def buyer_item(b):
    return {
        "id": b.pk, "label": b.name,
        "sub": " · ".join(x for x in [b.city, b.gstin and f"GSTIN {b.gstin}", b.phone] if x),
        "warn": "", "credit_days": b.credit_days, "advance": str(sum((a.left for a in b.advances.all()), m.D0)),
    }


def search_farmers(q, limit=8):
    q = (q or "").strip()
    qs = m.Farmer.objects.filter(active=True)
    for term in q.split():
        cond = Q(name__icontains=term) | Q(father_name__icontains=term) | Q(village__icontains=term) | Q(code__iexact=term)
        if len(_digits(term)) >= 3:
            cond |= Q(phone__contains=_digits(term)) | Q(alt_phone__contains=_digits(term))
        qs = qs.filter(cond)
    rows = list(qs.annotate(last_buy=Max("purchases__date")).order_by("name")[:60])
    low = q.lower()
    # Names starting with what was typed first, then farmers who came most recently.
    rows.sort(key=lambda f: (not f.name.lower().startswith(low), -(f.last_buy.toordinal() if f.last_buy else 0), f.name))
    rows = rows[:limit]
    last = {}
    for p in m.PaddyPurchase.objects.filter(farmer__in=rows).order_by("farmer_id", "-date", "-id").values("farmer_id", "variety_id"):
        last.setdefault(p["farmer_id"], p["variety_id"])
    for f in rows:
        f._last_variety = last.get(f.pk)
    return [farmer_item(f) for f in rows]


def search_buyers(q, limit=8):
    q = (q or "").strip()
    qs = m.Buyer.objects.filter(active=True)
    for term in q.split():
        cond = Q(name__icontains=term) | Q(city__icontains=term) | Q(gstin__iexact=term) | Q(contact_person__icontains=term)
        if len(_digits(term)) >= 3:
            cond |= Q(phone__contains=_digits(term))
        qs = qs.filter(cond)
    rows = list(qs.order_by("name")[:60])
    low = q.lower()
    rows.sort(key=lambda b: (not b.name.lower().startswith(low), b.name))
    return [buyer_item(b) for b in rows[:limit]]


# Boxes that remember what was typed before. The words come from saved records, so there is no extra list to look after:
# a new one appears after saving, and a wrong one disappears when that record is corrected.
SUGGEST = {
    "vehicle": [(m.PaddyPurchase, "vehicle_no"), (m.Sale, "vehicle_no"), (m.CMRDelivery, "vehicle_no")],
    "village": [(m.Farmer, "village")],
    "mandal": [(m.Farmer, "mandal")],
    "district": [(m.Farmer, "district")],
    "bank": [(m.Farmer, "bank_name"), (m.MillAccount, "bank_name")],
    "branch": [(m.Farmer, "branch")],
    "ifsc": [(m.Farmer, "ifsc"), (m.MillAccount, "ifsc")],
    "town": [(m.Buyer, "city"), (m.Sale, "destination")],
    "transporter": [(m.Sale, "transporter")],
    "terms": [(m.Sale, "payment_terms")],
    "port": [(m.Sale, "port")],
    "depot": [(m.CMRDelivery, "depot")],
    "agency": [(m.CMRAllotment, "agency")],
    "season": [(m.CMRAllotment, "season")],
    "gang": [(m.Labourer, "gang")],
    "section": [(m.Machine, "section")],
    "done_by": [(m.MaintenanceLog, "done_by")],
    "spent_on": [(m.Expense, "description")],
    "paid_to": [(m.Expense, "paid_to")],
}
# Which form box uses which list: "Model.field", or just the field name when it means the same everywhere.
SUGGEST_FIELDS = {
    "vehicle_no": "vehicle", "village": "village", "new_farmer_village": "village", "mandal": "mandal", "district": "district",
    "bank_name": "bank", "branch": "branch", "ifsc": "ifsc", "city": "town", "new_buyer_city": "town", "destination": "town",
    "transporter": "transporter", "payment_terms": "terms", "port": "port", "depot": "depot", "agency": "agency",
    "season": "season", "gang": "gang", "section": "section", "done_by": "done_by",
    "Expense.description": "spent_on", "Expense.paid_to": "paid_to",
}


def plain(text):
    """TS 32-T 1234 and ts32t1234 are the same truck."""
    return "".join(c for c in (text or "").upper() if c.isalnum())


def suggest(kind, q="", farmer=None, limit=8):
    """What was typed in this box before: best match first, then the most used (for trucks, the latest)."""
    truck = kind == "vehicle"
    norm = plain if truck else (lambda t: " ".join((t or "").split()).casefold())
    found = {}
    for model, field in SUGGEST[kind]:
        when = "created_at" if any(f.name == "created_at" for f in model._meta.fields) else "id"
        for text, n, last in model.objects.exclude(**{field: ""}).order_by().values_list(field).annotate(n=Count("id"), last=Max(when)):
            key = norm(text)
            if not key:
                continue
            row = found.setdefault(key, {"text": key if truck else text.strip(), "top": 0, "n": 0, "last": 0})
            if n > row["top"] and not truck:  # show the spelling used most
                row["text"], row["top"] = text.strip(), n
            row["n"] += n
            row["last"] = max(row["last"], last.timestamp() if when == "created_at" else 0)
    want = norm(q)
    mine = set()
    if truck and farmer:  # trucks this farmer came with before go on top
        mine = {plain(x) for x in m.PaddyPurchase.objects.filter(farmer_id=farmer).values_list("vehicle_no", flat=True)}
    keys = [k for k in found if want in k]
    keys.sort(key=lambda k: (k not in mine, not k.startswith(want), -found[k]["last"] if truck else -found[k]["n"], k))
    keys = keys[:limit]
    subs = {}
    if truck:
        slips = m.PaddyPurchase.objects.filter(vehicle_no__in=keys).select_related("farmer").order_by("date", "id")
        subs = {p.vehicle_no: f"Last inward {p.date.day} {p.date:%b %Y} · {p.farmer.name if p.farmer else 'Govt CMR'}" for p in slips}
    return [{"label": found[k]["text"], "sub": subs.get(k, "")} for k in keys]


KINDS = {
    "farmer": (m.Farmer, search_farmers, farmer_item),
    "buyer": (m.Buyer, search_buyers, buyer_item),
}


def resolve_typed(kind, text):
    """If JavaScript was off or the person didn't click a suggestion, accept an exact unique match."""
    model, search, _ = KINDS[kind]
    text = (text or "").strip()
    if not text:
        return None
    exact = list(model.objects.filter(active=True, name__iexact=text)[:2])
    if len(exact) == 1:
        return exact[0]
    d = _digits(text)
    if len(d) == 10:
        by_phone = list(model.objects.filter(active=True, phone__endswith=d)[:2])
        if len(by_phone) == 1:
            return by_phone[0]
    if kind == "farmer":
        by_code = model.objects.filter(code__iexact=text).first()
        if by_code:
            return by_code
    return None
