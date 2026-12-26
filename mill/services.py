"""Calculations shared by the staff app, the owner app and reports."""
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote

from django.conf import settings
from django.db.models import Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .utils import inr
from .models import (
    ADV, D0, BuyerAdvance, CMRAllotment, CMRDelivery, CompanyProfile, Document, Expense, FarmerAdvance, FarmerPayment, LabourPayment,
    DailyRate, LabourWork, Machine, MaintenanceLog, MillingBatch, MillingOutput, PaddyPurchase, PaddyVariety,
    Product, Reminder, Sale, SaleItem, StockAdjustment, StockHold, BuyerReceipt, r2, r3,
)


def _sum(qs, field):
    return qs.aggregate(s=Sum(field))["s"] or D0


# ---------------------------------------------------------------------------
# Stock (always derived from movements, so it can never silently drift)
# ---------------------------------------------------------------------------
def _by(qs, key, field):
    """{key id: sum(field)} in one grouped query."""
    return {k: (s or D0) for k, s in qs.values(key).annotate(s=Sum(field)).values_list(key, "s").order_by()}


def _paddy_moves(as_of=None):
    d = {"date__lte": as_of} if as_of else {}
    return {
        "inward": _by(PaddyPurchase.objects.filter(**d), "variety", "final_weight_kg"),
        "own": _by(PaddyPurchase.objects.filter(source__in=PaddyPurchase.BOUGHT, **d), "variety", "final_weight_kg"),
        "own_amt": _by(PaddyPurchase.objects.filter(source__in=PaddyPurchase.BOUGHT, **d), "variety", "gross_amount"),
        "milled": _by(MillingBatch.objects.filter(**d), "variety", "paddy_qtl"),
        "own_milled": _by(MillingBatch.objects.filter(cmr_allotment__isnull=True, **d), "variety", "paddy_qtl"),
        "adj": _by(StockAdjustment.objects.filter(variety__isnull=False, **d), "variety", "qty_qtl"),
    }


def _product_moves(as_of=None):
    d = lambda f: {f: as_of} if as_of else {}
    return {
        "produced": _by(MillingOutput.objects.filter(**d("batch__date__lte")), "product", "qty_qtl"),
        "govt_made": _by(MillingOutput.objects.filter(batch__cmr_allotment__isnull=False, **d("batch__date__lte")),
                         "product", "qty_qtl"),
        "sold": _by(SaleItem.objects.filter(**d("sale__date__lte")), "product", "qty_qtl"),
        "to_govt": _by(CMRDelivery.objects.filter(**d("sent_on__lte")).exclude(status="REJECTED"), "product", "qty_qtl"),
        "adj": _by(StockAdjustment.objects.filter(product__isnull=False, **d("date__lte")), "product", "qty_qtl"),
    }


def paddy_stock():
    rows, mv = [], _paddy_moves()
    for v in PaddyVariety.objects.all():
        inward = mv["inward"].get(v.id, D0) / 100
        milled, adj = mv["milled"].get(v.id, D0), mv["adj"].get(v.id, D0)
        own = mv["own"].get(v.id, D0) / 100
        if inward or milled or adj:
            rows.append({"variety": v, "inward": r3(inward), "own": r3(own), "cmr": r3(inward - own),
                         "milled": r3(milled), "adjust": r3(adj), "balance": r3(inward - milled + adj)})
    return rows


def product_stock():
    rows, mv = [], _product_moves()
    holds = _by(StockHold.objects.filter(released_on__isnull=True), "product", "qty_qtl")
    for p in Product.objects.all():
        produced, sold = mv["produced"].get(p.id, D0), mv["sold"].get(p.id, D0)
        to_govt, adj = mv["to_govt"].get(p.id, D0), mv["adj"].get(p.id, D0)
        bal = r3(produced - sold - to_govt + adj)
        held = r3(holds.get(p.id) or 0)
        # Every product in use is listed, even at zero, so a new mill sees both broken rice types from day one.
        if p.active or produced or sold or to_govt or adj or held:
            rows.append({
                "product": p, "produced": r3(produced), "sold": r3(sold), "to_govt": r3(to_govt),
                "adjust": r3(adj), "balance": bal, "held": held, "available": r3(bal - held),
                "value": r2(bal * p.usual_rate), "low": p.min_stock_qtl and bal < p.min_stock_qtl,
            })
    return rows


