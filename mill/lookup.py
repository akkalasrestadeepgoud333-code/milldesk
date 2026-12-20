"""Type-to-search for farmers and buyers: staff type a name, phone, code or village instead of scrolling a list."""
from django.db.models import Max, Q

from . import models as m


def _digits(s):
    return "".join(ch for ch in s if ch.isdigit())


def farmer_item(f):
    last = getattr(f, "_last_variety", None)
    return {
        "id": f.pk, "label": f.name,
        "sub": " · ".join(x for x in [f.code, f.village, f.phone] if x),
        "warn": "" if f.bank_ready else "Bank details not added yet: add them before payment.",
        "variety": last,
    }


def buyer_item(b):
    return {
        "id": b.pk, "label": b.name,
        "sub": " · ".join(x for x in [b.city, b.gstin and f"GSTIN {b.gstin}", b.phone] if x),
        "warn": "", "credit_days": b.credit_days,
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
