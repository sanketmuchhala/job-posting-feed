"""Parse posting locations into city / region / country, without a geocoder.

* Countries become ISO 3166-1 alpha-2 codes ("US", "GB"); US states and Canadian provinces become
  their postal codes ("CA", "ON"). Cities are kept as written.
* A posting can list several locations ("San Francisco, CA • New York, NY"); every one is returned,
  the first is the primary.
* Remote scope: "Remote - US" -> "US", "Remote (EMEA)" -> "EMEA", "Remote, anywhere" -> "global",
  bare "Remote" -> "unspecified". None when the location does not say remote.
* Only location fields are parsed for remote; phrases such as "remote collaboration" in a description
  never make a job remote (see work_mode.py).
* Ambiguous two-letter tokens: after a city, "CA" is California only when no country follows; a
  trailing ", CA" with no city is read as the state. "GA" is Georgia (US), never Gabon.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia", "PR": "Puerto Rico",
}
CA_PROVINCES = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "ON": "Ontario", "PE": "Prince Edward Island",
    "QC": "Quebec", "SK": "Saskatchewan", "NT": "Northwest Territories", "NU": "Nunavut", "YT": "Yukon",
}
COUNTRIES = {
    "US": ["united states", "united states of america", "usa", "us", "u s", "u s a", "america"],
    "CA": ["canada"], "MX": ["mexico"], "BR": ["brazil", "brasil"], "AR": ["argentina"], "CL": ["chile"],
    "CO": ["colombia"], "PE": ["peru"], "GB": ["united kingdom", "uk", "u k", "great britain", "england",
                                              "scotland", "wales", "northern ireland"],
    "IE": ["ireland"], "FR": ["france"], "DE": ["germany", "deutschland"], "NL": ["netherlands", "the netherlands"],
    "BE": ["belgium"], "LU": ["luxembourg"], "CH": ["switzerland"], "AT": ["austria"], "ES": ["spain"],
    "PT": ["portugal"], "IT": ["italy"], "SE": ["sweden"], "NO": ["norway"], "DK": ["denmark"], "FI": ["finland"],
    "PL": ["poland"], "CZ": ["czech republic", "czechia"], "RO": ["romania"], "HU": ["hungary"], "GR": ["greece"],
    "UA": ["ukraine"], "LT": ["lithuania"], "LV": ["latvia"], "EE": ["estonia"], "SK": ["slovakia"],
    "BG": ["bulgaria"], "RS": ["serbia"], "HR": ["croatia"], "TR": ["turkey", "turkiye"], "IL": ["israel"],
    "AE": ["united arab emirates", "uae"], "SA": ["saudi arabia"], "QA": ["qatar"], "EG": ["egypt"],
    "ZA": ["south africa"], "NG": ["nigeria"], "KE": ["kenya"], "IN": ["india"], "PK": ["pakistan"],
    "SG": ["singapore"], "JP": ["japan"], "KR": ["south korea", "korea", "republic of korea"], "CN": ["china"],
    "HK": ["hong kong"], "TW": ["taiwan"], "AU": ["australia"], "NZ": ["new zealand"], "PH": ["philippines"],
    "ID": ["indonesia"], "MY": ["malaysia"], "TH": ["thailand"], "VN": ["vietnam", "viet nam"],
}
REGIONS = {
    "emea": "EMEA", "europe": "Europe", "eu": "Europe", "apac": "APAC", "asia pacific": "APAC", "asia": "APAC",
    "latam": "LATAM", "latin america": "LATAM", "americas": "Americas", "north america": "North America",
    "amer": "Americas", "dach": "DACH", "nordics": "Nordics", "uki": "UK&I", "anz": "ANZ", "benelux": "Benelux",
}
GLOBAL = {"anywhere", "worldwide", "global", "globally", "any location", "fully distributed", "earth"}
REMOTE = re.compile(r"\b(remote|work from home|wfh|distributed|virtual|telecommute|anywhere)\b", re.I)

_COUNTRY_BY_NAME = {name: code for code, names in COUNTRIES.items() for name in names}
_STATE_BY_NAME = {v.lower(): k for k, v in US_STATES.items()}
_PROV_BY_NAME = {v.lower(): k for k, v in CA_PROVINCES.items()}
_SPLIT_MULTI = re.compile(r"\s*(?:•|·|;|\||/(?=\s)|\bor\b|\n)\s*")
_SPLIT_PARTS = re.compile(r"\s*(?:,|\s-\s|–|—|\(|\))\s*")



# Only unambiguous spellings of the same city; anything else is kept exactly as posted.
CITY_ALIASES = {"new york city": "New York", "nyc": "New York", "bangalore": "Bengaluru",
                "san francisco bay area": "San Francisco Bay Area"}


def canonical_city(city: str | None) -> str | None:
    if not city:
        return city
    city = " ".join(city.split())
    if city.lower() in CITY_ALIASES:
        return CITY_ALIASES[city.lower()]
    return city.title() if city.islower() else city  # "new york" -> "New York"; mixed case is kept as posted


@dataclass(frozen=True)
class Place:
    raw: str
    city: str | None = None
    region: str | None = None
    country: str | None = None
    remote: bool = False
    remote_scope: str | None = None


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text.lower())).strip()


def country_code(text: str) -> str | None:
    t = _key(text)
    if t in _COUNTRY_BY_NAME:
        return _COUNTRY_BY_NAME[t]
    if len(text.strip()) == 2 and text.strip().upper() in COUNTRIES and text.strip().isupper():
        return text.strip().upper()
    return None


_MODE_WORDS = {"remote first", "fully remote", "remote friendly", "hybrid", "on site", "onsite", "in office",
               "office", "remote", "work from home", "wfh", "distributed", "virtual", "telecommute"}


def _strip_mode(k: str) -> str:
    k = re.sub(r"\b(remote|hybrid|only|based|anywhere in( the)?|within( the)?|in|first|friendly)\b", " ", k)
    return re.sub(r"\s+", " ", k).strip()


def _region_of(token: str, k: str, allow_abbrev: bool) -> tuple[str, str] | None:
    up = token.strip().upper()
    if allow_abbrev and token.strip().isupper() and len(up) == 2:
        if up in US_STATES:
            return up, "US"
        if up in CA_PROVINCES:
            return up, "CA"
    if k in _STATE_BY_NAME:
        return _STATE_BY_NAME[k], "US"
    if k in _PROV_BY_NAME:
        return _PROV_BY_NAME[k], "CA"
    return None


def parse_one(raw: str) -> Place:
    """One location string. Parts are read in order: the first place-like part is the city (unless it is
    the only part and names a state, province, country or region); later parts give region and country."""
    text = (raw or "").strip()
    if not text:
        return Place(raw="")
    remote = bool(REMOTE.search(text))
    city = region = country = scope = None
    places: list[tuple[str, str]] = []
    for p in _SPLIT_PARTS.split(text):
        k = _key(p or "")
        if not k:
            continue
        if k in GLOBAL or _strip_mode(k) in GLOBAL:
            scope = "global"
            continue
        if k in _MODE_WORDS:
            continue
        k2 = _strip_mode(k)
        if not k2:
            continue
        if k2 in REGIONS:
            scope = scope or REGIONS[k2]
            continue
        places.append((p.strip(), k2))
    for i, (token, k) in enumerate(places):
        code = country_code(token) if k == _key(token) else country_code(k)
        if code is None:
            code = country_code(k)
        if i == 0 and len(places) > 1:
            if code and not _region_of(token, k, allow_abbrev=False):
                country = code
                continue
            city = token
            continue
        reg = _region_of(token, k, allow_abbrev=True)
        if reg and not (code and i > 0 and region):
            if region is None:
                region = reg[0]
            country = country or reg[1]
            continue
        if code:
            country = code
            continue
        if city is None:
            city = token
    if country not in (None, "US") and region in US_STATES and region not in CA_PROVINCES:
        region = None
    if city and REMOTE.search(city):
        city = None
    city = canonical_city(city)
    if remote:
        scope = scope or country or "unspecified"
    return Place(raw=text, city=city, region=region, country=country, remote=remote,
                 remote_scope=scope if remote else None)


def parse_locations(location: str, structured: dict | None = None) -> list[Place]:
    """All locations of a posting, primary first. Structured address data (Ashby postalAddress,
    Lever country) fills gaps in the primary location but never overrides what the text says."""
    pieces = [p for p in _SPLIT_MULTI.split(location or "") if p and p.strip()]
    places = [parse_one(p) for p in pieces] or [Place(raw="")]
    s = structured or {}
    addr = s.get("address") or {}
    first = places[0]
    city = first.city or canonical_city(str(addr.get("addressLocality") or "").strip() or None)
    country = first.country or (country_code(str(addr.get("addressCountry") or "")) if addr.get("addressCountry")
                                else None) or (str(s.get("country")).upper() if s.get("country") in COUNTRIES
                                               else None)
    region = first.region
    if not region and addr.get("addressRegion"):
        r = _key(str(addr["addressRegion"]))
        region = _STATE_BY_NAME.get(r) or _PROV_BY_NAME.get(r) or (
            str(addr["addressRegion"]).upper() if str(addr["addressRegion"]).upper() in US_STATES else None)
        if region and country not in (None, "US", "CA"):
            region = None
    scope = first.remote_scope
    if first.remote and scope == "unspecified" and country:
        scope = country
    places[0] = Place(first.raw, city, region, country, first.remote, scope)
    return places