def stock_value(as_of):
    """Estimated value of the mill's OWN stock on a date (govt CMR paddy and rice owed to govt excluded).
    Own paddy at its average buying price; rice and by-products at the usual selling rate."""
    total, pm, mv = D0, _paddy_moves(as_of), _product_moves(as_of)
    for v in PaddyVariety.objects.all():
        qtl_in = pm["own"].get(v.id, D0) / 100
        bal = qtl_in - pm["own_milled"].get(v.id, D0) + pm["adj"].get(v.id, D0)
        if bal > 0:
            avg = (pm["own_amt"].get(v.id, D0) / qtl_in) if qtl_in else (v.usual_rate or v.msp_rate + v.bonus_rate)
            total += bal * avg
    for p in Product.objects.all():
        to_govt = mv["to_govt"].get(p.id, D0)
        bal = mv["produced"].get(p.id, D0) - mv["sold"].get(p.id, D0) - to_govt + mv["adj"].get(p.id, D0)
        if p.kind == "RICE":  # rice milled from govt paddy and not yet delivered belongs to the govt
            bal -= max(mv["govt_made"].get(p.id, D0) - to_govt, D0)
        if bal > 0:
            total += bal * p.usual_rate
    return r2(total)


def product_balance(product, exclude_sale=None):
    produced = _sum(MillingOutput.objects.filter(product=product), "qty_qtl")
    sold_qs = SaleItem.objects.filter(product=product)
    if exclude_sale is not None:
        sold_qs = sold_qs.exclude(sale=exclude_sale)
    to_govt = _sum(CMRDelivery.objects.filter(product=product).exclude(status="REJECTED"), "qty_qtl")
    adj = _sum(StockAdjustment.objects.filter(product=product), "qty_qtl")
    return r3(produced - _sum(sold_qs, "qty_qtl") - to_govt + adj)


def variety_balance(variety, exclude_batch=None):
    inward = _sum(PaddyPurchase.objects.filter(variety=variety), "final_weight_kg") / 100
    qs = MillingBatch.objects.filter(variety=variety)
    if exclude_batch is not None:
        qs = qs.exclude(pk=exclude_batch.pk)
    adj = _sum(StockAdjustment.objects.filter(variety=variety), "qty_qtl")
    return r3(inward - _sum(qs, "paddy_qtl") + adj)


# ---------------------------------------------------------------------------
# Money owed both ways
# ---------------------------------------------------------------------------
def farmer_dues():
    """Open private purchases with their balance, oldest due first."""
    out = []
    for p in (PaddyPurchase.objects.filter(source__in=PaddyPurchase.BOUGHT, status__in=["DUE", "PART"])
              .select_related("farmer", "variety").annotate(_paid=Sum("payments__amount")).order_by("due_date", "id")):
        bal = p.balance
        if bal > 0:
            out.append((p, bal))
    return out


def buyer_dues():
    out = []
    for s in (Sale.objects.exclude(status="PAID").select_related("buyer")
              .annotate(_received=Sum("receipts__amount")).order_by("due_date", "id")):
        bal = s.balance
        if bal > 0:
            out.append((s, bal))
    return out


def advances_open():
    """(with farmers, from buyers): advance money not yet adjusted against a slip or invoice."""
    return (r2(_sum(FarmerAdvance.objects, "amount") - _sum(FarmerPayment.objects.filter(mode=ADV), "amount")),
            r2(_sum(BuyerAdvance.objects, "amount") - _sum(BuyerReceipt.objects.filter(mode=ADV), "amount")))


def money_out(**when):
    """Real money given to farmers: payments and advances, never counting an advance twice."""
    return r2(_sum(FarmerPayment.objects.exclude(mode=ADV).filter(**when), "amount")
              + _sum(FarmerAdvance.objects.filter(**when), "amount"))


