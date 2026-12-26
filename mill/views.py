import csv
import mimetypes
import shutil
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone

from .utils import inr
from . import forms as f
from . import market
from . import models as m
from . import services as s
from .roles import manager_view, role_of, staff_view


def _creator(obj, request):
    if not obj.pk and hasattr(obj, "created_by_id"):
        obj.created_by = request.user
    return obj


def _month_range(request):
    today = timezone.localdate()
    try:
        start = date.fromisoformat(request.GET.get("from", ""))
    except ValueError:
        start = today.replace(day=1)
    try:
        end = date.fromisoformat(request.GET.get("to", ""))
    except ValueError:
        end = today
    return start, end


@login_required
def home(request):
    return redirect("owner_home" if role_of(request.user) == "Owner" else "dashboard")


@login_required
def protected_media(request, path):
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        raise Http404
    ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    return FileResponse(open(target, "rb"), content_type=ctype)


# ---------------------------------------------------------------------------
# Dashboard & reminders
# ---------------------------------------------------------------------------
@staff_view
def dashboard(request):
    market.refresh_if_due()
    h = s.headline()
    rem = s.reminders()
    return render(request, "mill/dashboard.html", {
        "h": h, "r": s.rate_board(), "reminders": rem[:8], "reminder_total": len(rem),
        "recent_in": m.PaddyPurchase.objects.select_related("farmer", "variety", "cmr_allotment")[:6],
        "recent_sales": m.Sale.objects.select_related("buyer")[:6],
        "waiting": m.PaddyPurchase.objects.filter(awaiting_tare=True).select_related("farmer", "variety"),
        "trend": s.monthly_trend(6) if role_of(request.user) == "Manager" else None,
    })


@login_required
def rates_board(request):
    """Just the rate board, for the dashboards to refresh themselves."""
    market.refresh_if_due()
    # Rendered without the request so this background call never uses up one-time messages.
    return HttpResponse(render_to_string("mill/_rates.html", {"r": s.rate_board(), "owner": "owner" in request.GET}))


@staff_view
def rates(request):
    today, errors, groups, changes = timezone.localdate(), [], [], []
    for field, model, title in (("variety", m.PaddyVariety, "Paddy: we buy at"), ("product", m.Product, "Products: we sell at")):
        typed = dict(m.DailyRate.objects.filter(date=today, source="MANUAL", **{f"{field}__isnull": False})
                     .values_list(f"{field}_id", "rate"))
        history, rows = s.rate_history(field), []
        for item in model.objects.filter(active=True):
            key = f"{field}-{item.pk}"
            last = next((x for x in history.get(item.pk, []) if x.date < today), None)
            auto = next((x for x in history.get(item.pk, []) if x.date == today and x.source == "MARKET"), None)
            value = f"{typed[item.pk].normalize():f}" if item.pk in typed else ""
            if request.method == "POST":
                value = request.POST.get(key, "").strip()
                try:
                    rate = Decimal(value.replace(",", "").replace("₹", "").strip()) if value else None
                    if rate is not None and not (rate.is_finite() and 0 < rate < 1000000):
                        raise InvalidOperation
                except InvalidOperation:
                    errors.append(f"Enter a correct rate for {item.name}.")
                else:
                    rate = None if rate is None else rate.quantize(Decimal("0.01"))
                    if rate != typed.get(item.pk):
                        changes.append(({"date": today, field: item}, rate))
            rows.append({"key": key, "name": item.name, "value": value, "last": f"{last.rate.normalize():f}" if last else "",
                         "last_date": last.date if last else None, "auto": auto,
                         "follows": field == "variety" and bool(item.market_names)})
        groups.append({"title": title, "rows": rows})
    if request.method == "POST" and not errors:
        with transaction.atomic():
            for which, rate in changes:
                if rate is None:
                    m.DailyRate.objects.filter(source="MANUAL", **which).delete()
                else:
                    m.DailyRate.objects.update_or_create(**which, defaults={"rate": rate, "source": "MANUAL", "market_date": None},
                                                         create_defaults={"rate": rate, "created_by": request.user})
            market.apply_rates()  # an emptied box goes back to the market rate
        messages.success(request, "Today's rates saved." if changes else "No rates were changed.")
        return redirect("dashboard")
    return render(request, "mill/rates.html", {"groups": groups, "errors": errors, "today": today,
                                               "r": s.rate_board(), "company": m.CompanyProfile.get()})


@staff_view
def rates_market(request):
    """The "Check Market Now" button."""
    if request.method == "POST":
        try:
            n = market.refresh()
            messages.success(request, f"Market checked: {n} paddy prices received from Telangana markets." if n else
                             "Market checked. No paddy prices have been published yet.")
        except market.MarketError as e:
            messages.error(request, str(e))
    return redirect("rates")


@staff_view
def reminders(request):
    items = s.reminders()
    groups = {}
    for i in items:
        groups.setdefault(i["group"], []).append(i)
    return render(request, "mill/reminders.html", {"groups": groups, "count": len(items),
                                                   "form": f.ReminderForm()})


@staff_view
def reminder_new(request):
    form = f.ReminderForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        _creator(form.save(commit=False), request).save()
        messages.success(request, "Reminder added.")
    return redirect("reminders")


@staff_view
def reminder_done(request, pk):
    r = get_object_or_404(m.Reminder, pk=pk)
    if request.method == "POST":
        r.done = True
        r.save()
        messages.success(request, f"Marked “{r.title}” as done.")
        return redirect("reminders")
    return render(request, "mill/confirm.html", {"title": "Mark reminder done?", "text": r.title,
                                                 "button": "Mark Done", "back": "/reminders/"})


# ---------------------------------------------------------------------------
# Farmers
# ---------------------------------------------------------------------------
def _advances_of(party):
    rows = list(party.advances.all())
    return {"advances": rows, "advance_left": sum((a.left for a in rows), Decimal(0))}


