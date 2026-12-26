"""Paddy market prices from the Government of India's open data feed (Agmarknet, via data.gov.in).

Needs a free API key (Settings). Everything here fails quietly: with no internet, MillDesk works as usual
and the board keeps showing the last prices with their real date.
"""
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .models import CompanyProfile, DailyRate, MarketPrice, PaddyVariety

URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
# The same prices, kept day by day. Small markets such as Wanaparthy often appear here before (or instead of) the daily list.
HISTORY_URL = "https://api.data.gov.in/resource/35985678-0d79-46b4-9ed6-6f13308a1d24"
STATE = "Telangana"
NEARBY = ("mahbubnagar", "mahabubnagar", "nagarkurnool", "gadwal", "narayanpet")
CHECK_EVERY = timedelta(minutes=30)
FRESH_DAYS = 3        # an older market price is shown, but never used to set the mill's rate
BIG_JUMP = Decimal("0.5")  # Wanaparthy really moves 20% in a day; a change above 50% is probably a typing mistake at the market: leave it to a person


class MarketError(Exception):
    """Message is shown to staff, so it never contains the key or the address."""


def key_for(company):
    """The key typed in Settings, or the built-in one."""
    return company.market_api_key.strip() or settings.MARKET_KEY


def _download(key):
    return _get(URL, key, {"limit": 1000, "filters[state.keyword]": STATE})


def _download_history(key, district):
    """The newest lines for the mill's own district (all crops; about three weeks of paddy)."""
    return _get(HISTORY_URL, key, {"limit": 40, "filters[State]": STATE, "filters[District]": district,
                                   "sort[Arrival_Date]": "desc"})


def _get(url, key, params):
    query = urlencode({"api-key": key, "format": "json", **params})
    req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": "MillDesk", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read(5_000_000))
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise MarketError("The government site did not accept the key. Check it in Settings.") from None
        if e.code == 429:
            raise MarketError("The government site is limiting requests. It will be tried again later.") from None
        raise MarketError("The government price site has a problem. It will be tried again later.") from None
    except ValueError:
        raise MarketError("The government price site sent an answer that could not be read.") from None
    except OSError:
        raise MarketError("Could not reach the government price site. Check the internet connection.") from None


def _rows(data):
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, list):
        raise MarketError("The government price site sent an answer that could not be read.")
    for r in records:
        try:
            r = {str(k).lower(): v for k, v in r.items()}
            if "paddy" not in str(r["commodity"]).lower() or str(r["state"]).strip().lower() != STATE.lower():
                continue
            low, high, usual = (Decimal(str(r[k])) for k in ("min_price", "max_price", "modal_price"))
            if not all(x.is_finite() for x in (low, high, usual)) or not 500 <= usual <= 20000:
                continue
            yield {"date": datetime.strptime(str(r["arrival_date"]).strip(), "%d/%m/%Y").date(),
                   "market": str(r["market"]).strip()[:80], "variety": str(r["variety"]).strip()[:80],
                   "grade": str(r.get("grade") or "").strip()[:40]}, \
                  {"district": str(r["district"]).strip()[:60], "min_price": min(low, usual),
                   "max_price": max(high, usual), "modal_price": usual}
        except (KeyError, ValueError, InvalidOperation, AttributeError):
            continue  # one bad line never stops the rest


def refresh():
    """Download, save, and update today's automatic rates. Returns the number of paddy prices received."""
    c = CompanyProfile.get()
    key = key_for(c)
    if not key:
        raise MarketError("Add the free market price key in Settings first.")
    CompanyProfile.objects.filter(pk=c.pk).update(market_checked_at=timezone.now())
    try:
        rows = list(_rows(_download(key)))
    except MarketError as e:
        CompanyProfile.objects.filter(pk=c.pk).update(market_error=str(e))
        raise
    if c.market_place.strip():
        try:
            rows = list(_rows(_download_history(key, c.market_place.strip()))) + rows
        except MarketError:
            pass  # today's list arrived; the history is tried again next time
    with transaction.atomic():
        for which, values in rows:
            MarketPrice.objects.update_or_create(**which, defaults=values)
        CompanyProfile.objects.filter(pk=c.pk).update(market_error="")
        apply_rates()
    return len(rows)


def refresh_if_due():
    """Called when a dashboard is open: checks the market in the background, at most every 30 minutes."""
    c, now = CompanyProfile.get(), timezone.now()
    if not key_for(c):
        return
    due = Q(market_checked_at__isnull=True) | Q(market_checked_at__lt=now - CHECK_EVERY)
    # Only the request that wins this update starts a download, however many phones are open.
    if CompanyProfile.objects.filter(due, pk=c.pk).update(market_checked_at=now):
        threading.Thread(target=_background, daemon=True).start()


def _background():
    try:
        refresh()
    except MarketError:
        pass  # saved in market_error and shown on the rates page
    finally:
        connection.close()


def _plain(s):
    return "".join(ch for ch in s.lower() if ch.isalnum())


def local_prices():
    place = CompanyProfile.get().market_place.strip()
    return MarketPrice.objects.filter(Q(district__icontains=place) | Q(market__icontains=place),
                                      date__lte=timezone.localdate()) if place else MarketPrice.objects.none()


def rate_for(variety, prices):
    """(rate, market date) for one of our varieties from the newest day its market name appears, or None."""
    names = [n for n in (_plain(x) for x in variety.market_names.split(",")) if n]
    found = [p for p in prices if any(n in _plain(p.variety) for n in names)]
    if not found:
        return None
    day = max(p.date for p in found)
    rates = [p.modal_price for p in found if p.date == day]
    return (sum(rates) / len(rates) + variety.market_adjust).quantize(Decimal(1)), day


def apply_rates():
    """Set today's buying rate from the market, except where someone typed a rate today."""
    if not CompanyProfile.get().auto_rates:
        return
    today = timezone.localdate()
    prices = list(local_prices().filter(date__gte=today - timedelta(days=FRESH_DAYS)))
    typed = set(DailyRate.objects.filter(date=today, source="MANUAL", variety__isnull=False)
                .values_list("variety_id", flat=True))
    for v in PaddyVariety.objects.filter(active=True).exclude(market_names="").exclude(pk__in=typed):
        got = rate_for(v, prices)
        if not got or got[0] <= 0:
            continue
        rate, day = got
        last = DailyRate.objects.filter(variety=v, date__lt=today).first()
        if last and last.rate and abs(rate - last.rate) / last.rate > BIG_JUMP:
            continue
        DailyRate.objects.update_or_create(date=today, variety=v,
                                           defaults={"rate": rate, "source": "MARKET", "market_date": day})


def market_board():
    """What the dashboards show: Wanaparthy if it reported, otherwise the nearest markets, always with the date."""
    rows, near = local_prices(), False
    if not rows.exists():
        cond = Q()
        for n in NEARBY:
            cond |= Q(district__icontains=n) | Q(market__icontains=n)
        rows, near = MarketPrice.objects.filter(cond, date__lte=timezone.localdate()), True
    newest = rows.order_by("-date").values_list("date", flat=True).first()
    return {"rows": list(rows.filter(date=newest).order_by("market", "variety")[:8]) if newest else [],
            "date": newest, "near": near and bool(newest), "live": newest == timezone.localdate()}