def money_in(**when):
    return r2(_sum(BuyerReceipt.objects.exclude(mode=ADV).filter(**when), "amount")
              + _sum(BuyerAdvance.objects.filter(**when), "amount"))


# ---------------------------------------------------------------------------
# Sales report
# ---------------------------------------------------------------------------
def sales_report(start, end):
    """Everything invoiced between two dates: totals, by product, by buyer, and each invoice."""
    invoices = list(Sale.objects.filter(date__range=(start, end)).select_related("buyer")
                    .annotate(_received=Sum("receipts__amount")).order_by("date", "number"))
    products, qtl_of, buyers = {}, {}, {}
    for it in SaleItem.objects.filter(sale__date__range=(start, end)).select_related("product"):
        row = products.setdefault(it.product_id, {"product": it.product, "bags": 0, "qtl": D0, "amount": D0})
        row["bags"] += it.bags or 0
        row["qtl"] += it.qty_qtl
        row["amount"] += it.amount
        qtl_of[it.sale_id] = qtl_of.get(it.sale_id, D0) + it.qty_qtl
    for row in products.values():
        row["avg"] = r2(row["amount"] / row["qtl"]) if row["qtl"] else D0
    total = {"count": len(invoices), "qtl": D0, "taxable": D0, "tax": D0, "billed": D0, "received": D0, "pending": D0}
    for sale in invoices:
        sale.qtl = qtl_of.get(sale.pk, D0)
        b = buyers.setdefault(sale.buyer_id, {"buyer": sale.buyer, "count": 0, "qtl": D0, "billed": D0,
                                              "received": D0, "pending": D0})
        b["count"] += 1
        for row in (b, total):
            row["qtl"] += sale.qtl
            row["billed"] += sale.grand_total
            row["received"] += sale.received
            row["pending"] += sale.balance
        total["taxable"] += sale.taxable_total
        total["tax"] += sale.tax_total
    return {"invoices": invoices, "total": total,
            "products": sorted(products.values(), key=lambda r: -r["amount"]),
            "buyers": sorted(buyers.values(), key=lambda r: -r["billed"])}


# ---------------------------------------------------------------------------
# Profit & loss (accrual basis: purchases & sales when they happen)
# ---------------------------------------------------------------------------
def profit_and_loss(start, end):
    sales = SaleItem.objects.filter(sale__date__range=(start, end))
    income = OrderedDict()
    for kind, label in Product.KIND:
        amt = _sum(sales.filter(product__kind=kind), "amount")
        if amt:
            income[label] = r2(amt)
    cmr_income = D0
    for a in CMRAllotment.objects.all():
        accepted = _sum(a.deliveries.filter(status__in=["ACCEPTED", "CUT"], result_on__range=(start, end)), "accepted_qtl")
        if a.outturn_pct:
            cmr_income += accepted / (a.outturn_pct / 100) * a.milling_charge_per_qtl
    if cmr_income:
        income["CMR milling charges (earned)"] = r2(cmr_income)
    opening, closing = stock_value(start - timedelta(days=1)), stock_value(end)
    if closing != opening:
        income["Change in own stock value (estimate)"] = r2(closing - opening)
    penalties = _sum(CMRDelivery.objects.filter(result_on__range=(start, end)), "value_cut")

    costs = OrderedDict()
    purchases = PaddyPurchase.objects.filter(date__range=(start, end), source__in=PaddyPurchase.BOUGHT)
    costs["Paddy purchased"] = r2(_sum(purchases, "gross_amount"))
    costs["Less: cash cutting"] = -r2(_sum(purchases, "cash_cut_amount"))
    costs["Less: other cuts"] = -r2(_sum(purchases, "other_charges"))
    costs["Lorry rent (paddy inward)"] = r2(_sum(purchases, "lorry_rent"))
    costs["Less: lorry rent cut from farmers"] = -r2(_sum(purchases.filter(lorry_from_farmer=True), "lorry_rent"))
    costs["Broker commission"] = r2(_sum(purchases, "commission"))
    costs["Labour (hamali & wages)"] = r2(_sum(LabourWork.objects.filter(date__range=(start, end)), "amount"))
    hamali_recovered = r2(_sum(purchases, "hamali_charged"))
    if hamali_recovered:
        costs["Less: hamali recovered from farmers"] = -hamali_recovered
    for cat, label in Expense.CATEGORY:
        amt = _sum(Expense.objects.filter(date__range=(start, end), category=cat), "amount")
        if amt:
            costs[label] = r2(amt)
    costs["Machine maintenance"] = r2(_sum(MaintenanceLog.objects.filter(date__range=(start, end)), "cost"))
    if penalties:
        costs["CMR value cuts / penalties"] = r2(penalties)
    costs = OrderedDict((k, v) for k, v in costs.items() if v)

    total_income = r2(sum(income.values(), D0))
    total_cost = r2(sum(costs.values(), D0))
    return {
        "income": income, "costs": costs, "total_income": total_income, "total_cost": total_cost,
        "profit": r2(total_income - total_cost), "start": start, "end": end,
        "opening_stock": opening, "closing_stock": closing,
        "note": "Stock is valued as an estimate: own paddy at its average buying price, rice and by-products at "
                "the usual selling rate set in Products. Govt CMR paddy and rice are not counted — they are not "
                "the mill's property.",
    }