@staff_view
def farmer_detail(request, pk):
    farmer = get_object_or_404(m.Farmer, pk=pk)
    purchases = farmer.purchases.select_related("variety").prefetch_related("payments")
    payments = m.FarmerPayment.objects.filter(purchase__farmer=farmer).select_related("purchase", "from_account")
    totals = purchases.aggregate(kg=Sum("final_weight_kg"), amt=Sum("net_payable"))
    paid = payments.aggregate(s=Sum("amount"))["s"] or 0
    return render(request, "mill/farmer_detail.html", {
        "farmer": farmer, "purchases": purchases, "payments": payments[:50],
        "total_qtl": (totals["kg"] or 0) / 100, "total_amount": totals["amt"] or 0, "paid": paid,
        "balance": (totals["amt"] or 0) - paid, **_advances_of(farmer),
        "documents": m.Document.objects.filter(farmer=farmer),
    })


# ---------------------------------------------------------------------------
# Paddy purchases (inward)
# ---------------------------------------------------------------------------
def _advance_free(party, bill=None):
    """Advance that can be cut here: what this farmer (or buyer) still has, plus what this slip (or invoice) already used."""
    if not party:
        return Decimal(0)
    kind = "farmer" if isinstance(party, m.Farmer) else "buyer"
    mine = bill.advance_used if bill and type(bill).objects.filter(pk=bill.pk, **{kind: party}).exists() else Decimal(0)
    return _advances_of(party)["advance_left"] + mine


def _check_advance(form, party, most=None):
    """Nobody can cut more advance than was given. Cutting all of it is the same as leaving it automatic."""
    bill = form.instance
    if bill.advance_cut is None:
        return True
    free = _advance_free(party, bill)
    if bill.advance_cut > free:
        form.add_error("advance_cut", f"Only ₹{inr(free)} of advance is left. Type that or less.")
        return False
    if bill.advance_cut >= (free if most is None else min(free, most)):
        bill.advance_cut = None
    return True


def _check_amounts(form, pay_form):
    """Cuts can't be more than the paddy is worth, and nobody is paid more than the balance."""
    p = form.instance
    if not p.bought:
        return True
    if p.awaiting_tare:
        if pay_form:
            pay_form.add_error("amount", "Enter the empty weight first. To give money now, use Advances → Give advance.")
        return not pay_form
    p.calculate()
    if p.net_payable < 0:
        form.add_error(None, f"The cuts add up to ₹{inr(p.total_cuts)}, more than the paddy value ₹{inr(p.gross_amount)}. "
                             "Check cash cutting, hamali, lorry rent and other cuts.")
        return False
    if not _check_advance(form, p.farmer, p.net_payable - p.real_paid):
        return False
    if pay_form:
        cut = _advance_free(p.farmer, p) if p.advance_cut is None else p.advance_cut
        limit = max(p.net_payable - cut, Decimal(0))
        if pay_form.cleaned_data["amount"] > limit:
            pay_form.add_error("amount", f"Only ₹{inr(limit)} is left to pay on this slip after cuts and advance.")
            return False
    return True


@staff_view
def purchase_form(request, pk=None):
    obj = get_object_or_404(m.PaddyPurchase, pk=pk) if pk else None
    if obj and obj.payments.exclude(mode=m.ADV).exists() and role_of(request.user) != "Manager":
        messages.error(request, "Payments are recorded on this slip. Only a manager can change it now.")
        return redirect(obj)
    initial = {}
    if not obj and request.GET.get("farmer"):
        initial["farmer"] = request.GET["farmer"]
        if m.Farmer.objects.filter(pk=request.GET["farmer"] if request.GET["farmer"].isdigit() else 0, kind="TRADER").exists():
            initial["source"] = "TRADER"
    can_pay = not obj or obj.awaiting_tare
    form = f.PurchaseForm(request.POST or None, instance=obj, initial=initial)
    pay_form = f.PayNowForm() if can_pay else None
    ok = request.method == "POST" and form.is_valid()
    if request.method == "POST" and can_pay and request.POST.get("pay-amount", "").strip() \
            and request.POST.get("source") != "CMR":
        pay_form = f.PayNowForm(request.POST, farmer=form.cleaned_data.get("farmer"))
        ok = pay_form.is_valid() and ok
    paying = pay_form is not None and pay_form.is_bound
    if ok:
        ok = _check_amounts(form, pay_form if paying else None)
    if ok:
        with transaction.atomic():
            new_farmer = form.save_new_farmer(request.user)
            p = _creator(form.save(commit=False), request)
            p.save()
            if paying:
                pay = _creator(pay_form.save(commit=False), request)
                pay.purchase, pay.date = p, max(p.date, timezone.localdate()) if obj else p.date
                pay.save()
            if request.POST.get("add_hamali") and p.bags and not obj:
                gang = m.Labourer.objects.filter(active=True, pay_type="HAMALI").first()
                if gang:
                    m.LabourWork.objects.create(labourer=gang, work="UNLOAD", bags=p.bags, purchase=p, date=p.date,
                                                created_by=request.user)
        if new_farmer:
            messages.info(request, f"Added new {p.party.lower()} {new_farmer.name} ({new_farmer.code}). "
                                   "Add their bank details before the payment date.")
        if p.awaiting_tare:
            messages.success(request, f"Saved slip {p.number} with the loaded weight. After unloading, open it and "
                                      "enter the empty weight to finish the slip.")
            return redirect(p)
        text = f"Saved slip {p.number}: {p.final_qtl} qtl, ₹{inr(p.net_payable)} payable."
        if p.bought and p.paid_amount:
            text += (f" Advance cut ₹{inr(p.advance_used)}." if p.advance_used else "") + \
                    (f" Paid now ₹{inr(pay.amount)}." if paying else "") + f" Balance ₹{inr(p.balance)}."
        messages.success(request, text)
        if request.POST.get("print"):
            return redirect("purchase_slip", pk=p.pk)
        return redirect(p)
    c = m.CompanyProfile.get()
    fid = str(form["farmer"].value() or "")
    farmer = m.Farmer.objects.filter(pk=fid).first() if fid.isdigit() else None
    # Rates change every day: suggest today's rate, else the latest slip of each variety, else the usual rate.
    announced = s.rates_set_today("variety")
    latest = {}
    for vid, rate in (m.PaddyPurchase.objects.filter(source__in=m.PaddyPurchase.BOUGHT, rate_per_qtl__gt=0)
                      .order_by("-date", "-id").values_list("variety_id", "rate_per_qtl")[:500]):
        latest.setdefault(vid, rate)
    rates = {v.pk: str(announced.get(v.pk) or latest.get(v.pk) or v.usual_rate or "") for v in m.PaddyVariety.objects.all()}
    commissions = {b.pk: str(b.commission_per_qtl) for b in m.Broker.objects.all()}
    return render(request, "mill/purchase_form.html", {
        "form": form, "obj": obj, "company": c, "rates": rates, "commissions": commissions, "pay_form": pay_form,
        "advance": str(_advance_free(farmer, obj)),
        "has_gang": m.Labourer.objects.filter(active=True, pay_type="HAMALI").exists(),
    })


