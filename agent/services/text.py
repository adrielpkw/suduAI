"""Text normalisation shared by the keyword and semantic strategies.

The catalog is a messy export (see ``scripts/audit_catalog.py``): codes carry
trailing spaces, mixed case and en-dashes, and one row has its name and code
swapped. Everything that compares text goes through ``norm`` / ``compact`` /
``tokens`` so those quirks cannot change a ranking.
"""

from __future__ import annotations

import re
import unicodedata

# Hyphen-likes seen in (or plausible for) SKU codes -> ASCII hyphen.
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")

# Letter runs and number runs (decimals kept whole): "m12x50" -> m 12 x 50,
# "wd-40" -> wd 40, "50mm" -> 50 mm, "6.0mm" -> 6.0 mm.
_TOKEN = re.compile(r"[a-z]+|\d+(?:\.\d+)?")

STOPWORDS = frozenset(
    "a an the with for of and to in on me i need want please some any can you "
    "have do is it my one".split()
)

# Unit spellings -> the form used in catalog names ("63A", "18W", "5m").
UNIT_ALIASES = {
    "amp": "a", "amps": "a", "ampere": "a", "amperes": "a",
    "watt": "w", "watts": "w",
    "volt": "v", "volts": "v",
    "metre": "m", "metres": "m", "meter": "m", "meters": "m",
    "inch": "in", "inches": "in",
    "milimeter": "mm", "millimetre": "mm", "millimeter": "mm",
}


def norm(text: str) -> str:
    """NFKC, ASCII dashes, lower case, single spaces."""
    text = unicodedata.normalize("NFKC", str(text)).translate(_DASHES).lower()
    return " ".join(text.split())


def compact(text: str) -> str:
    """Lower-case alphanumerics only: 'FST-HB-M12X50 ' -> 'fsthbm12x50'."""
    return re.sub(r"[^a-z0-9]", "", norm(text))


def stem(tok: str) -> str:
    """Deliberately tiny stemmer: plural / -ing / -ed / trailing -e, z->s."""
    if tok.isdigit() or len(tok) <= 3:
        return tok
    tok = tok.replace("ize", "ise")
    if tok.endswith("ies") and len(tok) > 4:
        tok = tok[:-3] + "y"
    elif tok.endswith("s") and not tok.endswith("ss"):
        tok = tok[:-1]
    if tok.endswith("ing") and len(tok) > 5:
        tok = tok[:-3]
    elif tok.endswith("ed") and len(tok) > 4:
        tok = tok[:-2]
    if tok.endswith("e") and len(tok) > 3:
        tok = tok[:-1]
    return tok


def _canon_number(tok: str) -> str:
    """'6.0' -> '6', '2.50' -> '2.5' (so '6mm' meets '6.0mm')."""
    if "." in tok:
        tok = tok.rstrip("0").rstrip(".")
    return tok


def tokens(
    text: str, *, drop_stopwords: bool = False, canon_numbers: bool = False
) -> list[str]:
    out: list[str] = []
    for raw in _TOKEN.findall(norm(text)):
        if canon_numbers and raw[0].isdigit():
            raw = _canon_number(raw)
        raw = UNIT_ALIASES.get(raw, raw)
        if drop_stopwords and raw in STOPWORDS:
            continue
        out.append(stem(raw))
    return out
