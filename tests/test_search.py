import json
from pathlib import Path

import pytest

from agent.services import CatalogGateway, HybridSearcher, SearchConfig

ROOT = Path(__file__).resolve().parent.parent
GW = CatalogGateway()
S = HybridSearcher(GW)  # default config == v2


def top(q, **kw):
    o = S.decide(q, **kw)
    return (o.hits[0].id if o.hits else None), o


def test_eval_set_top1_does_not_regress():
    qs = json.loads((ROOT / "eval/queries.json").read_text())
    wrong = [q["query"] for q in qs if top(q["query"])[0] != q["expected_id"]]
    assert len(qs) - len(wrong) >= 19, wrong


def test_exact_sku_auto_selects_despite_whitespace_and_case():
    pid, o = top("cbl-pvc-25")  # catalog stores 'CBL-PVC-25 ' with a trailing space
    assert (pid, o.status) == ("P-0011", "selected")


def test_endash_sku_is_found_with_ascii_hyphen():
    pid, _ = top("MCB-63A-C")  # catalog stores 'MCB–63A–C' (en-dash), and P-0023 has the same code
    assert pid in {"P-0023", "P-0024"}


def test_duplicate_names_force_clarification_not_a_coin_flip():
    _, o = top("cable gland pg16")
    assert o.status == "needs_clarification" and {"P-0017", "P-0018"} <= {h.id for h in o.hits}


def test_out_of_catalog_is_no_results():
    for q in ("laptop charger", "plywood sheet 18mm", "bluetooth speaker", ""):
        assert S.decide(q).status == "no_results", q


def test_category_filter_works_and_merges_electrical_variants():
    ids = {h.id for h in S.rank("led", category="Electricals")}
    assert "P-0032" in ids  # P-0032 is stored under 'Electrical'
    assert all(GW.canonical_category(GW.get(i)["category"]) == "Electrical" for i in ids)


def test_unit_and_decimal_normalisation():
    assert top("armoured cable 6mm")[0] == "P-0022"  # '6mm' vs '6.0mm'
    assert top("wd40")[0] == "P-0055"                 # 'wd40' vs 'WD-40/400ML'


def test_gateway_returns_copies():
    row = GW.get("P-0001")
    row["price"] = 999
    assert GW.get("P-0001")["price"] != 999