@staff_view
def purchase_detail(request, pk):
    p = get_object_or_404(m.PaddyPurchase.objects.select_related("farmer", "variety", "broker", "cmr_allotment"), pk=pk)
    wa = None
    if p.farmer and p.bought and p.balance > 0:
        wa = s.whatsapp_link(p.farmer.phone, s.farmer_due_message(p, p.balance))
    return render(request, "mill/purchase_detail.html", {
        "p": p, "payments": p.payments.select_related("from_account"), "whatsapp": wa,
        "advance_left": _advances_of(p.farmer)["advance_left"] if p.farmer else 0,
        "labour": p.labourwork_set.select_related("labourer"),
    })


@staff_view
def purchase_slip(request, pk):
    p = get_object_or_404(m.PaddyPurchase.objects.select_related("farmer", "variety", "broker"), pk=pk)
    if p.awaiting_tare:
        messages.error(request, "Enter the empty weight first. The slip prints once the final weight is known.")
        return redirect("purchases_edit", pk=p.pk)
    return render(request, "mill/print_purchase.html", {"p": p, "payments": p.payments.select_related("from_account").order_by("date", "id"),
                                                               "advance_left": _advances_of(p.farmer)["advance_left"] if p.farmer else 0,
                                                               "copies": [f"{p.party} copy", "Office copy"]})


@staff_view
def purchase_pay(request, pk):
    p = get_object_or_404(m.PaddyPurchase, pk=pk, source__in=m.PaddyPurchase.BOUGHT)
    if p.awaiting_tare:
        messages.error(request, "This truck's empty weight is not entered yet, so the amount is not final.")
        return redirect(p)
    if not p.farmer.bank_ready and request.method == "GET":
        messages.warning(request, f"{p.farmer.name} has no bank details. Add them on the farmer's page for NEFT, "
                                  "or record a cash/cheque payment.")
    if p.balance <= 0:
        messages.info(request, "This slip is already fully paid.")
        return redirect(p)
    form = f.FarmerPaymentForm(request.POST or None, purchase=p)
    if request.method == "POST" and form.is_valid():
        pay = _creator(form.save(commit=False), request)
        pay.purchase = p
        pay.save()
        link = s.whatsapp_link(p.farmer.phone, s.farmer_paid_message(pay))
        messages.success(request, f"Recorded ₹{inr(pay.amount)} paid to {p.farmer.name}.")
        if link:
            request.session["whatsapp_after"] = link
        return redirect(p)
    return render(request, "mill/form.html", {
        "form": form, "title": f"Pay {p.farmer.name}", "back": p.get_absolute_url(),
        "intro": f"Slip {p.number} · ₹{inr(p.net_payable)} payable · ₹{inr(p.balance)} pending",
        "bank": p.farmer,
    })


def _group_by_farmer(rows):
    groups = {}
    for p, bal in rows:
        g = groups.setdefault(p.farmer_id, {"farmer": p.farmer, "slips": [], "total": Decimal(0), "oldest": p.due_date})
        g["slips"].append((p, bal))
        g["total"] += bal
        g["oldest"] = min(g["oldest"], p.due_date)
    return sorted(groups.values(), key=lambda g: (g["oldest"], g["farmer"].name))


@staff_view
def payment_run(request):
    """Everything due to farmers up to a date, one line per farmer (one transfer each), ready for the bank."""
    try:
        upto = date.fromisoformat(request.GET.get("upto", ""))
    except ValueError:
        upto = timezone.localdate()
    rows = [(p, bal) for p, bal in s.farmer_dues() if p.due_date and p.due_date <= upto]
    groups = _group_by_farmer(rows)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="farmer-payments-{upto:%Y%m%d}.csv"'
        resp.write("﻿")
        w = csv.writer(resp)
        w.writerow(["Farmer code", "Farmer", "Account holder", "Account no", "IFSC", "Bank", "Amount", "Narration", "Phone"])
        for g in groups:
            fm = g["farmer"]
            w.writerow([fm.code, fm.name, fm.account_holder or fm.name, fm.account_no, fm.ifsc, fm.bank_name,
                        f"{g['total']:.2f}", "Paddy " + " ".join(p.number for p, _ in g["slips"]), fm.phone])
        return resp
    return render(request, "mill/payment_run.html", {
        "groups": groups, "upto": upto, "total": sum((g["total"] for g in groups), Decimal(0)),
        "slip_count": len(rows), "today_str": f"{timezone.localdate():%Y%m%d}", "missing_bank": [g for g in groups if not g["farmer"].bank_ready],
    })


