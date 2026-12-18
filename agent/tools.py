"""The four agent tools.

    search_products(query, category?)            async, hybrid search + confidence
    get_product_details(product_id)              one product, marks it selected
    add_to_shortlist(product_id, quantity, ...)  validated, grounded, reducer-merged
    get_shortlist()                             lines, per-line and total price

Contract (from the brief): tools return a ``Dict`` or a LangGraph ``Command``;
every result that reaches the model is <= 2,000 characters (``fit_payload``);
tools that read state do it through ``InjectedState``.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from typing import Annotated, Any, Dict, List, Optional, Union

from langchain.tools import tool
from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId
from langgraph.prebuilt import InjectedState
from langgraph.types import Command

from catalog import ProductNotFound

from .services import CatalogGateway, HybridSearcher
from .state import MAX_LINE_QUANTITY, REPLACE, RESOLVE
from .services.text import norm

RESULT_LIMIT = 2000  # characters of tool output the model may see

# --------------------------------------------------------------------------
# service wiring (module singletons so tools stay plain functions)
# --------------------------------------------------------------------------
_services: dict[str, Any] = {}


def get_services() -> tuple[CatalogGateway, HybridSearcher]:
    if not _services:
        gw = CatalogGateway()
        _services.update(gateway=gw, searcher=HybridSearcher(gw))
    return _services["gateway"], _services["searcher"]


def set_services(gateway: CatalogGateway, searcher: HybridSearcher) -> None:
    _services.update(gateway=gateway, searcher=searcher)


# --------------------------------------------------------------------------
# 2,000-character budget
# --------------------------------------------------------------------------
def dumps(payload: Any) -> str:
    # Same serialiser LangChain uses when a tool returns a dict
    # (langchain_core.tools.base._stringify), so len() here == what the model sees.
    return json.dumps(payload, ensure_ascii=False)


def _dicts(node: Any):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _dicts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _dicts(v)


def fit_payload(payload: Dict[str, Any], limit: int = RESULT_LIMIT) -> Dict[str, Any]:
    """Shrink ``payload`` until ``dumps(payload) <= limit``.

    What is dropped, in order, and why:
      1. ``description`` text, progressively (400 -> 200 -> 80 -> removed).
         It is the only unbounded field (one catalog row is 3.8k chars on its
         own), it is prose rather than a decision input, and the user can ask
         for it again via get_product_details. id, code, name, category,
         price, currency, uom and stock are never dropped: they are what
         identifies a product and what a shortlist line needs.
      2. trailing entries of ``options`` / ``lines`` (with ``omitted`` count);
         totals are computed before this and always kept.
    """
    p = copy.deepcopy(payload)
    if len(dumps(p)) <= limit:
        return p

    notes: List[str] = []
    for max_len in (400, 200, 80, 0):
        changed = False
        for d in _dicts(p):
            desc = d.get("description")
            if isinstance(desc, str) and len(desc) > max_len:
                changed = True
                if max_len:
                    d["description"] = desc[:max_len].rstrip() + "…"
                else:
                    d.pop("description")
        if changed and "description_truncated" not in notes:
            notes.append("description_truncated")
        trial = dict(p, notes=notes)
        if len(dumps(trial)) <= limit:
            return trial
    p["notes"] = notes

    for key in ("lines", "options"):
        items = p.get(key)
        if isinstance(items, list):
            omitted = 0
            while len(items) > 1 and len(dumps(p)) > limit:
                items.pop()
                omitted += 1
                p["omitted_" + key] = omitted
    if len(dumps(p)) > limit:
        return {"status": "error", "error": "result_too_large",
                "message": "Result could not be shortened enough to display."}
    return p


def _msg(payload: Dict[str, Any], tool_call_id: str, name: str) -> ToolMessage:
    return ToolMessage(content=dumps(fit_payload(payload)), tool_call_id=tool_call_id, name=name)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def brief(row: Dict[str, Any]) -> Dict[str, Any]:
    return {k: row.get(k) for k in ("id", "code", "name", "price", "currency", "uom", "stock")}


def detail(row: Dict[str, Any]) -> Dict[str, Any]:
    d = {k: row.get(k) for k in ("id", "code", "name", "category", "price", "currency", "uom", "stock", "description")}
    return d


def _clean_code(code: str) -> str:
    return " ".join(str(code).split())


def _state_get(state: Any, key: str, default: Any = None) -> Any:
    try:
        v = state.get(key, default)
    except AttributeError:
        v = getattr(state, key, default)
    return default if v is None else v


def _qty_in_shortlist(state: Any, pid: str) -> int:
    for line in _state_get(state, "shortlist", []) or []:
        if line.get("id") == pid:
            return int(line.get("quantity", 0))
    return 0


def _human_text(state: Any) -> str:
    parts: List[str] = []
    for m in _state_get(state, "messages", []) or []:
        if getattr(m, "type", None) != "human":
            continue
        c = m.content
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, list):
            parts.extend(b.get("text", "") for b in c if isinstance(b, dict))
    return norm(" ".join(parts))


def user_mentioned(state: Any, pid: str) -> bool:
    pattern = r"(?<![a-z0-9])" + re.escape(norm(pid)) + r"(?![a-z0-9])"
    return re.search(pattern, _human_text(state)) is not None


def is_grounded(state: Any, pid: str) -> bool:
    """An id is grounded if a tool returned it this session, or the user typed it."""
    seen = {s.upper() for s in _state_get(state, "seen_ids", [])}
    return pid.upper() in seen or user_mentioned(state, pid)


def _err(code: str, message: str, **extra: Any) -> Dict[str, Any]:
    return {"status": "error", "error": code, "message": message, **extra}


# --------------------------------------------------------------------------
# 1. search_products
# --------------------------------------------------------------------------
@tool
async def search_products(
    query: str,
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
    category: Optional[str] = None,
) -> Command:
    """Search the product catalog by name, SKU/code, or a natural description.

    Use this FIRST for any request that names or describes a product. Returns
    one of three statuses:
      - "selected": one clearly-best match; it is now the selected product.
      - "needs_clarification": several plausible matches. The result contains
        the question and the numbered options. Show those options to the user
        and ask only that question.
      - "no_results": nothing matched; suggests alternatives.

    Args:
        query: what the user asked for, e.g. "hex bolt m12 50" or "FST-HB-M12X50".
        category: optional category filter (e.g. "Fasteners"); omit unless the user named one.
    """
    gw, searcher = get_services()
    q = (query or "").strip()
    if not q:
        return Command(update={"messages": [_msg(
            _err("empty_query", "Tell me what you are looking for (a product name, SKU or description)."),
            tool_call_id, "search_products")]})

    note = None
    cat = None
    if category:
        cat = gw.resolve_category(category)
        if cat is None:
            note = f"Category '{category}' not recognised; searched all categories."

    # The agent's event loop must not be blocked by ranking; run it off-loop.
    outcome = await asyncio.to_thread(searcher.decide, q, cat)

    rows = {h.id: gw.get(h.id) for h in outcome.hits}
    update: Dict[str, Any] = {}

    if outcome.status == "selected":
        row = rows[outcome.chosen]
        payload = {
            "status": "selected",
            "message": f"Matched '{row['name']}' with high confidence.",
            "confidence": round(outcome.confidence, 2),
            "product": detail(row),
            "already_in_shortlist": _qty_in_shortlist(state, row["id"]),
        }
        update = {"selected_product": row, "seen_ids": [row["id"]]}

    elif outcome.status == "needs_clarification":
        options = []
        for n, h in enumerate(outcome.hits, 1):
            r = rows[h.id]
            opt = {"n": n, **brief(r), "score": round(h.score, 2)}
            opt["code"] = _clean_code(opt["code"])
            # Two catalog rows can share a display name ("Cable Gland PG16" x2);
            # a short description lead is what lets the user tell them apart.
            opt["about"] = r["description"][:70].rstrip(" ,.;") 
            options.append(opt)
        many = len(options) > 1
        payload = {
            "status": "needs_clarification",
            "confidence": round(outcome.confidence, 2),
            "question": (
                f"I found {len(options)} possible matches for '{q}'. Which one do you mean?"
                if many else f"I found one possible match for '{q}'. Is this the one you mean?"
            ),
            "options": options,
        }
        update = {
            "pending_choices": [{"n": o["n"], "id": o["id"], "name": o["name"], "code": o["code"], "q": q}
                                for o in options],
            "seen_ids": [o["id"] for o in options],
        }

    else:
        payload = {
            "status": "no_results",
            "message": f"I couldn't find anything matching '{q}'. Try the product type (e.g. 'safety helmet'), "
                       "a SKU/code, or a size/rating, or browse a category.",
            "categories": gw.categories(),
        }

    if note:
        payload["note"] = note
    update["messages"] = [_msg(payload, tool_call_id, "search_products")]
    return Command(update=update)


def _search_products_sync(**kwargs: Any) -> Command:
    """Sync entry point so ``agent.invoke`` works too; the async one is canonical."""
    return asyncio.run(search_products.coroutine(**kwargs))


search_products.func = _search_products_sync


# --------------------------------------------------------------------------
# 2. get_product_details
# --------------------------------------------------------------------------
@tool
def get_product_details(
    product_id: str,
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Union[Command, Dict[str, Any]]:
    """Get the full record for one product by its id (e.g. "P-0001").

    Call this after the user picks one of the options from a
    needs_clarification result, or when they give a product id. The id must
    be one returned by search_products or typed by the user -- never guess one.
    The product becomes the selected product.
    """
    gw, _ = get_services()
    pid = (product_id or "").strip()
    try:
        row = gw.get(pid)
    except ProductNotFound:
        close = [{"id": i, "name": gw.get(i)["name"]} for i in gw.suggest_ids(pid)]
        return _err("product_not_found", f"No product with id '{pid}'.",
                    did_you_mean=close, hint="Use search_products to find the right product.")
    if not is_grounded(state, row["id"]):
        return _err("ungrounded_id",
                    f"'{row['id']}' did not come from a search result or from the user. "
                    "Run search_products first and use an id it returned.")
    payload = {"status": "ok", "product": detail(row),
               "already_in_shortlist": _qty_in_shortlist(state, row["id"])}
    update: Dict[str, Any] = {
        "selected_product": row,
        "seen_ids": [row["id"]],
        "messages": [_msg(payload, tool_call_id, "get_product_details")],
    }
    # picking one option resolves the whole clarification it came from
    group = next((c["q"] for c in _state_get(state, "pending_choices", []) if c["id"] == row["id"]), None)
    if group is not None:
        update["pending_choices"] = {RESOLVE: group}
    return Command(update=update)


# --------------------------------------------------------------------------
# 3. add_to_shortlist
# --------------------------------------------------------------------------
def _parse_quantity(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r"\d+(\.0+)?", value):
            return None
        value = float(value)
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    if isinstance(value, int) and 0 < value <= MAX_LINE_QUANTITY:
        return value
    return None


@tool
def add_to_shortlist(
    product_id: str,
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
    quantity: Union[int, float, str] = 1,
    replace_existing: bool = False,
) -> Union[Command, Dict[str, Any]]:
    """Add a product to the user's shortlist.

    Adding a product that is already on the list increases its quantity.
    Use the id returned by search_products / get_product_details; never
    invent an id. For "add 5 of A and 3 of B", call this once per product.

    Args:
        product_id: id such as "P-0001".
        quantity: whole number >= 1. Use 1 only if the user gave no quantity.
        replace_existing: True only when the user asks to start a NEW list
            containing just this item (clears everything already there).
    """
    gw, _ = get_services()
    qty = _parse_quantity(quantity)
    if qty is None:
        return _err("invalid_quantity",
                    f"'{quantity}' is not a valid quantity. Use a whole number from 1 to {MAX_LINE_QUANTITY}.")
    pid = (product_id or "").strip()
    try:
        row = gw.get(pid)
    except ProductNotFound:
        close = [{"id": i, "name": gw.get(i)["name"]} for i in gw.suggest_ids(pid)]
        return _err("product_not_found", f"No product with id '{pid}', so nothing was added.",
                    did_you_mean=close, hint="Search for the product first.")
    pid = row["id"]
    if not is_grounded(state, pid):
        return _err("ungrounded_id",
                    f"'{pid}' did not come from a search result or from the user, so nothing was added. "
                    "Run search_products and use an id it returned.")
    if pid in {c["id"] for c in _state_get(state, "pending_choices", [])}:
        return _err("clarification_pending",
                    f"'{pid}' was one of several options the user has not chosen between yet, so "
                    "nothing was added. Once they pick, call get_product_details with the chosen id, then add.")

    warnings: List[str] = []
    if row["price"] is None:
        warnings.append("No price on record (it may be under review); the total will exclude this line.")
    stock = row["stock"]
    if stock is None:
        warnings.append("Stock level unknown.")
    elif stock == 0:
        warnings.append("Currently out of stock.")
    elif qty > stock:
        warnings.append(f"Only {stock} in stock.")
    if "discontinued" in row["description"].lower():
        warnings.append("Listed as a discontinued line.")

    item = {"id": pid, "code": _clean_code(row["code"]), "name": row["name"],
            "price": row["price"], "currency": row["currency"], "uom": row["uom"], "quantity": qty}
    payload = {"status": "added", "item": {k: item[k] for k in ("id", "name", "quantity", "uom")}}
    if replace_existing:
        payload["note"] = "Started a new shortlist; previous items were cleared."
    if warnings:
        payload["warnings"] = warnings
    return Command(update={
        "shortlist": {REPLACE: [item]} if replace_existing else [item],
        "messages": [_msg(payload, tool_call_id, "add_to_shortlist")],
    })


# --------------------------------------------------------------------------
# 4. get_shortlist
# --------------------------------------------------------------------------
@tool
def get_shortlist(
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Dict[str, Any]:
    """Show the current shortlist: each line's quantity, unit price and line
    total, plus the overall total. Use this whenever the user asks what is on
    their list or for a total; never add up prices yourself."""
    lines_in = _state_get(state, "shortlist", []) or []
    if not lines_in:
        return {"status": "empty", "message": "The shortlist is empty. Search for a product to add one."}
    lines, total, unpriced, units = [], 0.0, 0, 0
    for l in lines_in:
        qty = int(l["quantity"])
        units += qty
        price = l.get("price")
        line_total = round(price * qty, 2) if price is not None else None
        if line_total is None:
            unpriced += 1
        else:
            total += line_total
        lines.append({"id": l["id"], "name": l["name"], "qty": qty, "uom": l["uom"],
                      "unit_price": price, "line_total": line_total})
    currency = lines_in[0].get("currency", "MYR")
    out = {"status": "ok", "line_count": len(lines), "total_units": units,
           "currency": currency, "total": round(total, 2)}
    if unpriced:
        out["total_is_partial"] = True
        out["unpriced_lines"] = unpriced
    out["lines"] = lines
    return fit_payload(out)


ALL_TOOLS = [search_products, get_product_details, add_to_shortlist, get_shortlist]
