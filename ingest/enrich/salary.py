"""Salary range from structured ATS fields, else from the description.

Structured first (exact, no guessing):
  Ashby     compensation.summaryComponents / compensationTiers[].components with compensationType Salary
  Lever     salaryRange {min, max, currency, interval}
  Greenhouse pay_input_ranges [{min_cents, max_cents, currency_type, title}]
Description fallback: a money amount or range next to pay words ("salary", "base pay", "compensation",
"pay range", "per hour", ...). Rejected: bonuses, equity, sign-on, commission-only figures, revenue/ARR,
funding, valuations, headcounts, benefits and stipends ("up to $10,000 per year" for fertility, learning,
home office ...), years and plain numbers without a currency. "CAD $120,000" is CAD.
Currencies are never converted. Period is year | month | week | day | hour, or "unknown" when the posting
does not say; a sanity range per period drops implausible values.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PERIODS = ("year", "month", "week", "day", "hour", "unknown")
SANE = {"year": (8_000, 3_000_000), "month": (500, 300_000), "week": (100, 60_000), "day": (20, 15_000),
        "hour": (5, 1_500)}
SYMBOLS = {"$": "USD", "US$": "USD", "USD": "USD", "£": "GBP", "GBP": "GBP", "€": "EUR", "EUR": "EUR",
           "C$": "CAD", "CA$": "CAD", "CAD": "CAD", "A$": "AUD", "AU$": "AUD", "AUD": "AUD", "₹": "INR", "INR": "INR",
           "Rs": "INR", "Rs.": "INR", "S$": "SGD", "SGD": "SGD", "CHF": "CHF", "¥": "JPY", "JPY": "JPY",
           "NZ$": "NZD", "NZD": "NZD", "SEK": "SEK", "PLN": "PLN", "MXN": "MXN", "BRL": "BRL", "R$": "BRL"}


@dataclass(frozen=True)
class Salary:
    min: float | None
    max: float | None
    currency: str
    period: str
    text: str
    source: str


def _period(text: str) -> str:
    t = (text or "").lower()
    # explicit short periods first: "monthly salary" is monthly, not annual
    if re.search(r"\b(hour|hourly|hr)\b", t):
        return "hour"
    if re.search(r"\b(month|monthly|mo)\b", t):
        return "month"
    if re.search(r"\b(week|weekly|wk)\b", t):
        return "week"
    if re.search(r"\b(day|daily)\b", t):
        return "day"
    if re.search(r"\b(year|years|annual|annually|annualized|yr|annum)\b", t):
        return "year"
    return "unknown"


def _sane(lo: float | None, hi: float | None, period: str) -> bool:
    vals = [v for v in (lo, hi) if v is not None]
    if not vals or any(v <= 0 for v in vals):
        return False
    if lo is not None and hi is not None and lo > hi:
        return False
    if period in SANE:
        a, b = SANE[period]
        return all(a <= v <= b for v in vals)
    return True


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None


def from_structured(s: dict | None) -> Salary | None:
    s = s or {}
    comp = s.get("compensation") or {}
    comps = list(comp.get("summaryComponents") or [])
    for tier in comp.get("compensationTiers") or []:
        comps += tier.get("components") or []
    for c in comps:
        if str(c.get("compensationType") or "").lower() != "salary":
            continue
        lo, hi, cur = _num(c.get("minValue")), _num(c.get("maxValue")), str(c.get("currencyCode") or "").upper()
        period = _period(str(c.get("interval") or ""))
        if cur and _sane(lo, hi, period):
            text = str(comp.get("scrapeableCompensationSalarySummary") or c.get("summary") or "")[:200]
            return Salary(lo, hi, cur, period, text, "ashby_compensation")
    sr = s.get("salaryRange") or {}
    if sr:
        lo, hi, cur = _num(sr.get("min")), _num(sr.get("max")), str(sr.get("currency") or "").upper()
        interval = str(sr.get("interval") or "")
        period = _period(interval.replace("-", " "))
        if cur and _sane(lo, hi, period):
            return Salary(lo, hi, cur, period, interval[:200], "lever_salary_range")
    gen = s.get("salary_range") or {}  # Recruitee / Pinpoint workers: {min, max, currency, period, source}
    if gen:
        lo, hi, cur = _num(gen.get("min")), _num(gen.get("max")), str(gen.get("currency") or "").upper()
        period = _period(str(gen.get("period") or ""))
        if cur and _sane(lo, hi, period):
            return Salary(lo, hi, cur, period, str(gen.get("period") or "")[:200], str(gen.get("source") or "ats"))
    for r in s.get("pay_input_ranges") or []:
        lo, hi = _num(r.get("min_cents")), _num(r.get("max_cents"))
        lo, hi = (lo / 100 if lo else None), (hi / 100 if hi else None)
        cur = str(r.get("currency_type") or "").upper()
        title = str(r.get("title") or "")
        period = _period(title)
        if cur and _sane(lo, hi, period):
            return Salary(lo, hi, cur, period, title[:200], "greenhouse_pay_range")
    return None


_CUR = (r"(?:US\$|C\$|CA\$|A\$|AU\$|NZ\$|S\$|R\$|\$|£|€|₹|¥|Rs\.?"
        r"|USD|GBP|EUR|CAD|AUD|INR|SGD|CHF|JPY|NZD|SEK|PLN|MXN|BRL)")
_NUM = r"\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?"
_UNIT = r"[kKmM]\b|lpa\b|LPA\b|lakhs?\b"
_PER = r"(?:\s*(?:/|per|an|a)\s*(?:hour|hr|year|yr|annum|month|week|day)\b)"
_CODE = r"USD|GBP|EUR|CAD|AUD|INR|SGD|CHF|JPY|NZD"
_RANGE = re.compile(
    rf"(?P<c1>{_CUR})\s?(?P<a1>{_NUM})\s*(?P<u1>{_UNIT})?(?:\s*(?:{_CODE}))?(?P<p1>{_PER})?"
    rf"\s*(?:-|–|—|to)\s*(?P<c2>{_CUR})?\s?(?P<a2>{_NUM})\s*(?P<u2>{_UNIT})?"
    rf"(?:\s*(?P<c3>{_CODE}))?(?P<per>{_PER})?",
    re.I,
)
# "187,500 USD – 364,000 USD" (NVIDIA and other Workday sites): the code follows both amounts.
_RANGE_CODE_AFTER = re.compile(
    rf"(?<![\d.,])(?P<a1>{_NUM})\s*(?P<u1>[kK]\b)?\s*(?P<c1>{_CODE})\s*(?:-|–|—|to)\s*"
    rf"(?P<a2>{_NUM})\s*(?P<u2>[kK]\b)?\s*(?P<c3>{_CODE})\b(?P<per>{_PER})?",
)
_SINGLE = re.compile(
    rf"(?P<c1>{_CUR})\s?(?P<a1>{_NUM})\s*(?P<u1>[kKmM]\b)?(?:\s*(?P<c3>{_CODE}))?(?P<per>{_PER})",
    re.I,
)
_LPA = re.compile(
    r"(?P<a1>\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(?P<a2>\d+(?:\.\d+)?)\s*(?:lpa|lakhs?(?: per annum)?)\b", re.I)
_PAY_WORDS = re.compile(
    r"\b(salary|salaries|base pay|base compensation|pay range|pay scale|compensation range|compensation|"
    r"wage|hourly rate|annual base|base range|on[- ]target earnings|ote|starting pay|pay|ctc)\b", re.I)
_REJECT = re.compile(
    r"\b(bonus|bonuses|sign[- ]on|signing|equity|stock|rsus?|options|revenue|arr|funding|raised|series [a-f]|"
    r"valuation|valued|investment|investors|customers|users|employees|people|million users|budget|spend|"
    r"assets under|aum|gmv|transactions?|processed|stipend|reimburse|reimbursement|allowance|401|match|"
    r"donation|grant|prize|credits?|up to|hra|fsa|hsa|fertility|wellness|learning|education|tuition|childcare|"
    r"gym|commuter|home office|phone|internet|meals?|lunch|relocation|benefits?|perks?)\b", re.I)
_CODE_BEFORE = re.compile(r"\b(USD|CAD|AUD|NZD|SGD|EUR|GBP|CHF|INR)\s?$")
# A reject word directly after the amount ("$10,000 sign-on bonus"); "+ bonus" after a base range is fine.
_REJECT_AFTER = re.compile(
    r"^\s*(?:usd|gbp|eur)?\s*(?:in\s+|of\s+|worth\s+of\s+)?(bonus|sign[- ]on|signing|equity|stock|rsus?|"
    r"options|revenue|arr|in funding|stipend|allowance|credits?)\b", re.I)
_YEARLY_CURRENCIES = {"USD", "GBP", "EUR", "CAD", "AUD", "CHF", "SGD", "NZD"}


def _amount(a: str, unit: str | None) -> float:
    a = a.strip()
    if re.fullmatch(r"\d{1,3}(?:[,.]\d{3})+", a):
        a = re.sub(r"[,.]", "", a)
    v = float(a)
    u = (unit or "").lower()
    if u == "k":
        v *= 1_000
    elif u == "m":
        v *= 1_000_000
    elif u in ("lpa", "lakh", "lakhs"):
        v *= 100_000
    return v


def _bounds(text: str, start: int, end: int) -> tuple[int, int]:
    left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start))
    rights = [i for i in (text.find(". ", end), text.find("\n", end)) if i != -1]
    return (left + 1 if left >= 0 else 0), (min(rights) if rights else len(text))


def _rejected(text: str, m: re.Match, sent_start: int) -> bool:
    before = text[max(sent_start, m.start() - 50): m.start()]
    return bool(_REJECT.search(before) or _REJECT_AFTER.search(text[m.end(): m.end() + 30]))


def from_text(description: str) -> Salary | None:
    text = description or ""
    if not text:
        return None
    for rx in (_RANGE, _RANGE_CODE_AFTER, _SINGLE):
        for m in rx.finditer(text):
            s0, s1 = _bounds(text, m.start(), m.end())
            sent = text[s0:s1].strip()
            head = text[:s0].rstrip()
            if head.endswith(":"):  # "The expected base salary ranges for this position are:\n187,500 USD – ..."
                sent = head[max(head.rfind("\n"), head.rfind(". ")) + 1:].strip() + " " + sent
            gd = m.groupdict()
            per = gd.get("per") or gd.get("p1")
            if _rejected(text, m, s0):
                continue
            if not _PAY_WORDS.search(sent) and not per:
                continue
            cur = SYMBOLS.get(gd["c1"].replace(" ", "").upper() if gd["c1"][:1].isalpha() else gd["c1"], "")
            if gd.get("c3"):
                cur = SYMBOLS.get(gd["c3"].upper(), cur)
            code = _CODE_BEFORE.search(text[max(0, m.start() - 5): m.start()])
            if code and gd["c1"] in ("$", "US$"):  # "CAD $170,247"
                cur = code.group(1)
            if not cur:
                continue
            u1, u2 = gd.get("u1"), gd.get("u2")
            lo = _amount(gd["a1"], u1 or (u2 if gd.get("a2") else None))
            hi = _amount(gd["a2"], u2 or u1) if gd.get("a2") else None
            if any(u and u.lower().startswith(("lpa", "lakh")) for u in (u1, u2)):
                period = "year"
            elif per:
                period = _period(per)
            else:
                period = _period(sent)
                if period == "unknown" and lo >= 20_000 and cur in _YEARLY_CURRENCIES and re.search(
                        r"\b(salary|annual|base|pay range|compensation range|pay scale)\b", sent, re.I):
                    period = "year"
            if not _sane(lo, hi, period):
                continue
            return Salary(lo, hi, cur, period, sent[:200], "description")
    for m in _LPA.finditer(text):
        s0, s1 = _bounds(text, m.start(), m.end())
        if _rejected(text, m, s0):
            continue
        lo, hi = float(m.group("a1")) * 100_000, float(m.group("a2")) * 100_000
        if _sane(lo, hi, "year"):
            return Salary(lo, hi, "INR", "year", text[s0:s1].strip()[:200], "description")
    return None


def salary(structured: dict | None, description: str) -> Salary | None:
    return from_structured(structured) or from_text(description)
