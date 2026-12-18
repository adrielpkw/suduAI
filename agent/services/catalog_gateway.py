"""Defensive wrapper around the (read-only, third-party) ``CatalogService``.

Why this exists -- each point is a verified finding, see WRITEUP.md Q2 and
``tests/test_catalog_contract.py``:

* ``CatalogService.search(category=...)`` ignores ``category``.
* ``page_mode="legacy"`` re-serves the last page forever.
* ``search_async`` is ``sleep(0)`` + the sync search on the event loop.
* ``get_product`` / ``all_products`` hand out the live row dicts, so any
  caller that edits a row (e.g. to truncate a description) corrupts the
  catalog for everyone.
* ``Electrical`` / ``Electricals`` are the same category.

The agent never calls ``CatalogService.search``; it only uses the lookups that
were verified to behave (``all_products``, ``get_product``) and ranks on its
own. Rows leaving the gateway are always deep copies.
"""

from __future__ import annotations

import copy
import difflib
from typing import Any

from catalog import CatalogService, ProductNotFound

from .text import compact


def _category_key(name: str) -> str:
    return compact(name).rstrip("s")


class CatalogGateway:
    def __init__(self, service: CatalogService | None = None):
        # strict paging is the documented default; we never page through the
        # service anyway, so page_mode is irrelevant to this agent.
        self._svc = service or CatalogService()
        rows = self._svc.all_products()
        self._rows: list[dict[str, Any]] = copy.deepcopy(rows)
        self._by_key = {self._id_key(r["id"]): r for r in self._rows}
        if len(self._by_key) != len(self._rows):
            raise ValueError("catalog ids are not unique once case/whitespace is ignored")

        # Canonical category per normalised key ('Electricals' -> 'Electrical').
        groups: dict[str, list[str]] = {}
        for name in self._svc.list_categories():
            groups.setdefault(_category_key(name), []).append(name)
        self._canonical = {k: min(v, key=len) for k, v in groups.items()}

    # ------------------------------------------------------------------ ids
    @staticmethod
    def _id_key(product_id: str) -> str:
        return str(product_id).strip().upper()

    @property
    def ids(self) -> list[str]:
        return [r["id"] for r in self._rows]

    def get(self, product_id: str) -> dict[str, Any]:
        """Deep copy of one row. Raises ``ProductNotFound``."""
        try:
            return copy.deepcopy(self._by_key[self._id_key(product_id)])
        except KeyError:
            raise ProductNotFound(product_id) from None

    def has(self, product_id: str) -> bool:
        return self._id_key(product_id) in self._by_key

    def suggest_ids(self, product_id: str, n: int = 3) -> list[str]:
        return difflib.get_close_matches(
            self._id_key(product_id), list(self._by_key), n=n, cutoff=0.6
        )

    # ----------------------------------------------------------- categories
    def canonical_category(self, row_category: str) -> str:
        return self._canonical.get(_category_key(row_category), row_category)

    def categories(self) -> list[str]:
        return sorted(set(self._canonical.values()))

    def resolve_category(self, user_category: str | None) -> str | None:
        """Map a user/LLM-supplied category onto a canonical one (or None)."""
        if not user_category:
            return None
        key = _category_key(user_category)
        if key in self._canonical:
            return self._canonical[key]
        # tolerate 'cables' for 'Cables & Wiring' etc.
        for k, name in self._canonical.items():
            if key and (key in k or k.startswith(key)):
                return name
        return None

    # ------------------------------------------------------------- products
    def products(self, category: str | None = None) -> list[dict[str, Any]]:
        """Deep copies, optionally filtered (client-side) by category."""
        cat = self.resolve_category(category) if category else None
        out = [
            copy.deepcopy(r)
            for r in self._rows
            if cat is None or self.canonical_category(r["category"]) == cat
        ]
        return out
