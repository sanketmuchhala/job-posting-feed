"""Work mode: remote | hybrid | onsite | unknown, with the evidence that decided it.

Precedence (first source that says something wins):
1. structured ATS field (Lever/Ashby workplaceType, Ashby isRemote)
2. the location text ("Remote - US", "Hybrid - Seattle")
3. the title ("Software Engineer (Remote)")
4. the description: explicit statements only ("this is a fully remote role", "hybrid schedule",
   "must work on-site"). Mentions such as "remote collaboration", "remote teams", "temporarily remote"
   or "not remote" never count as remote.
A location that is a place with no mode words stays "unknown" (it may still be onsite or hybrid).
"""

from __future__ import annotations

import re

STRUCTURED = {
    "remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite", "on site": "onsite",
    "in office": "onsite", "office": "onsite", "in-office": "onsite",
}

_LOC_HYBRID = re.compile(r"\bhybrid\b", re.I)
_LOC_REMOTE = re.compile(r"\b(remote|work from home|wfh|anywhere)\b", re.I)
_LOC_ONSITE = re.compile(r"\b(on[\s-]?site|in[\s-]office)\b", re.I)

_DESC_NEGATIVE = re.compile(
    r"\b(not|no|isn'?t|is not|non)[\s-]+(a\s+)?(fully\s+)?remote\b|\btemporar(il)?y\s+remote\b|"
    r"\bremote\s+(collaboration|teams?|colleagues|work tools|access|monitoring|sensing|control|operations?|"
    r"support|desktop|server|procedure|call)\b|\bremote(ly)?\s+located\s+teams\b",
    re.I,
)
_DESC_PATTERNS = (
    ("hybrid", re.compile(
        r"\b(this|the)\s+(role|position|job)\s+is\s+(a\s+)?hybrid\b|\bhybrid\s+(role|position|schedule|work|model|"
        r"working|arrangement)\b|\b(in|at)\s+(the|our)\s+office\s+\d\s*(-|to|or)?\s*\d?\s*days?\b|"
        r"\b\d\s+days?\s+(a|per)\s+week\s+in\s+(the|our)\s+office\b", re.I)),
    ("onsite", re.compile(
        r"\b(this|the)\s+(role|position|job)\s+is\s+(fully\s+)?(on[\s-]?site|in[\s-]office|in[\s-]person)\b|"
        r"\b(must|required\s+to|expected\s+to)\s+(work|be)\s+(on[\s-]?site|in[\s-]office|in\s+(the|our)\s+office)"
        r"\s+(full[\s-]time|five\s+days|5\s+days|every\s+day)\b|\bfully\s+(on[\s-]?site|in[\s-]office)\b", re.I)),
    ("remote", re.compile(
        r"\b(this|the)\s+(role|position|job)\s+is\s+(a\s+)?(fully\s+|100%\s+)?remote\b|"
        r"\b(fully|100%)\s+remote\s+(role|position|job|opportunity)\b|\bremote[\s-](first|only)\s+company\b|"
        r"\bthis\s+is\s+a\s+(fully\s+)?remote\s+(role|position)\b|\bopen\s+to\s+remote\s+candidates\b", re.I)),
)


def work_mode(structured: dict | None, location: str, title: str, description: str) -> tuple[str, str]:
    s = structured or {}
    wt = str(s.get("workplaceType") or "").strip().lower().replace("_", " ")
    if wt in STRUCTURED:
        return STRUCTURED[wt], f"structured workplaceType={s.get('workplaceType')}"
    if s.get("isRemote") is True:
        return "remote", "structured isRemote=true"
    loc = location or ""
    if _LOC_HYBRID.search(loc):
        return "hybrid", f"location: {loc[:80]}"
    if _LOC_REMOTE.search(loc):
        return "remote", f"location: {loc[:80]}"
    if _LOC_ONSITE.search(loc):
        return "onsite", f"location: {loc[:80]}"
    t = title or ""
    if _LOC_HYBRID.search(t):
        return "hybrid", f"title: {t[:80]}"
    if re.search(r"\bremote\b", t, re.I) and not _DESC_NEGATIVE.search(t):
        return "remote", f"title: {t[:80]}"
    text = description or ""
    for mode, rx in _DESC_PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        window = text[max(0, m.start() - 40): m.end() + 40]
        if mode == "remote" and _DESC_NEGATIVE.search(window):
            continue
        return mode, f"description: {m.group(0)[:80]}"
    return "unknown", ""
