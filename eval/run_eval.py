"""Evaluate search against eval/queries.json.

    python -m eval.run_eval                 # all configs side by side
    python -m eval.run_eval --config v1 -v  # one config, per-query detail

Reports top-1 accuracy of the RANKING (independent of the confidence
decision), then what the confidence decision would have done with each query,
and always lists the failing queries by name.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent.services import CatalogGateway, HybridSearcher, SearchConfig
from catalog import CatalogService

ROOT = Path(__file__).resolve().parent.parent
QUERIES = json.loads((ROOT / "eval" / "queries.json").read_text())

# v1  = first-principles weights, frozen before the first eval run.
V1 = SearchConfig(w_semantic=0.40, w_keyword=0.60, canon_numbers=False)
# v1b = v1 + tokenizer bug fix ('6mm' must match '6.0mm'). NOT a scoring change.
V1B = SearchConfig(w_semantic=0.40, w_keyword=0.60, canon_numbers=True)
# v2  = v1b + the ONE tuning change: semantic weight 0.40 -> 0.55 (keyword 0.60 -> 0.45).
V2 = SearchConfig(w_semantic=0.55, w_keyword=0.45, canon_numbers=True)
# ablation: v2 without the hand-written thesaurus (shows how much is in-sample help).
V2_NO_THES = SearchConfig(w_semantic=0.55, w_keyword=0.45, use_thesaurus=False)
# ablation: v2 with semantic switched off entirely (keyword + bonuses only).
V2_KW_ONLY = SearchConfig(w_semantic=0.0, w_keyword=1.0, bonus_agree=0.0)

CONFIGS = {
    "v1": V1,
    "v1b": V1B,
    "v2": V2,
    "v2-no-thesaurus": V2_NO_THES,
    "v2-keyword-only": V2_KW_ONLY,
}
HELDOUT = json.loads((ROOT / "eval" / "heldout_queries.json").read_text())


def run_baseline(svc: CatalogService) -> dict:
    fails = []
    ok = 0
    for q in QUERIES:
        hits = svc.search(q["query"], limit=1)
        top = hits[0]["id"] if hits else None
        if top == q["expected_id"]:
            ok += 1
        else:
            fails.append({"query": q["query"], "got": top, "expected": q["expected_id"]})
    return {"correct": ok, "total": len(QUERIES), "failures": fails}


def run_config(name: str, cfg: SearchConfig, gw: CatalogGateway, verbose=False, queries=None) -> dict:
    queries = queries or QUERIES
    s = HybridSearcher(gw, cfg)
    ok = 0
    fails, per_query = [], []
    auto_total = auto_ok = clar = clar_has = none = 0
    in_top5 = 0
    for q in queries:
        out = s.decide(q["query"])
        ranked = [h.id for h in out.hits]
        top = ranked[0] if ranked else None
        correct = top == q["expected_id"]
        ok += correct
        if q["expected_id"] in ranked[:5]:
            in_top5 += 1
        if out.status == "selected":
            auto_total += 1
            auto_ok += out.chosen == q["expected_id"]
        elif out.status == "needs_clarification":
            clar += 1
            clar_has += q["expected_id"] in ranked[:5]
        else:
            none += 1
        row = {
            "query": q["query"], "expected": q["expected_id"], "got": top,
            "status": out.status, "correct": correct,
            "top3": [(h.id, h.score, h.semantic, h.keyword) for h in out.hits[:3]],
        }
        per_query.append(row)
        if not correct:
            fails.append(row)
    return {
        "name": name, "config": cfg, "correct": ok, "total": len(queries),
        "expected_in_top5": in_top5,
        "auto_selected": auto_total, "auto_selected_correct": auto_ok,
        "clarification": clar, "clarification_contains_expected": clar_has,
        "no_results": none, "failures": fails, "per_query": per_query,
    }


def fmt(result: dict, verbose=False) -> str:
    lines = [
        f"## {result['name']}: top-1 {result['correct']}/{result['total']}"
        f"  (expected in top-5: {result['expected_in_top5']}/{result['total']})",
        f"   decisions: auto-select {result['auto_selected']} "
        f"({result['auto_selected_correct']} correct), "
        f"needs_clarification {result['clarification']} "
        f"(expected product among options in {result['clarification_contains_expected']}), "
        f"no_results {result['no_results']}",
        "   failing queries:",
    ]
    for f in result["failures"]:
        lines.append(f"     - {f['query']!r}: got {f['got']}, expected {f['expected']} [{f['status']}]")
    if verbose:
        lines.append("   per query (top3 id/score/sem/kw):")
        for r in result["per_query"]:
            mark = "ok  " if r["correct"] else "FAIL"
            lines.append(f"     {mark} {r['query']!r} -> {r['status']} {r['top3']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="all")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    svc = CatalogService()
    gw = CatalogGateway(svc)
    base = run_baseline(svc)
    results = []
    names = list(CONFIGS) if args.config == "all" else [args.config]
    for n in names:
        results.append(run_config(n, CONFIGS[n], gw, args.verbose))

    if args.json:
        print(json.dumps({"baseline": base, "results": [
            {k: v for k, v in r.items() if k != "config"} for r in results]}, indent=1, default=str))
        return 0
    print(f"## CatalogService.search baseline: top-1 {base['correct']}/{base['total']}")
    for f in base["failures"]:
        print(f"     - {f['query']!r}: got {f['got']}, expected {f['expected']}")
    for r in results:
        print()
        print(fmt(r, args.verbose))
    print("\n# Held-out regression set (23 queries I wrote; null = not in catalog). Its results were visible during the weight sweep, so this is a regression check, NOT a blind test.")
    for n in names:
        h = run_config(n + " [held-out]", CONFIGS[n], gw, args.verbose, HELDOUT)
        print()
        print(fmt(h, args.verbose))
    return 0


if __name__ == "__main__":
    sys.exit(main())