@staff_view
def farmer_pay(request, pk):
    """One payment (one UTR) for several slips of the same farmer, applied to the oldest slip first."""
    farmer = get_object_or_404(m.Farmer, pk=pk)
    dues = [(p, bal) for p, bal in s.farmer_dues() if p.farmer_id == farmer.pk]
    if not dues:
        messages.info(request, f"Nothing is pending for {farmer.name}.")
        return redirect(farmer)
    today = timezone.localdate()
    try:
        upto = date.fromisoformat(request.GET.get("upto", ""))
    except ValueError:
        upto = today
    ticked = set(request.POST.getlist("slip")) if request.method == "POST" else         {str(p.pk) for p, _ in dues if p.due_date and p.due_date <= upto} or {str(p.pk) for p, _ in dues}
    chosen = [(p, bal) for p, bal in dues if str(p.pk) in ticked]
    chosen_total = sum((b for _, b in chosen), Decimal(0))
    form = f.FarmerPaymentForm(request.POST or None, farmer=farmer, initial={"amount": chosen_total})
    if request.method == "POST" and form.is_valid():
        amount = form.cleaned_data["amount"]
        if not chosen:
            form.add_error(None, "Tick at least one slip.")
        elif amount > chosen_total + Decimal("0.01"):
            form.add_error("amount", f"The ticked slips add up to ₹{inr(chosen_total)}. Pay that or less.")
        else:
            left, made = amount, []
            with transaction.atomic():
                for p, bal in chosen:  # oldest due first
                    if left <= 0:
                        break
                    part = min(bal, left)
                    pay = _creator(form.save(commit=False), request)
                    pay.pk, pay.purchase, pay.amount = None, p, part
                    pay.save()
                    made.append((p, part))
                    left -= part
            slips = ", ".join(p.number for p, _ in made)
            messages.success(request, f"Recorded ₹{inr(amount)} paid to {farmer.name} for {slips}.")
            link = s.whatsapp_link(farmer.phone, s.farmer_paid_many_message(farmer, made, form.cleaned_data))
            if link:
                request.session["whatsapp_after"] = link
            return redirect(farmer)
    return render(request, "mill/farmer_pay.html", {
        "farmer": farmer, "dues": dues, "ticked": ticked, "form": form, "chosen_total": chosen_total,
        "all_total": sum((b for _, b in dues), Decimal(0)),
    })


@staff_view
def advance_new(request, kind):
    """Give an advance to a farmer, or take one from a buyer."""
    form_cls, model = (f.FarmerAdvanceForm, m.Farmer) if kind == "farmer" else (f.BuyerAdvanceForm, m.Buyer)
    form = form_cls(request.POST or None, initial={kind: request.GET.get(kind)})
    if request.method == "POST" and form.is_valid():
        a = _creator(form.save(commit=False), request)
        a.save()
        party = getattr(a, kind)
        text = f"Saved advance of ₹{inr(a.amount)} {'to' if kind == 'farmer' else 'from'} {party.name}."
        if a.used:
            text += f" ₹{inr(a.used)} was adjusted against pending {'slips' if kind == 'farmer' else 'invoices'}."
        if a.left:
            text += f" ₹{inr(a.left)} will be cut from the next {'slip' if kind == 'farmer' else 'invoice'}."
        messages.success(request, text)
        return redirect(party)
    return render(request, "mill/form.html", {
        "form": form, "title": "Give advance to farmer" if kind == "farmer" else "Take advance from buyer",
        "back": "/advances/" if kind == "farmer" else "/buyer-advances/",
        "intro": "It is cut from their slips by itself, the pending ones first." if kind == "farmer"
        else "It is cut from their invoices by itself, the pending ones first."})


# ---------------------------------------------------------------------------
# Sales
# ---------------------------------------------------------------------------
@staff_view
def sales_report(request):
    start, end = _month_range(request)
    r = s.sales_report(start, end)
    if request.GET.get("export") == "csv":
        from .crud import csv_text
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="sales-report-{start:%Y%m%d}-{end:%Y%m%d}.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp)
        w.writerow(["Invoice", "Date", "Buyer", "GSTIN", "Quintals", "Taxable", "GST", "Total", "Received", "Pending"])
        for x in r["invoices"]:
            w.writerow([x.number, f"{x.date:%d-%m-%Y}", csv_text(x.buyer.name), csv_text(x.buyer.gstin), x.qtl, x.taxable_total,
                        x.tax_total, x.grand_total, x.received, x.balance])
        return resp
    today = timezone.localdate()
    month = today.replace(day=1)
    last_end = month - timedelta(days=1)
    fy = date(today.year if today.month >= 4 else today.year - 1, 4, 1)
    presets = [{"label": label, "from": a, "to": b, "on": (a, b) == (start, end)} for label, a, b in (
        ("Today", today, today), ("This month", month, today), ("Last month", last_end.replace(day=1), last_end),
        ("This year", fy, today))]
    return render(request, "mill/sales_report.html", {"r": r, "start": start, "end": end, "presets": presets})


