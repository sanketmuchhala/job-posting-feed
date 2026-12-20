"""Visa sponsorship: yes | no | conditional | unknown, with the sentences that decided it.

Sentence by sentence, only sentences about visas, sponsorship, work authorization or citizenship count.
Each relevant sentence is read as:
  no          "unable to sponsor", "will not sponsor", "without sponsorship now or in the future",
              "must be authorized to work ... without sponsorship", "U.S. citizenship is required",
              "not eligible for visa sponsorship"
  conditional "may be able to sponsor", "sponsorship may be available", "case-by-case", "for some roles",
              "depending on", "limited sponsorship"
  yes         "we sponsor visas", "visa sponsorship is available", "will sponsor", "H-1B sponsorship offered",
              "immigration support", "relocation and visa support"
Negation is checked before polarity ("not able to sponsor" is no). A sentence that only mentions F-1,
OPT, CPT or "work authorization" says nothing about sponsorship and is ignored on its own.
Several sentences: all agree -> that answer; conditional with yes -> conditional; yes and no together ->
no when the "no" is about this role ("not able to sponsor for this position"), otherwise unknown
(conflicting), with both sentences as evidence. "Not able to sponsor for every role" is conditional.
Abbreviations such as "U.S." do not end a sentence. Export-control sentences ("authorization to receive
technology under US export laws without sponsorship") are about export licences, not visas, and are skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RELEVANT = re.compile(
    r"\b(visa|visas|sponsor|sponsors|sponsoring|sponsorship|h[- ]?1b|h1-b|immigration|work permit|"
    r"citizenship|u\.?s\.? citizens?|green card|permanent resident|work authori[sz]ation|"
    r"authori[sz]ed to work|right to work|security clearance)\b", re.I)

_NO = re.compile(
    r"(\b(unable|not able|cannot|can ?not|can'?t|won'?t|will not|do not|does not|don'?t|doesn'?t|are not|is not|"
    r"isn'?t|aren'?t|no longer|not in a position to)\b[^.]{0,40}\b(sponsor|sponsorship|provide sponsorship|"
    r"support visa|offer visa)|\bno (visa |immigration )?sponsorship\b|\bnot (eligible|available) for "
    r"(visa |immigration )?sponsorship\b|\bsponsorship (is )?not (available|provided|offered|possible)\b|"
    r"\bwithout (the need for |requiring |needing )?(current or future |future )?(visa |employer |immigration )?"
    r"sponsorship\b|\b(now or in the future|currently or in the future)\b[^.]{0,30}\bsponsorship\b|"
    r"\b(us|united states) citizenship (is )?(required|a requirement)\b|\bmust be a (us|united states) "
    r"citizen\b|\brequires? (us|united states) citizenship\b|\bonly (us|united states) citizens\b)",
    re.I,
)
_CONDITIONAL = re.compile(
    r"\b(may|might|could) (be able to )?(sponsor|offer sponsorship|provide sponsorship|support visa)|"
    r"\bsponsorship (may|might|could) be (available|considered|possible|provided)|\bcase[- ]by[- ]case\b|"
    r"\bfor (some|select|certain) (roles|positions|candidates)\b|\bdepending on\b|\blimited (visa )?sponsorship\b|"
    r"\bfor exceptional candidates\b|\bin (some|certain) (cases|circumstances)\b", re.I)
_YES = re.compile(
    r"\b(we|will|can|do|does|are able to|happy to|able to)\s+(gladly\s+)?(sponsor|offer (visa )?sponsorship|provide "
    r"(visa )?sponsorship|support visa)|\b(visa|immigration|h-?1b) sponsorship (is )?(available|offered|provided|"
    r"supported)\b|\bsponsorship (is )?(available|offered|provided)\b|\bwe sponsor\b|\boffers? (visa|h-?1b|"
    r"immigration) sponsorship\b|\b(visa|immigration) support\b|\bsponsor (your |a )?(visa|h-?1b|work permit)\b",
    re.I)

_EXPORT = re.compile(r"\bexport (control|controls|law|laws|licen[cs]e|administration|regulations?)\b|\bITAR\b|\bEAR\b",
                     re.I)
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'])|\n+")
_ABBREV = ((re.compile(r"\bU\.\s?S\.(?:\s?A\.)?", re.I), "US"), (re.compile(r"\be\.g\.", re.I), "eg"),
           (re.compile(r"\bi\.e\.", re.I), "ie"), (re.compile(r"\b(Inc|Ltd|Corp|Co|etc)\.", re.I), r"\1"))
_NOT_EVERY = re.compile(r"\b(every|all|each)\s+(role|roles|position|positions|candidate|candidates|case|cases)\b",
                        re.I)
_THIS_ROLE = re.compile(r"\b(this|the)\s+(specific\s+)?(role|position|opportunity|job|req|requisition)\b", re.I)


@dataclass(frozen=True)
class Visa:
    status: str  # yes | no | conditional | unknown
    evidence: tuple[str, ...]


def visa(description: str) -> Visa:
    text = description or ""
    for rx, rep in _ABBREV:
        text = rx.sub(rep, text)
    found: list[tuple[str, str]] = []
    role_specific_no = False
    for sent in _SENT.split(text):
        s = sent.strip()
        if not s or not _RELEVANT.search(s):
            continue
        if _EXPORT.search(s) and not re.search(r"\bvisa|immigration|h-?1b|citizen(ship)?\b", s, re.I):
            continue  # export-control licensing ("... under US export laws without sponsorship"), not a visa
        if _NO.search(s) and _NOT_EVERY.search(s):
            found.append(("conditional", s))  # "not able to sponsor for every role" = sometimes
        elif _NO.search(s):
            found.append(("no", s))
            role_specific_no = role_specific_no or bool(_THIS_ROLE.search(s))
        elif _CONDITIONAL.search(s) and re.search(r"sponsor|visa|immigration", s, re.I):
            found.append(("conditional", s))
        elif _YES.search(s):
            found.append(("yes", s))
    if not found:
        return Visa("unknown", ())
    kinds = {k for k, _ in found}
    evidence = tuple(s[:300] for _, s in found[:3])
    if kinds == {"no"}:
        return Visa("no", evidence)
    if kinds == {"yes"}:
        return Visa("yes", evidence)
    if "yes" in kinds and "no" in kinds:
        # a general "we sponsor" plus "not for this role" is a no for this posting; otherwise conflicting
        return Visa("no" if role_specific_no else "unknown", evidence)
    if "no" in kinds:  # conditional + no: the role-specific "no" is the safer reading
        return Visa("no", evidence)
    return Visa("conditional", evidence)