def monthly_trend(months=6):
    today = timezone.localdate()
    start = (today.replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1)
    sales = dict((r["m"].date() if hasattr(r["m"], "date") else r["m"], r["t"]) for r in
                 Sale.objects.filter(date__gte=start).annotate(m=TruncMonth("date")).values("m").annotate(t=Sum("grand_total")))
    buys = dict((r["m"].date() if hasattr(r["m"], "date") else r["m"], r["t"]) for r in
                PaddyPurchase.objects.filter(date__gte=start, source__in=PaddyPurchase.BOUGHT).annotate(m=TruncMonth("date"))
                .values("m").annotate(t=Sum("gross_amount")))
    out, d = [], start
    for _ in range(months):
        out.append({"month": d, "sales": r2(sales.get(d) or 0), "purchases": r2(buys.get(d) or 0)})
        d = (d + timedelta(days=32)).replace(day=1)
    peak = max([max(m["sales"], m["purchases"]) for m in out] + [Decimal(1)])
    for m in out:
        m["sales_pct"] = int(m["sales"] / peak * 100)
        m["purchases_pct"] = int(m["purchases"] / peak * 100)
    return out


# ---------------------------------------------------------------------------
# Reminders ("buffer messages") — everything that needs someone's attention
# ---------------------------------------------------------------------------
def reminders():
    c = CompanyProfile.get()
    today = timezone.localdate()
    soon = today + timedelta(days=c.reminder_window_days)
    items = []

    def add(level, group, title, detail, url, when=None, whatsapp=None):
        items.append({"level": level, "group": group, "title": title, "detail": detail,
                      "url": url, "when": when, "whatsapp": whatsapp})

    from .backups import warning
    problem = warning(c)
    if problem:
        add("red", "Backup", "The second backup copy is not working", problem, "/settings/#backup")

    for p in PaddyPurchase.objects.filter(awaiting_tare=True).select_related("farmer", "cmr_allotment"):
        add("red" if p.date < today else "orange", "Empty weight pending",
            f"Enter empty weight for {p.vehicle_no or p.number}",
            f"{p.number} · {p.farmer.name if p.farmer else 'Govt CMR'} · weighed loaded on {p.date:%d %b}",
            f"/purchases/{p.pk}/edit/", p.date)

    for p, bal in farmer_dues():
        if p.due_date and p.due_date <= soon:
            late = p.due_date < today
            add("red" if late else "orange", "Farmer payments",
                f"Pay {p.farmer.name} ₹{inr(bal, 0)}",
                f"{p.number} · {p.final_qtl} qtl {p.variety} · due {p.due_date:%d %b}"
                + (f" · {(today - p.due_date).days} days late" if late else ""),
                p.get_absolute_url(), p.due_date, whatsapp_link(p.farmer.phone, farmer_due_message(p, bal, c)))

    for s, bal in buyer_dues():
        if s.due_date and s.due_date <= soon:
            late = s.due_date < today
            add("red" if late else "orange", "Money to collect",
                f"Collect ₹{inr(bal, 0)} from {s.buyer.name}",
                f"Invoice {s.number} dated {s.date:%d %b} · due {s.due_date:%d %b}",
                s.get_absolute_url(), s.due_date,
                whatsapp_link(s.buyer.phone, buyer_due_message(s, bal, c)) if s.buyer.phone else None)

    for d in CMRDelivery.objects.filter(status__in=["SENT", "INSPECT"]).select_related("allotment"):
        add("red" if d.days_waiting > 7 else "blue", "Govt quality check",
            f"Lot {d.lot_no} awaiting FCI result",
            f"{d.qty_qtl} qtl sent to {d.depot} on {d.sent_on:%d %b} · waiting {d.days_waiting} days",
            d.allotment.get_absolute_url(), d.sent_on)
    for d in CMRDelivery.objects.filter(status="REJECTED", redeliveries__isnull=True).select_related("allotment"):
        add("red", "Govt quality check", f"Lot {d.lot_no} rejected – re-deliver",
            d.rejection_reason or "Reason not recorded", d.allotment.get_absolute_url(), d.result_on)

    for a in CMRAllotment.objects.filter(status="OPEN"):
        if a.delivery_due and a.rice_balance_qtl > 0 and a.delivery_due <= today + timedelta(days=15):
            add("red" if a.delivery_due < today else "orange", "Govt CMR deadline",
                f"{a.rice_balance_qtl} qtl CMR rice still due",
                f"{a.order_no} · deadline {a.delivery_due:%d %b %Y}", a.get_absolute_url(), a.delivery_due)
        if a.bank_guarantee_expiry and a.bank_guarantee_expiry <= today + timedelta(days=30):
            add("orange", "Documents", f"Bank guarantee for {a.order_no} expires",
                f"₹{inr(a.bank_guarantee_amount, 0)} · {a.bank_guarantee_expiry:%d %b %Y}", a.get_absolute_url(),
                a.bank_guarantee_expiry)

    for m in Machine.objects.filter(active=True).prefetch_related("logs"):
        if m.next_due <= soon:
            add("red" if m.next_due < today else "orange", "Machine service",
                f"Service {m.name}", f"{m.section} · due {m.next_due:%d %b}", "/maintenance/", m.next_due)

    for doc in Document.objects.filter(expires_on__isnull=False, expires_on__lte=today + timedelta(days=30)):
        add("red" if doc.expires_on < today else "orange", "Documents",
            f"{doc.title} {'expired' if doc.expires_on < today else 'expires soon'}",
            f"{doc.get_category_display()} · {doc.expires_on:%d %b %Y}", "/documents/", doc.expires_on)

    for h in StockHold.objects.filter(released_on__isnull=True, review_on__lte=today):
        add("blue", "Held stock", f"Review held {h.product} ({h.qty_qtl} qtl)",
            f"Held since {h.held_on:%d %b} at ₹{inr(h.rate_today, 0)}; target ₹{inr(h.target_rate, 0)}", "/stock/", h.review_on)

    for row in product_stock():
        if row["low"]:
            add("orange", "Stock", f"{row['product']} stock is low",
                f"{row['balance']} qtl left (alert below {row['product'].min_stock_qtl})", "/stock/")

    for r in Reminder.objects.filter(done=False, due_on__lte=soon):
        add("red" if r.due_on < today else "blue", "My reminders", r.title, r.notes, f"/reminders/{r.pk}/done/", r.due_on)

    order = {"red": 0, "orange": 1, "blue": 2}
    items.sort(key=lambda i: (order[i["level"]], i["when"] or today))
    return items