@staff_view
def sale_form(request, pk=None):
    obj = get_object_or_404(m.Sale, pk=pk) if pk else None
    if obj and obj.receipts.exclude(mode=m.ADV).exists() and role_of(request.user) != "Manager":
        messages.error(request, "Payment is recorded on this invoice. Only a manager can change it now.")
        return redirect(obj)
    initial = {"buyer": request.GET.get("buyer")} if not obj and request.GET.get("buyer") else {}
    form = f.SaleForm(request.POST or None, instance=obj, initial=initial)
    formset = f.SaleItemFormSet(request.POST or None, instance=obj or m.Sale(), prefix="items")
    if request.method == "POST" and form.is_valid() and formset.is_valid() \
            and _check_advance(form, form.cleaned_data.get("buyer")):
        with transaction.atomic():
            new_buyer = form.save_new_buyer(request.user)
            sale = _creator(form.save(commit=False), request)
            sale.save()
            formset.instance = sale
            formset.save()
            sale.recalc()
            bags = sum(i.bags or 0 for i in sale.items.all())
            if request.POST.get("add_hamali") and bags and not obj:
                gang = m.Labourer.objects.filter(active=True, pay_type="HAMALI").first()
                if gang:
                    m.LabourWork.objects.create(labourer=gang, work="LOAD", bags=bags, sale=sale, date=sale.date,
                                                created_by=request.user)
        messages.success(request, f"Saved invoice {sale.number} for ₹{inr(sale.grand_total)}."
                         + (f" Advance cut ₹{inr(sale.advance_used)}. Balance ₹{inr(sale.balance)}." if sale.advance_used else ""))
        if new_buyer:
            messages.info(request, f"Added new buyer {new_buyer.name}. Complete their address on the buyer page "
                                   "so it prints on the next invoice.")
        if sale.needs_eway:
            messages.warning(request, "Value is above ₹50,000 — generate the e-Way Bill on ewaybillgst.gov.in "
                                      "and enter its number on this invoice.")
        return redirect("sale_print" if request.POST.get("print") else "sale_detail", pk=sale.pk)
    latest = {}
    for pid, rate in m.SaleItem.objects.order_by("-sale__date", "-id").values_list("product_id", "rate_per_qtl")[:500]:
        latest.setdefault(pid, rate)
    bid = str(form["buyer"].value() or "")
    buyer = m.Buyer.objects.filter(pk=bid).first() if bid.isdigit() else None
    announced = s.rates_set_today("product")
    products = {p.pk: {"rate": str(announced.get(p.pk) or latest.get(p.pk) or p.usual_rate or ""), "gst": str(p.gst_rate),
                       "stock": str(s.product_balance(p, exclude_sale=obj))}
                for p in m.Product.objects.filter(active=True)}
    return render(request, "mill/sale_form.html", {"form": form, "formset": formset, "obj": obj, "products": products,
                                                   "advance": str(_advance_free(buyer, obj)),
                                                   "has_gang": m.Labourer.objects.filter(active=True, pay_type="HAMALI").exists()})


@staff_view
def sale_detail(request, pk):
    sale = get_object_or_404(m.Sale.objects.select_related("buyer"), pk=pk)
    wa = None
    if sale.balance > 0 and sale.buyer.phone:
        wa = s.whatsapp_link(sale.buyer.phone, s.buyer_due_message(sale, sale.balance))
    return render(request, "mill/sale_detail.html", {
        "sale": sale, "items": sale.items.select_related("product"), "receipts": sale.receipts.select_related("to_account"), "whatsapp": wa,
    })


@staff_view
def sale_print(request, pk):
    sale = get_object_or_404(m.Sale.objects.select_related("buyer"), pk=pk)
    items = list(sale.items.select_related("product"))
    hsn = {}
    for i in items:
        row = hsn.setdefault(i.hsn, {"taxable": Decimal(0), "rate": i.gst_rate, "tax": Decimal(0)})
        row["taxable"] += i.amount
        row["tax"] += i.tax_amount
    blank_rows = range(max(0, 8 - len(items)))
    return render(request, "mill/print_invoice.html", {"sale": sale, "items": items, "hsn": hsn,
                                                       "blank_rows": blank_rows})


@staff_view
def sale_receive(request, pk):
    sale = get_object_or_404(m.Sale, pk=pk)
    if sale.balance <= 0:
        messages.info(request, "This invoice is already fully paid.")
        return redirect(sale)
    form = f.BuyerReceiptForm(request.POST or None, sale=sale)
    if request.method == "POST" and form.is_valid():
        r = _creator(form.save(commit=False), request)
        r.sale = sale
        r.save()
        messages.success(request, f"Recorded ₹{inr(r.amount)} received from {sale.buyer.name}.")
        return redirect(sale)
    return render(request, "mill/form.html", {
        "form": form, "title": f"Receive payment · Invoice {sale.number}", "back": sale.get_absolute_url(),
        "intro": f"{sale.buyer.name} · ₹{inr(sale.grand_total)} billed · ₹{inr(sale.balance)} pending",
    })


@staff_view
def buyer_detail(request, pk):
    buyer = get_object_or_404(m.Buyer, pk=pk)
    sales = buyer.sales.all()
    billed = sales.aggregate(s=Sum("grand_total"))["s"] or 0
    received = m.BuyerReceipt.objects.filter(sale__buyer=buyer).aggregate(s=Sum("amount"))["s"] or 0
    return render(request, "mill/buyer_detail.html", {
        "buyer": buyer, "sales": sales[:100], "billed": billed, "received": received,
        "balance": billed - received + buyer.opening_balance, **_advances_of(buyer),
        "receipts": m.BuyerReceipt.objects.filter(sale__buyer=buyer).select_related("sale")[:50],
    })


