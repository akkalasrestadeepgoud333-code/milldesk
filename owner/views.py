"""Owner app: a calm, read-only, phone-first summary. No forms, no jargon, Telugu + English labels."""
from datetime import timedelta

from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from mill import market
from mill import models as m
from mill import services as s
from mill.roles import owner_view


@owner_view
def home(request):
    market.refresh_if_due()
    h = s.headline()
    alerts = [r for r in s.reminders() if r["level"] == "red"][:6]
    return render(request, "owner/home.html", {"h": h, "r": s.rate_board(), "alerts": alerts, "tab": "home",
                                                "trend": s.monthly_trend(6)})


@owner_view
def money(request):
    fd, bd = s.farmer_dues(), s.buyer_dues()
    today = timezone.localdate()
    week = today + timedelta(days=7)
    return render(request, "owner/money.html", {
        "tab": "money",
        "pay_overdue": [(p, b) for p, b in fd if p.is_overdue],
        "pay_week": [(p, b) for p, b in fd if not p.is_overdue and p.due_date and p.due_date <= week],
        "pay_later": sum((b for p, b in fd if p.due_date and p.due_date > week), 0),
        "collect": bd[:30],
        "to_pay": sum((b for _, b in fd), 0), "to_collect": sum((b for _, b in bd), 0),
        "paid_month": m.FarmerPayment.objects.filter(date__gte=today.replace(day=1)).aggregate(x=Sum("amount"))["x"] or 0,
        "received_month": m.BuyerReceipt.objects.filter(date__gte=today.replace(day=1)).aggregate(x=Sum("amount"))["x"] or 0,
    })


@owner_view
def stock(request):
    return render(request, "owner/stock.html", {
        "tab": "stock", "products": s.product_stock(), "paddy": s.paddy_stock(),
        "holds": m.StockHold.objects.filter(released_on__isnull=True).select_related("product"),
    })


@owner_view
def govt(request):
    return render(request, "owner/govt.html", {
        "tab": "govt", "allotments": m.CMRAllotment.objects.exclude(status="CLOSED"),
        "waiting": m.CMRDelivery.objects.filter(status__in=["SENT", "INSPECT"]).select_related("allotment"),
        "recent": m.CMRDelivery.objects.filter(status__in=["ACCEPTED", "CUT", "REJECTED"]).select_related("allotment")[:10],
    })


@owner_view
def profit(request):
    today = timezone.localdate()
    start = today.replace(day=1)
    if request.GET.get("p") == "last":
        end = start - timedelta(days=1)
        start = end.replace(day=1)
    elif request.GET.get("p") == "year":
        start = today.replace(month=4, day=1) if today.month >= 4 else today.replace(year=today.year - 1, month=4, day=1)
        end = today
    else:
        end = today
    return render(request, "owner/profit.html", {"tab": "profit", "pnl": s.profit_and_loss(start, end),
                                                  "period": request.GET.get("p", "month")})