# ---------------------------------------------------------------------------
# Today's rate board
# ---------------------------------------------------------------------------
def rate_history(field):
    """{variety or product id: its newest rates, newest first (at most 8)}"""
    out = {}
    for r in DailyRate.objects.filter(date__lte=timezone.localdate(), **{f"{field}__isnull": False}):
        rows = out.setdefault(getattr(r, f"{field}_id"), [])
        if len(rows) < 8:
            rows.append(r)
    return out


def _spark(rates):
    """Points of a small 60x20 trend line, oldest to newest."""
    lo, hi = min(rates), max(rates)
    if len(rates) < 3 or lo == hi:
        return ""
    step = 56 / (len(rates) - 1)
    return " ".join(f"{2 + i * step:.1f},{17 - float((r - lo) / (hi - lo)) * 14:.1f}" for i, r in enumerate(rates))


def rate_board():
    today = timezone.localdate()
    groups, updated = [], None
    for field, model, title, te in (("variety", PaddyVariety, "We buy paddy at", "వడ్ల కొనుగోలు ధర"),
                                    ("product", Product, "We sell at", "అమ్మకం ధర")):
        history, rows = rate_history(field), []
        for item in model.objects.filter(active=True):
            if item.pk not in history:
                if field == "product" and item.kind == "BROKEN" and history:  # both broken types always have a place
                    rows.append({"name": item.name, "rate": None})
                continue
            new, *older = history[item.pk]
            change = new.rate - older[0].rate if older else None
            rows.append({"name": item.name, "rate": new.rate, "date": new.date, "is_today": new.date == today, "auto": new.source == "MARKET", "market_date": new.market_date,
                         "waiting": new.source == "MARKET" and new.market_date != today,
                         "change": change, "drop": -change if change is not None else None,
                         "spark": _spark([x.rate for x in reversed(history[item.pk])])})
            # An automatic rate counts as live only if the market itself reported today.
            if new.date == today and (new.source == "MANUAL" or new.market_date == today):
                updated = max(updated or new.updated_at, new.updated_at)
        if rows:
            groups.append({"title": title, "te": te, "rows": rows})
    from .market import key_for, market_board
    c = CompanyProfile.get()
    return {"groups": groups, "set_today": updated is not None, "updated": updated, "market": market_board(),
            "connected": bool(key_for(c)), "place": c.market_place,
            "checked": c.market_checked_at, "market_error": c.market_error}