# ---------------------------------------------------------------------------
# Milling
# ---------------------------------------------------------------------------
@staff_view
def batch_form(request, pk=None):
    obj = get_object_or_404(m.MillingBatch, pk=pk) if pk else None
    form = f.MillingBatchForm(request.POST or None, instance=obj)
    formset = f.MillingOutputFormSet(request.POST or None, instance=obj or m.MillingBatch(), prefix="out")
    if not obj and request.method != "POST":
        # Start a new batch with one row per by-product kind: rice, broken, bran, husk, rejection.
        defaults, seen = [], set()
        rank = {"RICE": 0, "BROKEN": 1, "BRAN": 2, "HUSK": 3, "REJECT": 4}
        for p in sorted(m.Product.objects.filter(active=True).exclude(kind="OTHER"), key=lambda p: (rank[p.kind], p.name)):
            if p.kind not in seen or p.kind == "BROKEN":  # Sortex and normal broken are weighed separately
                seen.add(p.kind)
                defaults.append(p.pk)
        from django.forms import inlineformset_factory
        FS = inlineformset_factory(m.MillingBatch, m.MillingOutput, form=f.MillingOutputForm,
                                   formset=f.BaseOutputFormSet, extra=max(len(defaults), 1), can_delete=True)
        formset = FS(instance=m.MillingBatch(), prefix="out", initial=[{"product": pk_} for pk_ in defaults])
    if request.method == "POST":
        ok = form.is_valid()
        formset.paddy_qtl = form.cleaned_data.get("paddy_qtl") if ok else None
        if ok and formset.is_valid():
            with transaction.atomic():
                b = _creator(form.save(commit=False), request)
                b.save()
                formset.instance = b
                formset.save()
            messages.success(request, f"Saved batch {b.number}: outturn {b.outturn_pct}%.")
            if b.below_standard:
                messages.warning(request, f"Rice outturn {b.outturn_pct}% is below the {b.standard_pct}% standard.")
            return redirect(b)
    stock = {v.pk: str(s.variety_balance(v, exclude_batch=obj)) for v in m.PaddyVariety.objects.all()}
    kinds = {p.pk: p.kind for p in m.Product.objects.all()}
    return render(request, "mill/batch_form.html", {"form": form, "formset": formset, "obj": obj,
                                                    "stock": stock, "kinds": kinds, "company": m.CompanyProfile.get()})


@staff_view
def batch_detail(request, pk):
    b = get_object_or_404(m.MillingBatch.objects.select_related("variety", "cmr_allotment"), pk=pk)
    return render(request, "mill/batch_detail.html", {"b": b, "outputs": b.outputs.select_related("product")})


# ---------------------------------------------------------------------------
# Govt CMR
# ---------------------------------------------------------------------------
@staff_view
def cmr_detail(request, pk):
    a = get_object_or_404(m.CMRAllotment, pk=pk)
    return render(request, "mill/cmr_detail.html", {
        "a": a, "deliveries": a.deliveries.select_related("product", "redelivery_of"),
        "purchases": a.purchases.select_related("variety")[:100], "batches": a.batches.prefetch_related("outputs__product")[:100],
    })


