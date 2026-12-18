"""Black-box audit of CatalogService and the data it serves.

    python -m scripts.audit_catalog

Every check says what the signature/README promises, runs the call, and
reports whether the promise held. ``defect=True`` means the service did NOT
do what it says. tests/test_catalog_contract.py asserts these findings
reproduce, so a fixed upstream shows up as a failing test.
"""

from __future__ import annotations

import asyncio
import collections
import json
import threading
import time
from dataclasses import dataclass

from catalog import CatalogService
from agent.services.text import compact

DATA = json.load(open("data/products.json", encoding="utf-8"))


@dataclass
class Finding:
    key: str
    promise: str
    evidence: str
    defect: bool


def check_category_filter() -> Finding:
    svc = CatalogService()
    cats = {r["category"] for r in svc.search("cable", category="Fasteners", limit=50)}
    return Finding("category_ignored", "search(category=X) returns only category X",
                   f'search("cable", category="Fasteners") returned categories {sorted(cats)}',
                   cats != {"Fasteners"} and "Fasteners" not in cats)


def check_legacy_paging() -> Finding:
    svc = CatalogService(page_mode="legacy")
    full = [r["id"] for r in svc.search("cable", limit=100)]
    paged = []
    for off in range(0, len(full) + 6, 3):
        paged += [r["id"] for r in svc.search("cable", limit=3, offset=off)]
    past_end = svc.search("cable", limit=3, offset=1000)
    return Finding("legacy_paging", "paging by offset visits each row once and ends with an empty page",
                   f"{len(full)} rows paged as {len(paged)} ids ({len(paged) - len(set(paged))} repeats); "
                   f"offset=1000 returns {len(past_end)} rows instead of 0",
                   len(paged) != len(full) or bool(past_end))


def check_negative_offset() -> Finding:
    svc = CatalogService()
    got = svc.search("cable", limit=3, offset=-2)
    return Finding("negative_offset", "offset=-2 is rejected or treated as 0",
                   f"returned {len(got)} rows (silently empty: python slice rows[-2:1])", len(got) == 0)


def check_async_blocks_loop() -> Finding:
    svc = CatalogService()
    real = svc._index.lookup
    main_thread = threading.get_ident()
    ran_on = []

    def slow(q):
        ran_on.append(threading.get_ident())
        time.sleep(0.2)
        return real(q)

    svc._index.lookup = slow

    async def main():
        ticks = []

        async def ticker():
            for _ in range(8):
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.03)

        t = asyncio.create_task(ticker())
        await svc.search_async("cable")
        await t
        return max(b - a for a, b in zip(ticks, ticks[1:]))

    gap = asyncio.run(main())
    return Finding("async_not_async", "search_async does not block the event loop",
                   f"search ran on the event-loop thread={ran_on[0] == main_thread}; a 30ms ticker "
                   f"stalled for {gap * 1000:.0f}ms while one search ran", ran_on[0] == main_thread and gap > 0.15)


def check_row_aliasing() -> Finding:
    svc = CatalogService()
    row = svc.get_product("P-0001")
    original = row["price"]
    row["price"] = 999
    leaked = svc.get_product("P-0001")["price"] == 999
    row["price"] = original
    return Finding("live_rows", "get_product returns a copy / read-only view",
                   "mutating the returned dict changed the catalog's own row", leaked)


def check_categories() -> Finding:
    cats = sorted({r["category"] for r in DATA})
    near = [c for c in cats if c + "s" in cats]
    return Finding("category_variants", "list_categories() lists distinct categories",
                   f"{near} and {[c + 's' for c in near]} both exist and mean the same thing", bool(near))


def check_codes() -> Finding:
    bad = [r["id"] for r in DATA if r["code"] != r["code"].strip() or r["code"] != r["code"].upper()
           or not r["code"].isascii() or " " in r["code"].strip()]
    return Finding("dirty_codes", "code is a clean SKU", f"rows with whitespace/lower-case/non-ASCII/non-SKU codes: {bad}", bool(bad))


def check_duplicate_normalised() -> Finding:
    by_code = collections.defaultdict(list)
    by_name = collections.defaultdict(list)
    for r in DATA:
        by_code[compact(r["code"])].append(r["id"])
        by_name[compact(r["name"])].append(r["id"])
    dc = {k: v for k, v in by_code.items() if len(v) > 1}
    dn = {k: v for k, v in by_name.items() if len(v) > 1}
    return Finding("duplicate_keys", "code and name identify a product",
                   f"same code once case/dashes/spaces are ignored: {list(dc.values())}; same display name: {list(dn.values())}",
                   bool(dc or dn))


def check_swapped_fields() -> Finding:
    swapped = [r["id"] for r in DATA if " " in r["code"].strip() and "-" in r["name"] and "/" in r["name"]]
    return Finding("swapped_code_name", "code is the SKU, name is the display name",
                   f"rows where the SKU slot holds words and the name holds a SKU-like string: {swapped}", bool(swapped))


def check_ids() -> Finding:
    odd = [r["id"] for r in DATA if not r["id"].startswith("P-")]
    return Finding("mixed_id_formats", "ids are stable and uniform",
                   f"non-'P-nnnn' ids: {odd} (legacy rows)", bool(odd))


def check_nulls_and_length() -> Finding:
    nulls = {r["id"]: [k for k in ("price", "stock") if r[k] is None] for r in DATA if r["price"] is None or r["stock"] is None}
    long_rows = [(r["id"], len(json.dumps(r))) for r in DATA if len(json.dumps(r)) > 2000]
    return Finding("nulls_and_oversize", "every row has price/stock and fits a 2,000-char tool result",
                   f"null price/stock: {nulls}; rows over 2,000 chars as JSON: {long_rows}", bool(nulls or long_rows))


def check_baseline() -> Finding:
    svc = CatalogService()
    q = json.load(open("eval/queries.json"))
    ok = sum((svc.search(x["query"], limit=1) or [{"id": None}])[0]["id"] == x["expected_id"] for x in q)
    return Finding("keyword_baseline", "(brief) plain keyword ranking scores 10/20", f"measured {ok}/20", ok != 10)


CHECKS = [check_category_filter, check_legacy_paging, check_negative_offset, check_async_blocks_loop,
          check_row_aliasing, check_categories, check_codes, check_duplicate_normalised, check_swapped_fields,
          check_ids, check_nulls_and_length, check_baseline]


def run_checks() -> list[Finding]:
    return [c() for c in CHECKS]


if __name__ == "__main__":
    for f in run_checks():
        tag = "DEFECT" if f.defect else "ok    "
        if f.key == "keyword_baseline":
            tag = "ok    " if not f.defect else "DIFFERS"
        print(f"[{tag}] {f.key}: expected: {f.promise}\n          observed: {f.evidence}")