def rates_set_today(field):
    return dict(DailyRate.objects.filter(date=timezone.localdate(), **{f"{field}__isnull": False})
                .values_list(f"{field}_id", "rate"))


# ---------------------------------------------------------------------------
# WhatsApp click-to-send (free: opens WhatsApp / WhatsApp Web with the text filled in)
# ---------------------------------------------------------------------------
def whatsapp_link(phone, text):
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    if len(digits) < 11:
        return None
    if settings.MILLDESK_DEMO:  # no number: WhatsApp asks who to send to, so nobody is messaged by mistake
        return f"https://wa.me/?text={quote(text)}"
    return f"https://wa.me/{digits}?text={quote(text)}"


def daily_report(day, c=None):
    """One day's work as a short WhatsApp message. Profit is left out, because clerks send it too."""
    c = c or CompanyProfile.get()
    lines = [f"*{c.name}*", f"Daily report: {day:%d %b %Y}"]

    def add(title, rows):
        if rows:
            lines.extend(["", f"*{title}*", *rows])

    def by_name(qs, name, field, divide=1):
        return [f"{n}: {r3(q / divide).normalize():f} qtl" for n, q in
                qs.values(name).annotate(q=Sum(field)).order_by(name).values_list(name, "q") if q]

    slips = PaddyPurchase.objects.filter(date=day)
    trucks, waiting = slips.count(), slips.filter(awaiting_tare=True).count()
    bought = slips.filter(source__in=PaddyPurchase.BOUGHT)
    add("Paddy received", trucks and [
        f"{trucks} truck{'' if trucks == 1 else 's'}, {r3(_sum(slips, 'final_weight_kg') / 100).normalize():f} qtl",
        *by_name(slips, "variety__name", "final_weight_kg", 100),
        *([f"Amount payable: ₹{inr(_sum(bought, 'net_payable'), 0)}"] if bought.exists() else []),
        *([f"{waiting} waiting for empty weight"] if waiting else [])])
    batches = MillingBatch.objects.filter(date=day)
    add("Milling", batches.exists() and [
        f"Paddy used: {r3(_sum(batches, 'paddy_qtl')).normalize():f} qtl",
        *by_name(MillingOutput.objects.filter(batch__date=day), "product__name", "qty_qtl")])
    sales = Sale.objects.filter(date=day)
    count = sales.count()
    add("Sales", count and [
        f"{count} invoice{'' if count == 1 else 's'}, ₹{inr(_sum(sales, 'grand_total'), 0)}",
        *by_name(SaleItem.objects.filter(sale__date=day), "product__name", "qty_qtl")])
    spent = _sum(Expense.objects.filter(date=day), "amount")
    wages = _sum(LabourPayment.objects.filter(date=day), "amount")
    money = [("Paid to farmers and traders", money_out(date=day)), ("Received from buyers", money_in(date=day)),
             ("Expenses", spent), ("Labour paid", wages)]
    add("Money", [f"{name}: ₹{inr(amount, 0)}" for name, amount in money if amount])
    if len(lines) == 2:
        lines.extend(["", "No entries on this day."])
    if day == timezone.localdate():  # stock and dues are only known as they stand now
        stock = [(str(r["variety"]), r["balance"]) for r in paddy_stock()] + [(r["product"].name, r["balance"]) for r in product_stock()]
        add("Stock now", [f"{name}: {q.normalize():f} qtl" for name, q in stock if q])
        add("Pending now", [f"To pay farmers and traders: ₹{inr(sum((b for _, b in farmer_dues()), D0), 0)}",
                            f"To collect from buyers: ₹{inr(sum((b for _, b in buyer_dues()), D0), 0)}"])
    return "\n".join(lines)


