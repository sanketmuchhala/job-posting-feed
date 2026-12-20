"""Seniority from a job title.

Two tracks: individual contributor (ic) and management. The first rule that matches wins, in this order:

    intern > executive > director > manager > principal > staff > senior > lead > mid > entry > unknown

Conservative by design:
* "Manager" counts as management only when it is a people-manager title, never in
  Product/Program/Project/Account/... Manager, which are individual-contributor roles.
* Numeric levels: "I" means entry and "II" means mid. "III" and above mean different things at
  different companies, so on their own they give "unknown" rather than a guess.
* A title with no signal ("Software Engineer") is "unknown", not "mid".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LEVELS = (
    "intern", "entry", "mid", "senior", "staff", "principal", "lead",
    "manager", "director", "executive", "unknown",
)

_IC_MANAGER = (
    r"product|program|project|account|accounts|community|success|partner|partnerships|marketing|brand|"
    r"content|campaign|channel|office|territory|release|incident|risk|portfolio|category|sourcing|"
    r"operations|ops|support|vendor|facilities|payroll|recruiting|talent|event|events|social|growth|"
    r"customer|client|delivery|business|sales|merchandising|store|shift|case|claims|grant|grants"
)

_RULES: tuple[tuple[str, str, re.Pattern], ...] = tuple(
    (level, track, re.compile(rx))
    for level, track, rx in (
        ("intern", "ic", r"\b(?:intern|internship|co op|coop|student worker|working student|apprentice(?:ship)?)\b"),
        ("executive", "management",
         r"\b(?:chief [a-z ]*officer|cto|cio|ciso|cdo|caio|vice president|svp|evp|vp)\b"),
        ("director", "management", r"\b(?:director|head of)\b"),
        ("manager", "management",
         rf"(?:^|\b(?!(?:{_IC_MANAGER})\b)[a-z]+ )(?:senior |sr )?manager\b"
         rf"|\bmanager (?:of )?(?!\b(?:{_IC_MANAGER})\b)"),
        ("principal", "ic", r"\b(?:principal|distinguished|fellow)\b"),
        ("staff", "ic", r"\bstaff\b"),
        ("senior", "ic", r"\b(?:senior|sr)\b"),
        ("lead", "ic", r"\b(?:lead|tech lead|technical lead)\b"),
        ("mid", "ic", r"\b(?:mid level|midlevel|intermediate|ii|level 2|l2)\b"),
        ("entry", "ic",
         r"\b(?:new grad|new graduate|graduate|university grad|recent grad|early career|entry level|junior|jr|"
         r"associate(?! (?:director|manager|vice president|vp|general counsel|partner))|i|level 1|l1)\b"),
    )
)


@dataclass(frozen=True)
class Seniority:
    level: str
    track: str
    evidence: str


def _text(title: str) -> str:
    t = (title or "").lower().replace("&", " and ").replace("i/o", "io")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def seniority(title: str) -> Seniority:
    text = _text(title)
    for level, track, rx in _RULES:
        m = rx.search(text)
        if m:
            return Seniority(level, track, m.group(0).strip())
    return Seniority("unknown", "ic", "")