@staff_view
def delivery_form(request, allotment_pk=None, pk=None):
    obj = get_object_or_404(m.CMRDelivery, pk=pk) if pk else None
    allotment = obj.allotment if obj else get_object_or_404(m.CMRAllotment, pk=allotment_pk)
    initial = {}
    if not obj and request.GET.get("redeliver"):
        old = get_object_or_404(m.CMRDelivery, pk=request.GET["redeliver"])
        initial = {"redelivery_of": old.pk, "product": old.product_id, "qty_qtl": old.qty_qtl,
                   "bags": old.bags, "depot": old.depot}
    form = f.CMRDeliveryForm(request.POST or None, instance=obj, allotment=allotment, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = _creator(form.save(commit=False), request)
        d.allotment = allotment
        d.save()
        messages.success(request, f"Saved lot {d.lot_no}: {d.get_status_display()}.")
        return redirect(allotment)
    return render(request, "mill/delivery_form.html", {"form": form, "obj": obj, "a": allotment})


# ---------------------------------------------------------------------------
# Stock
# ---------------------------------------------------------------------------
@staff_view
def stock(request):
    return render(request, "mill/stock.html", {
        "paddy": s.paddy_stock(), "products": s.product_stock(),
        "holds": m.StockHold.objects.filter(released_on__isnull=True).select_related("product"),
        "released": m.StockHold.objects.filter(released_on__isnull=False).select_related("product")[:20],
        "adjustments": m.StockAdjustment.objects.select_related("variety", "product")[:20],
    })


@staff_view
def hold_new(request):
    form = f.StockHoldForm(request.POST or None, initial={"product": request.GET.get("product")})
    if request.method == "POST" and form.is_valid():
        h = _creator(form.save(commit=False), request)
        h.save()
        messages.success(request, f"Holding {h.qty_qtl} qtl of {h.product}.")
        return redirect("stock")
    return render(request, "mill/form.html", {"form": form, "title": "Hold stock for a better price", "back": "/stock/",
                                              "intro": "Held stock is kept aside: it still counts in stock but is "
                                                       "shown as not available for sale."})


@staff_view
def hold_release(request, pk):
    h = get_object_or_404(m.StockHold, pk=pk, released_on__isnull=True)
    form = f.StockReleaseForm(request.POST or None, instance=h, initial={"released_on": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Released {h.qty_qtl} qtl of {h.product} for sale.")
        return redirect("stock")
    return render(request, "mill/form.html", {"form": form, "title": f"Release held {h.product}", "back": "/stock/",
                                              "intro": f"{h.qty_qtl} qtl held since {h.held_on:%d %b %Y}"})


@staff_view
def adjust_new(request):
    form = f.StockAdjustmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        _creator(form.save(commit=False), request).save()
        messages.success(request, "Stock adjusted.")
        return redirect("stock")
    return render(request, "mill/form.html", {"form": form, "title": "Adjust stock", "back": "/stock/",
                                              "intro": "Use for opening stock when you start, and for physical "
                                                       "count corrections, damage or shortage."})


# ---------------------------------------------------------------------------
# Labour
# ---------------------------------------------------------------------------
@staff_view
def labour(request):
    labourers = m.Labourer.objects.filter(active=True)
    week = timezone.localdate() - timedelta(days=6)
    return render(request, "mill/labour.html", {
        "labourers": labourers,
        "works": m.LabourWork.objects.select_related("labourer", "purchase", "sale")[:40],
        "week_total": m.LabourWork.objects.filter(date__gte=week).aggregate(s=Sum("amount"))["s"] or 0,
        "week_bags": m.LabourWork.objects.filter(date__gte=week).aggregate(s=Sum("bags"))["s"] or 0,
        "owed": sum((l.balance for l in labourers), Decimal(0)),
    })


@staff_view
def labourer_detail(request, pk):
    lab = get_object_or_404(m.Labourer, pk=pk)
    return render(request, "mill/labourer_detail.html", {
        "lab": lab, "works": lab.works.select_related("purchase", "sale")[:100], "payments": lab.payments.all()[:100],
    })


def _simple_form(request, form_cls, title, back, initial=None, intro=""):
    form = form_cls(request.POST or None, request.FILES or None, initial=initial or {})
    if request.method == "POST" and form.is_valid():
        o = _creator(form.save(commit=False), request)
        o.save()
        messages.success(request, f"Saved “{o}”.")
        nxt = request.GET.get("next")
        return redirect(nxt if nxt and nxt.startswith("/") else back)
    return render(request, "mill/form.html", {"form": form, "title": title, "back": back, "intro": intro})


@staff_view
def work_new(request):
    return _simple_form(request, f.LabourWorkForm, "Record labour work", "/labour/",
                        {"labourer": request.GET.get("labourer")},
                        "Hamali workers are paid per bag; daily-wage workers per day.")


@staff_view
def labour_pay(request):
    return _simple_form(request, f.LabourPaymentForm, "Pay labour", "/labour/", {"labourer": request.GET.get("labourer")})


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------
@staff_view
def maintenance(request):
    return render(request, "mill/maintenance.html", {
        "machines": m.Machine.objects.filter(active=True).prefetch_related("logs"),
        "logs": m.MaintenanceLog.objects.select_related("machine")[:40],
        "today": timezone.localdate(),
    })


@staff_view
def maintenance_new(request):
    return _simple_form(request, f.MaintenanceForm, "Record service or repair", "/maintenance/",
                        {"machine": request.GET.get("machine")})


# ---------------------------------------------------------------------------
# Reports (manager)
# ---------------------------------------------------------------------------
@manager_view
def reports(request):
    start, end = _month_range(request)
    pnl = s.profit_and_loss(start, end)
    batches = (m.MillingBatch.objects.filter(date__range=(start, end)).select_related("variety")
               .prefetch_related("outputs__product"))
    by_variety = {}
    broken_types = [p.name.replace("Broken Rice - ", "") for p in m.Product.objects.filter(kind="BROKEN", active=True)]
    for b in batches:
        row = by_variety.setdefault(b.variety.name, {"paddy": Decimal(0), "rice": Decimal(0), "broken": Decimal(0),
                                                     "bran": Decimal(0), "husk": Decimal(0), "batches": 0,
                                                     "types": dict.fromkeys(broken_types, Decimal(0))})
        row["paddy"] += b.paddy_qtl
        row["batches"] += 1
        for k in ("RICE", "BROKEN", "BRAN", "HUSK"):
            row[k.lower()] += b.kind_qtl(k)
        for o in b.outputs.all():
            if o.product.kind == "BROKEN":
                name = o.product.name.replace("Broken Rice - ", "")
                row["types"][name] = row["types"].get(name, Decimal(0)) + o.qty_qtl
    for row in by_variety.values():
        p = row["paddy"] or 1
        row.update({k + "_pct": round(row[k] / p * 100, 2) for k in ("rice", "broken", "bran", "husk")})
        row["types"] = [(name, round(q / p * 100, 2)) for name, q in row["types"].items()]
    return render(request, "mill/reports.html", {
        "pnl": pnl, "start": start, "end": end, "by_variety": by_variety,
        "trend": s.monthly_trend(12),
        "purchase_qtl": (m.PaddyPurchase.objects.filter(date__range=(start, end)).aggregate(s=Sum("final_weight_kg"))["s"] or 0) / 100,
        "sale_qtl": m.SaleItem.objects.filter(sale__date__range=(start, end)).aggregate(s=Sum("qty_qtl"))["s"] or 0,
    })


@staff_view
def daybook(request):
    try:
        day = date.fromisoformat(request.GET.get("day", ""))
    except ValueError:
        day = timezone.localdate()
    return render(request, "mill/daybook.html", {
        "day": day, "prev": day - timedelta(days=1), "next": day + timedelta(days=1), "report": s.daily_report_links(day),
        "purchases": m.PaddyPurchase.objects.filter(date=day).select_related("farmer", "variety", "cmr_allotment"),
        "payments": m.FarmerPayment.objects.filter(date=day).exclude(mode=m.ADV).select_related("purchase__farmer", "from_account"),
        "advances": m.FarmerAdvance.objects.filter(date=day).select_related("farmer", "from_account"),
        "buyer_advances": m.BuyerAdvance.objects.filter(date=day).select_related("buyer", "to_account"),
        "lorries": m.PaddyPurchase.objects.filter(date=day, lorry_rent__gt=0).select_related("farmer"),
        "lorry_total": m.PaddyPurchase.objects.filter(date=day).aggregate(s=Sum("lorry_rent"))["s"] or 0,
        "sales": m.Sale.objects.filter(date=day).select_related("buyer"),
        "receipts": m.BuyerReceipt.objects.filter(date=day).exclude(mode=m.ADV).select_related("sale__buyer"),
        "batches": m.MillingBatch.objects.filter(date=day).select_related("variety").prefetch_related("outputs__product"),
        "expenses": m.Expense.objects.filter(date=day),
        "labour": m.LabourWork.objects.filter(date=day).select_related("labourer"),
        "deliveries": m.CMRDelivery.objects.filter(sent_on=day),
        "cash_out": s.money_out(date=day, mode="CASH")
        + (m.Expense.objects.filter(date=day, mode="CASH").aggregate(s=Sum("amount"))["s"] or 0)
        + (m.LabourPayment.objects.filter(date=day, mode="CASH").aggregate(s=Sum("amount"))["s"] or 0),
        "cash_in": s.money_in(date=day, mode="CASH"),
    })


# ---------------------------------------------------------------------------
# Settings, users, backup (manager)
# ---------------------------------------------------------------------------
@manager_view
def settings_view(request):
    c = m.CompanyProfile.get()
    form = f.CompanyForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Settings saved.")
        if "backup_folder" in form.changed_data:
            m.CompanyProfile.objects.filter(pk=c.pk).update(backup_copied_at=None, backup_error="")
            if form.cleaned_data["backup_folder"]:
                _backup(request)
        return redirect("settings")
    backups = sorted((settings.BASE_DIR / "backups").glob("*.sqlite3"), reverse=True)[:10] \
        if (settings.BASE_DIR / "backups").exists() else []
    return render(request, "mill/settings.html", {
        "form": form, "users": User.objects.order_by("-is_active", "first_name"),
        "backups": [{"name": b.name, "size": b.stat().st_size // 1024} for b in backups],
        "role_of": {u.pk: role_of(u) for u in User.objects.all()},
        "version": settings.VERSION,
    })


@manager_view
def user_form(request, pk=None):
    user = get_object_or_404(User, pk=pk) if pk else None
    initial = {}
    if user:
        initial = {"first_name": user.first_name, "username": user.username, "role": role_of(user),
                   "is_active": user.is_active}
    form = f.UserForm(request.POST or None, user=user, initial=initial)
    if request.method == "POST" and form.is_valid():
        if user == request.user and form.cleaned_data["role"] != "Manager":
            messages.error(request, "You can't remove your own manager access.")
        else:
            u = form.save()
            messages.success(request, f"Saved login for {u.first_name}.")
            return redirect("settings")
    return render(request, "mill/form.html", {"form": form, "title": "Edit login" if user else "Add a login",
                                              "back": "/settings/"})


def _backup(request):
    from . import backups
    error = backups.copy_second(backups.make())
    if error:
        messages.error(request, f"Backup saved on this PC, but the second copy failed: {error}")
    elif error is None:
        messages.success(request, "Backup saved on this PC. Choose a folder for a second copy to be safe if this PC fails.")
    else:
        messages.success(request, "Backup saved on this PC and in the second folder.")


@manager_view
def backup_now(request):
    if request.method != "POST":
        return redirect("settings")
    _backup(request)
    return redirect("settings")


@manager_view
def backup_download(request, name):
    path = (settings.BASE_DIR / "backups" / name).resolve()
    if path.parent != (settings.BASE_DIR / "backups").resolve() or not path.is_file():
        raise Http404
    return FileResponse(open(path, "rb"), as_attachment=True, filename=name)


@staff_view
def lookup(request, kind):
    from .lookup import KINDS
    if kind not in KINDS:
        raise Http404
    return JsonResponse({"results": KINDS[kind][1](request.GET.get("q", ""))})


@staff_view
def suggest(request, kind):
    from .lookup import SUGGEST, suggest as words
    if kind not in SUGGEST:
        raise Http404
    farmer = request.GET.get("farmer", "")
    return JsonResponse({"results": words(kind, request.GET.get("q", ""), farmer if farmer.isdecimal() else None)})


@staff_view
def search(request):
    """One box to find anything: a farmer by name or phone, a slip, an invoice, a truck number."""
    from django.db.models import Q
    from .lookup import plain, search_buyers, search_farmers
    q = request.GET.get("q", "").strip()
    res = {"farmers": [], "buyers": [], "purchases": [], "sales": [], "lots": []}
    if q:
        res["farmers"] = search_farmers(q, 10)
        res["buyers"] = search_buyers(q, 10)
        flat = plain(q) or q
        pq = Q(number__iexact=q) | Q(vehicle_no__icontains=flat) | Q(weighbridge_slip__iexact=q)
        if q.isdigit():
            pq |= Q(number__iexact=f"PI-{int(q):05d}")
        res["purchases"] = list(m.PaddyPurchase.objects.filter(pq).select_related("farmer", "variety")[:15])
        sq = Q(vehicle_no__icontains=flat) | Q(eway_bill_no=q)
        if q.isdigit():
            sq |= Q(number=int(q))
        res["sales"] = list(m.Sale.objects.filter(sq).select_related("buyer")[:15])
        res["lots"] = list(m.CMRDelivery.objects.filter(Q(lot_no__iexact=q) | Q(ack_no__icontains=q) |
                                                        Q(vehicle_no__icontains=flat)).select_related("allotment")[:10])
        hits = [("farmer", x) for x in res["farmers"]] + [("buyer", x) for x in res["buyers"]] + \
               [("p", x) for x in res["purchases"]] + [("s", x) for x in res["sales"]] + [("l", x) for x in res["lots"]]
        if len(hits) == 1:  # only one thing matches: open it straight away
            kind, x = hits[0]
            return redirect({"farmer": lambda: f"/farmers/{x['id']}/", "buyer": lambda: f"/buyers/{x['id']}/",
                             "p": x.get_absolute_url if kind == "p" else None, "s": lambda: f"/sales/{x.pk}/",
                             "l": lambda: f"/cmr/{x.allotment_id}/"}[kind]())
    total = sum(len(v) for v in res.values())
    return render(request, "mill/search.html", {"q": q, "total": total, **res})
