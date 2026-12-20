from decimal import ROUND_HALF_UP, Decimal

ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
        "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n):
    return ONES[n] if n < 20 else (TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else ""))


def _three(n):
    h, rest = divmod(n, 100)
    parts = []
    if h:
        parts.append(ONES[h] + " Hundred")
    if rest:
        parts.append(_two(rest))
    return " ".join(parts)


def words_indian(n):
    """847080 -> 'Eight Lakh Forty Seven Thousand Eighty' (Indian numbering)."""
    n = int(n)
    if n == 0:
        return "Zero"
    parts = []
    for div, name in ((10**7, "Crore"), (10**5, "Lakh"), (10**3, "Thousand")):
        q, n = divmod(n, div)
        if q:
            parts.append((words_indian(q) if q >= 100 and name == "Crore" else _two(q) if q < 100 else _three(q)) + " " + name)
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def amount_in_words(amount, currency="INR"):
    amount = Decimal(amount or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rupees = int(amount)
    paise = int((amount - rupees) * 100)
    text = f"{currency} {words_indian(rupees)}"
    if paise:
        text += f" and {_two(paise)} paise"
    return text + " Only"


def inr(value, decimals=2):
    """Indian digit grouping: 847080 -> 8,47,080.00"""
    if value is None or value == "":
        return ""
    v = Decimal(value).quantize(Decimal(1) / (Decimal(10) ** decimals) if decimals else Decimal(1), rounding=ROUND_HALF_UP)
    neg = v < 0
    s = f"{abs(v):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    out = whole + ("." + frac if decimals else "")
    return "-" + out if neg else out


def short_inr(value):
    """₹ amounts for big-number tiles: 8.47 L, 1.2 Cr."""
    v = Decimal(value or 0)
    a = abs(v)
    sign = "-" if v < 0 else ""
    if a >= 10**7:
        return f"{sign}{a / 10**7:.2f} Cr"
    if a >= 10**5:
        return f"{sign}{a / 10**5:.2f} L"
    if a >= 10**3:
        return f"{sign}{inr(a, 0)}"
    return f"{sign}{a:.0f}"
