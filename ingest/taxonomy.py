"""Load and validate the CS role taxonomy in config/taxonomy.yml.

The taxonomy is data; this module only parses it and refuses to load one that is inconsistent
(duplicate slugs, a phrase claimed by two subcategories, a qualifier pointing at a missing role,
a related category that does not exist, a regex that does not compile).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "taxonomy.yml"


class TaxonomyError(ValueError):
    pass


@dataclass(frozen=True)
class Subcategory:
    slug: str
    label: str
    category: str
    aliases: tuple[str, ...]
    weak_aliases: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    negative: tuple[str, ...] = ()
    priority: int = 0
    generic: bool = False
    qualifiers: tuple[str, ...] = ()
    applies_to: tuple[str, ...] = ()
    related: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class Category:
    slug: str
    label: str
    subcategories: tuple[str, ...]


@dataclass(frozen=True)
class Taxonomy:
    version: str
    categories: dict[str, Category]
    subcategories: dict[str, Subcategory]
    non_cs: tuple[str, ...] = field(default=())

    def category_of(self, sub: str) -> str:
        return self.subcategories[sub].category

    def label(self, slug: str) -> str:
        if slug in self.categories:
            return self.categories[slug].label
        return self.subcategories[slug].label


_PHRASE = re.compile(r"^[a-z0-9]+(?: [a-z0-9]+)*$")


def _phrases(raw, where: str) -> tuple[str, ...]:
    out = tuple(str(p).strip() for p in (raw or ()))
    for p in out:
        if not _PHRASE.match(p):
            raise TaxonomyError(f"{where}: phrase {p!r} must be lower-case words (normalized form)")
    return out


def parse(data: dict) -> Taxonomy:
    if not isinstance(data, dict) or "categories" not in data:
        raise TaxonomyError("taxonomy must be a mapping with 'categories'")
    version = str(data.get("version") or "")
    if not version:
        raise TaxonomyError("taxonomy needs a version")
    cats: dict[str, Category] = {}
    subs: dict[str, Subcategory] = {}
    for c in data["categories"]:
        cslug = c["slug"]
        if cslug in cats:
            raise TaxonomyError(f"duplicate category {cslug}")
        children = []
        for s in c.get("subcategories") or ():
            slug = s["slug"]
            if slug in subs or slug in cats:
                raise TaxonomyError(f"duplicate slug {slug}")
            where = f"{cslug}/{slug}"
            sub = Subcategory(
                slug=slug,
                label=s["label"],
                category=cslug,
                aliases=_phrases(s.get("aliases"), where),
                weak_aliases=_phrases(s.get("weak_aliases"), where),
                patterns=tuple(s.get("patterns") or ()),
                negative=tuple(s.get("negative") or ()),
                priority=int(s.get("priority", 0)),
                generic=bool(s.get("generic", False)),
                qualifiers=_phrases(s.get("qualifiers"), where),
                applies_to=tuple(s.get("applies_to") or ()),
                related=tuple(s.get("related") or ()),
                description=str(s.get("description") or ""),
            )
            if not (sub.aliases or sub.weak_aliases or sub.patterns):
                raise TaxonomyError(f"{where} has no aliases or patterns")
            if sub.qualifiers and not sub.applies_to:
                raise TaxonomyError(f"{where} has qualifiers but no applies_to")
            for rx in sub.patterns + sub.negative:
                try:
                    re.compile(rx)
                except re.error as e:
                    raise TaxonomyError(f"{where}: bad regex {rx!r}: {e}") from e
            subs[slug] = sub
            children.append(slug)
        if not children:
            raise TaxonomyError(f"category {cslug} has no subcategories")
        cats[cslug] = Category(cslug, c["label"], tuple(children))

    owner: dict[str, str] = {}
    for sub in subs.values():
        for p in sub.aliases + sub.weak_aliases:
            if p in owner and owner[p] != sub.slug:
                raise TaxonomyError(f"alias {p!r} is claimed by both {owner[p]} and {sub.slug}")
            owner[p] = sub.slug
        for target in sub.applies_to:
            if target not in subs:
                raise TaxonomyError(f"{sub.slug}: applies_to unknown subcategory {target}")
            if target == sub.slug:
                raise TaxonomyError(f"{sub.slug}: applies_to itself")
        for rel in sub.related:
            if rel not in cats:
                raise TaxonomyError(f"{sub.slug}: related unknown category {rel}")
    non_cs = _phrases(data.get("non_cs"), "non_cs")
    clash = sorted(set(non_cs) & set(owner))
    if clash:
        raise TaxonomyError(f"phrases listed as both CS and non-CS: {clash}")
    return Taxonomy(version, cats, subs, non_cs)


@cache
def load(path: str | Path = DEFAULT_PATH) -> Taxonomy:
    with open(path, encoding="utf-8") as f:
        return parse(yaml.safe_load(f))