def daily_report_links(day):
    """The message, a link for each saved person, and one where WhatsApp asks who to send it to."""
    c = CompanyProfile.get()
    text = daily_report(day, c)
    return {"text": text, "anyone": f"https://wa.me/?text={quote(text)}", "demo": settings.MILLDESK_DEMO,
            "people": [{"name": name, "number": number, "link": whatsapp_link(number, text)} for name, number in c.report_people]}


def farmer_due_message(p, bal, c=None):
    c = c or CompanyProfile.get()
    if c.whatsapp_language == "te":
        return (f"నమస్కారం {p.farmer.name} గారు,\n{c.name} నుండి.\n"
                f"మీ వడ్లు {p.final_qtl} క్వింటాళ్లు ({p.variety}), స్లిప్ {p.number}, తేదీ {p.date:%d-%m-%Y}.\n"
                f"చెల్లించవలసిన మొత్తం ₹{inr(bal)} — {p.due_date:%d-%m-%Y} న మీ బ్యాంక్ ఖాతాలో జమ చేయబడుతుంది.\nధన్యవాదాలు.")
    return (f"Namaskaram {p.farmer.name} garu,\nFrom {c.name}.\n"
            f"Your paddy {p.final_qtl} qtl ({p.variety}), slip {p.number} dated {p.date:%d-%m-%Y}.\n"
            f"Amount ₹{inr(bal)} will be credited to your bank account on {p.due_date:%d-%m-%Y}.\nThank you.")


def farmer_paid_message(pay, c=None):
    c = c or CompanyProfile.get()
    p = pay.purchase
    ref = f" (Ref {pay.reference})" if pay.reference else ""
    if c.whatsapp_language == "te":
        return (f"నమస్కారం {p.farmer.name} గారు,\nస్లిప్ {p.number} కు ₹{inr(pay.amount)} {pay.date:%d-%m-%Y} న "
                f"{pay.get_mode_display()} ద్వారా చెల్లించాము{ref}.\nమిగిలిన బాకీ ₹{inr(p.balance)}.\n— {c.name}")
    return (f"Namaskaram {p.farmer.name} garu,\n₹{inr(pay.amount)} paid for slip {p.number} on {pay.date:%d-%m-%Y} "
            f"by {pay.get_mode_display()}{ref}.\nBalance ₹{inr(p.balance)}.\n— {c.name}")


