"""Deterministic, explainable CS role classifier.

Input: a job title (the description is not used to pick the role; titles are the reliable signal and
descriptions mention many roles). Output: a `Classification` with the category, subcategory, confidence,
the phrases that decided it, seniority, status and taxonomy version.

How a title is classified
1. Normalize: ASCII, lower case, "&"/"+" -> "and", punctuation -> space, abbreviations expanded
   (SWE, SDE, SDET, MLE, SRE, TPM, DBA, BI, NLP, IAM, SOC, GRC, AppSec, GenAI, Sr, Jr, Mgr, Eng, ...).
   The title is split into segments at ", " " - " "(" "|" ":" " / "; segment 0 is the head (the role
   itself, usually); later segments are team, product, location or employment qualifiers. When the head
   is only a level ("Manager", "Sr. Director"), the next segment joins it ("Manager, Enterprise Sales").
2. Find every alias, weak alias and pattern match (word boundaries) and every non-CS phrase.
   A match fully inside a longer match is dropped ("security engineer" inside "network security engineer").
   Role phrases also match their plural ("Manager, Solutions Architects"). A loose `pattern` match is
   void if a non-CS phrase falls inside it.
3. Specialise each role found: if a qualifier of a subcategory that `applies_to` that role appears
   elsewhere in the title, that subcategory replaces it ("Software Engineer, Data Warehouse" ->
   data-warehouse-engineer). Longest qualifier wins, then priority, then earliest.
4. Pick the primary role by (priority of the specialised subcategory, words in the role phrase,
   alias > pattern > weak alias, earliest position).
5. Non-CS: when a non-CS phrase is in the head segment and no CS role is, the title is non_cs
   ("Sr Manager, Infrastructure Sales"). A non-CS word only in a later segment never makes a title
   non_cs; it lowers confidence ("Software Engineer, Stripe Tax") or, with no role, leaves it uncategorized.
6. Confidence (a documented heuristic, not a probability):
       0.90 role found in the head segment, 0.80 if only in a later segment
     + 0.05 role is specific (alias of 3+ words) or was specialised by a qualifier
     - 0.05 generic role left unspecialised ("Software Engineer")
     - 0.20 weak alias left unspecialised, always below the threshold ("Developer", "Researcher")
     - 0.20 exact tie (same priority and length) with a role in an unrelated category
     - 0.05 another category's role also appears, or ties with one the taxonomy marks as related
       ("Research Engineer / Research Scientist"); it is reported in `related`
     - 0.05 a non-CS phrase appears in a later segment
   clamped to [0, 0.97]. Below THRESHOLD the result is `uncategorized`; the best guess is kept in
   `candidate` for the review queue. Nothing is dropped: uncategorized and non_cs jobs stay in the DB.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field

from ingest.enrich.seniority import seniority
from ingest.taxonomy import Taxonomy, load

THRESHOLD = 0.75

CLASSIFIED = "classified"
UNCATEGORIZED = "uncategorized"
NON_CS = "non_cs"

# Applied to the lower-cased raw text before punctuation is removed.
_RAW_SUBS = (
    (r"\bi/o\b", " io "),
    (r"\bc\+\+", " cpp "),
    (r"\bc#", " csharp "),
    (r"\.net\b", " dotnet "),
    (r"&", " and "),
    (r"\s\+\s", " and "),
    (r"\bfront[\s-]+end\b", "frontend"),
    (r"\bback[\s-]+end\b", "backend"),
    (r"\bfull[\s-]*stack\b", "full stack"),
    (r"\bdev[\s-]+ops\b", "devops"),
    (r"\bml[\s-]*ops\b", "mlops"),
    (r"\bgen[\s-]*ai\b", "generative ai"),
    (r"\bco[\s-]?founder\b", "co founder"),
    (r"\bpre[\s-]?sales\b", "pre sales"),
)

# Whole-token expansions on normalized text.
_TOKENS = {
    "swe": "software engineer",
    "sde": "software development engineer",
    "sdet": "software development engineer in test",
    "mle": "machine learning engineer",
    "sre": "site reliability engineer",
    "sres": "site reliability engineer",
    "tpm": "technical program manager",
    "dba": "database administrator",
    "bi": "business intelligence",
    "nlp": "natural language processing",
    "iam": "identity and access management",
    "soc": "security operations center",
    "grc": "governance risk and compliance",
    "appsec": "application security",
    "prodsec": "product security",
    "secops": "security operations",
    "infosec": "information security",
    "cto": "chief technology officer",
    "ciso": "chief information security officer",
    "sr": "senior",
    "jr": "junior",
    "mgr": "manager",
    "engr": "engineer",
    "fullstack": "full stack",
    "frontend": "frontend",
    "ux": "ux",
}

# Phrase-level expansions that need context to be safe.
_CONTEXT = (
    (re.compile(r"\beng (manager|director|lead|management)\b"), r"engineering \1"),
    (re.compile(r"\beng\b"), "engineer"),
    (re.compile(r"\bfe (engineer|developer)\b"), r"frontend \1"),
    (re.compile(r"\bbe (engineer|developer)\b"), r"backend \1"),
    (re.compile(r"\bcv (engineer|scientist)\b"), r"computer vision \1"),
    (re.compile(r"\bem\b(?=.*\b(?:engineering|software|platform|infrastructure|ml|ai)\b)"), "engineering manager"),
)

# A head segment made only of these words ("Manager", "Sr. Director", "Staff") is a level, not a role;
# the role is then in the next segment ("Manager, Enterprise Sales"), which joins the head.
_LEVEL_WORDS = frozenset(
    "senior junior staff principal lead manager director head vp vice president associate assistant group "
    "global regional executive chief of the and i ii iii iv v contract temporary".split()
)

_SEGMENT_SPLIT = re.compile(r"\s*(?:,|;|:|\||\(|\)|\[|\]|\s[-\u2013\u2014/]\s|\u2013|\u2014)\s*")


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def normalize_segment(text: str) -> str:
    t = _ascii(text or "").lower()
    for rx, rep in _RAW_SUBS:
        t = re.sub(rx, rep, t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    words = []
    for w in t.split():
        words.append(_TOKENS.get(w, w))
    t = " ".join(words)
    for rx, rep in _CONTEXT:
        t = rx.sub(rep, t)
    return re.sub(r"\s+", " ", t).strip()


def segments(title: str) -> list[str]:
    raw = _ascii(title or "")
    parts = [normalize_segment(p) for p in _SEGMENT_SPLIT.split(raw)]
    return [p for p in parts if p]


def normalize_title(title: str) -> str:
    return " ".join(segments(title))


@dataclass(frozen=True)
class Match:
    kind: str  # alias | weak | pattern | qualifier | non_cs
    sub: str | None
    phrase: str
    start: int
    end: int
    segment: int

    @property
    def words(self) -> int:
        return len(self.phrase.split())


@dataclass
class Classification:
    category: str | None
    subcategory: str | None
    confidence: float
    classification_status: str
    matched_keywords: list[str]
    seniority: str
    taxonomy_version: str
    related: list[str] = field(default_factory=list)
    candidate: dict | None = None
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class _Compiled:
    tax: Taxonomy
    roles: tuple[tuple[str, str, str, re.Pattern], ...]  # (kind, sub, phrase, regex)
    qualifiers_by_sub: dict[str, tuple[tuple[str, re.Pattern], ...]]  # sub -> ((phrase, regex), ...)
    non_cs: tuple[tuple[str, re.Pattern], ...]
    negatives: dict[str, tuple[re.Pattern, ...]]
    refiners: dict[str, tuple[str, ...]]  # target sub -> subs whose qualifiers may specialise it


def _phrase_rx(phrase: str, plural: bool = False) -> re.Pattern:
    tail = "s?" if plural and not phrase.endswith("s") else ""
    return re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + tail + r"(?![a-z0-9])")


_COMPILED: dict[int, _Compiled] = {}


def _compile(tax: Taxonomy) -> _Compiled:
    hit = _COMPILED.get(id(tax))
    if hit is not None and hit.tax is tax:
        return hit
    roles, quals, negs, refiners = [], {}, {}, {}
    for sub in tax.subcategories.values():
        roles += [("alias", sub.slug, p, _phrase_rx(p, plural=True)) for p in sub.aliases]
        roles += [("weak", sub.slug, p, _phrase_rx(p, plural=True)) for p in sub.weak_aliases]
        roles += [("pattern", sub.slug, p, re.compile(p)) for p in sub.patterns]
        quals[sub.slug] = tuple((p, _phrase_rx(p)) for p in sub.qualifiers)
        negs[sub.slug] = tuple(re.compile(p) for p in sub.negative)
        for target in sub.applies_to:
            refiners.setdefault(target, ())
            refiners[target] += (sub.slug,)
    non_cs = tuple((p, _phrase_rx(p)) for p in tax.non_cs)
    comp = _Compiled(tax, tuple(roles), quals, non_cs, negs, refiners)
    _COMPILED[id(tax)] = comp
    return comp


def _segment_of(pos: int, starts: list[int]) -> int:
    seg = 0
    for i, s in enumerate(starts):
        if pos >= s:
            seg = i
    return seg


def _drop_contained(matches: list[Match]) -> list[Match]:
    keep = []
    for m in matches:
        inside = any(
            o is not m and o.start <= m.start and m.end <= o.end and (o.end - o.start) > (m.end - m.start)
            for o in matches
        )
        if not inside:
            keep.append(m)
    return keep


def _overlaps(a: Match, b: Match) -> bool:
    return a.start < b.end and b.start < a.end


def _find(rx: re.Pattern, text: str):
    return [(m.start(), m.end(), m.group(0)) for m in rx.finditer(text)]


def classify(title: str, tax: Taxonomy | None = None) -> Classification:
    tax = tax or load()
    comp = _compile(tax)
    segs = segments(title)
    text = " ".join(segs)
    starts, pos = [], 0
    for s in segs:
        starts.append(pos)
        pos += len(s) + 1
    level = seniority(title).level

    found: list[Match] = []
    for kind, sub, phrase, rx in comp.roles:
        if any(n.search(text) for n in comp.negatives[sub]):
            continue
        for a, b, g in _find(rx, text):
            found.append(Match(kind, sub, phrase if kind != "pattern" else g, a, b, _segment_of(a, starts)))
    for phrase, rx in comp.non_cs:
        for a, b, _ in _find(rx, text):
            found.append(Match("non_cs", None, phrase, a, b, _segment_of(a, starts)))
    # A pattern match is loose ("manager <words> engineering"); a non-CS phrase inside it voids it,
    # so "Manager, Recruiting - Engineering" is not an engineering manager.
    nc = [m for m in found if m.kind == "non_cs"]
    found = [m for m in found if m.kind != "pattern" or not any(_overlaps(m, n) for n in nc)]
    found = _drop_contained(found)
    roles = [m for m in found if m.kind != "non_cs"]
    noncs = [m for m in found if m.kind == "non_cs"]

    def result(cat, sub, conf, status, keywords, related=(), candidate=None, reasons=()):
        return Classification(
            category=cat, subcategory=sub, confidence=round(max(0.0, min(conf, 0.97)), 2),
            classification_status=status, matched_keywords=list(keywords), seniority=level,
            taxonomy_version=tax.version, related=sorted(set(related)), candidate=candidate, reasons=list(reasons),
        )

    head = 0
    while head + 1 < len(segs) and set(segs[head].split()) <= _LEVEL_WORDS:
        head += 1
    head_noncs = [m for m in noncs if m.segment <= head]
    head_roles = [m for m in roles if m.segment <= head]
    if head_noncs and not head_roles:
        return result(None, None, 0.9, NON_CS, [m.phrase for m in noncs], reasons=["non-CS role phrase in the head"])
    if not roles:
        if noncs:
            return result(None, None, 0.0, UNCATEGORIZED, [m.phrase for m in noncs],
                          reasons=["no role phrase; non-CS words only in qualifier segments"])
        return result(None, None, 0.0, UNCATEGORIZED, [], reasons=["no role phrase matched"])

    def refine(m: Match) -> Match | None:
        """The qualifier that specialises role m, if any: longest phrase, then priority, then earliest."""
        found_q = []
        for qsub in comp.refiners.get(m.sub, ()):
            for phrase, rx in comp.qualifiers_by_sub[qsub]:
                for a, b, _ in _find(rx, text):
                    q = Match("qualifier", qsub, phrase, a, b, _segment_of(a, starts))
                    if not _overlaps(q, m):
                        found_q.append(q)
        found_q = _drop_contained(found_q)
        if not found_q:
            return None
        return max(found_q, key=lambda q: (q.words, tax.subcategories[q.sub].priority, -q.start))

    KIND = {"alias": 2, "pattern": 1, "weak": 0}
    scored = []
    for m in roles:
        q = refine(m)
        final = q.sub if q else m.sub
        scored.append((m, q, final, (tax.subcategories[final].priority, m.words, KIND[m.kind], -m.start)))
    scored.sort(key=lambda x: x[3], reverse=True)
    primary, q, sub, top_rank = scored[0]
    refined = q is not None
    keywords = [primary.phrase]
    reasons = [f"{primary.kind} '{primary.phrase}' -> {primary.sub}"]
    if refined:
        reasons.append(f"qualifier '{q.phrase}' specialises {primary.sub} -> {sub}")
        keywords.append(q.phrase)

    s = tax.subcategories[sub]
    category = s.category
    conf = 0.90 if primary.segment <= head else 0.80
    if refined or primary.words >= 3:
        conf += 0.05
    if not refined and tax.subcategories[primary.sub].generic:
        conf -= 0.05
        reasons.append("generic role, not specialised")
    if not refined and primary.kind == "weak":
        conf -= 0.20
        reasons.append("weak alias, not specialised")

    related = set(s.related) | set(tax.subcategories[primary.sub].related)
    others = [x for x in scored[1:] if not _overlaps(x[0], primary) and tax.category_of(x[2]) != category]
    if others:
        o_m, _, o_sub, o_rank = others[0]
        o_cat = tax.category_of(o_sub)
        compatible = o_cat in related or category in tax.subcategories[o_sub].related
        if o_rank[:2] == top_rank[:2] and not compatible:
            conf -= 0.20
            reasons.append(f"tie with {o_sub} in an unrelated category")
        else:
            conf -= 0.05
            reasons.append(f"also mentions {o_sub}")
        related |= {tax.category_of(x[2]) for x in others}
    if noncs:
        conf -= 0.05
        reasons.append("non-CS phrase in a qualifier segment")
    related.discard(category)

    conf = round(max(0.0, min(conf, 0.97)), 2)
    if conf < THRESHOLD:
        return result(
            None, None, conf, UNCATEGORIZED, keywords, related | {category},
            candidate={"category": category, "subcategory": sub}, reasons=reasons + ["below threshold"],
        )
    return result(category, sub, conf, CLASSIFIED, keywords, related, reasons=reasons)