def farmer_paid_many_message(farmer, made, data, c=None):
    c = c or CompanyProfile.get()
    total = sum((a for _, a in made), D0)
    ref = f" (Ref {data.get('reference')})" if data.get("reference") else ""
    mode = dict(FarmerPayment._meta.get_field("mode").choices).get(data.get("mode"), "")
    slips = ", ".join(p.number for p, _ in made)
    pending = sum((p.balance for p in PaddyPurchase.objects.filter(farmer=farmer, status__in=["DUE", "PART"])), D0)
    if c.whatsapp_language == "te":
        return (f"నమస్కారం {farmer.name} గారు,\nస్లిప్పులు {slips} కు మొత్తం ₹{inr(total)} {data['date']:%d-%m-%Y} న "
                f"{mode} ద్వారా చెల్లించాము{ref}.\nమిగిలిన బాకీ ₹{inr(pending)}.\n— {c.name}")
    return (f"Namaskaram {farmer.name} garu,\n₹{inr(total)} paid for slips {slips} on {data['date']:%d-%m-%Y} "
            f"by {mode}{ref}.\nBalance ₹{inr(pending)}.\n— {c.name}")


def buyer_due_message(s, bal, c=None):
    c = c or CompanyProfile.get()
    return (f"Dear {s.buyer.name},\nGentle reminder from {c.name}: invoice no. {s.number} dated {s.date:%d-%m-%Y} "
            f"has ₹{inr(bal)} pending (due {s.due_date:%d-%m-%Y}).\n"
            f"Bank: {c.bank_name}, A/c {c.bank_account}, {c.bank_branch_ifsc}.\nThank you.")


# ---------------------------------------------------------------------------
# Headline numbers (staff dashboard + owner app)
# ---------------------------------------------------------------------------
def headline():
    today = timezone.localdate()
    month_start = today.replace(day=1)
    fd = farmer_dues()
    bd = buyer_dues()
    stock = product_stock()
    advance_farmers, advance_buyers = advances_open()
    pnl = profit_and_loss(month_start, today)
    open_cmr = list(CMRAllotment.objects.filter(status="OPEN"))
    return {
        "today": today,
        "paddy_in_today_qtl": r3(_sum(PaddyPurchase.objects.filter(date=today), "final_weight_kg") / 100),
        "trucks_today": PaddyPurchase.objects.filter(date=today).count(),
        "sales_today": r2(_sum(Sale.objects.filter(date=today), "grand_total")),
        "sales_month": r2(_sum(Sale.objects.filter(date__gte=month_start), "grand_total")),
        "to_pay_total": r2(sum((b for _, b in fd), D0)),
        "to_pay_overdue": r2(sum((b for p, b in fd if p.is_overdue), D0)),
        "to_pay_count": len(fd),
        "advance_farmers": advance_farmers, "advance_buyers": advance_buyers,
        "to_collect_total": r2(sum((b for _, b in bd), D0)),
        "to_collect_overdue": r2(sum((b for s, b in bd if s.is_overdue), D0)),
        "to_collect_count": len(bd),
        "paddy_stock_qtl": r3(sum((r["balance"] for r in paddy_stock()), D0)),
        "rice_stock_qtl": r3(sum((r["balance"] for r in stock if r["product"].kind == "RICE"), D0)),
        "held_qtl": r3(sum((r["held"] for r in stock), D0)),
        "stock_value": stock_value(today),
        "profit_month": pnl["profit"],
        "income_month": pnl["total_income"],
        "cmr_due": r3(sum((a.rice_balance_qtl for a in open_cmr), D0)),
        "cmr_inspection": CMRDelivery.objects.filter(status__in=["SENT", "INSPECT"]).count(),
        "cmr_rejected": CMRDelivery.objects.filter(status="REJECTED", redeliveries__isnull=True).count(),
        "stock": stock,
        "stock_max": max((r["balance"] for r in stock), default=0) or 1,
    }
