"""Agent state and its reducers."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Dict, List, Optional

from langchain.agents import AgentState as _LangChainAgentState
from langgraph.graph.message import add_messages

logger = logging.getLogger(__name__)

# An update of the form {REPLACE: [items]} clears the shortlist and resets it
# to ``items`` ([] or None just clears it).
REPLACE = "__replace__"

MAX_LINE_QUANTITY = 9999


def _valid_quantity(value: Any) -> Optional[int]:
    """A positive whole number, or None. bool is not a quantity."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and 0 < value <= MAX_LINE_QUANTITY:
        return value
    return None


def _merge(base: List[Dict[str, Any]], items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    index = {item["id"]: i for i, item in enumerate(base)}
    for raw in items:
        if not isinstance(raw, dict) or not raw.get("id"):
            logger.warning("shortlist reducer: dropped item without id: %r", raw)
            continue
        qty = _valid_quantity(raw.get("quantity", 1))
        if qty is None:
            logger.warning("shortlist reducer: dropped %s, bad quantity %r", raw["id"], raw.get("quantity"))
            continue
        if raw["id"] in index:
            line = base[index[raw["id"]]]
            line["quantity"] = line["quantity"] + qty
        else:
            line = dict(raw)
            line["quantity"] = qty
            index[line["id"]] = len(base)
            base.append(line)
    return base


def add_shortlist_items(
    existing: Optional[List[Dict[str, Any]]],
    new: Any,
) -> Optional[List[Dict[str, Any]]]:
    """Reducer for ``shortlist``.

    * ``new`` is a list of items -> append; if an item with the same ``id`` is
      already present (or repeats inside ``new``) the quantities are summed.
    * ``new`` is ``{REPLACE: items}`` -> discard everything, start from items.
    * ``new`` is None -> no change.

    Never mutates its inputs (LangGraph keeps prior checkpoints). Order is
    first-seen order. Concurrent writes in one superstep (parallel tool calls)
    are applied one after another; additions commute, a REPLACE does not, so
    do not mix REPLACE with other shortlist writes in the same step.
    """
    if new is None:
        return existing
    if isinstance(new, dict) and REPLACE in new:
        return _merge([], list(new[REPLACE] or []))
    if isinstance(new, dict):  # a single bare item
        new = [new]
    base = [dict(line) for line in (existing or [])]
    return _merge(base, list(new))


RESOLVE = "__resolve__"


def last_value(existing: Any, new: Any) -> Any:
    """Reducer for ``selected_product``: parallel searches in one step each
    write it; the last write wins instead of LangGraph raising."""
    return new if new is not None else existing


def merge_pending(existing: Optional[List[Dict[str, Any]]], new: Any) -> List[Dict[str, Any]]:
    """Reducer for ``pending_choices``.

    * list of options -> added (an option with an already-pending id is replaced);
      each option carries ``q`` = the search query that produced it, which is
      what groups the options of one clarification.
    * ``{RESOLVE: q}`` -> every option of that clarification is removed.

    Union semantics (not overwrite) so two ambiguous searches issued in the
    same step both stay pending instead of one silently clobbering the other.
    """
    cur = [dict(c) for c in (existing or [])]
    if new is None:
        return cur
    if isinstance(new, dict) and RESOLVE in new:
        return [c for c in cur if c.get("q") != new[RESOLVE]]
    ids = {c["id"] for c in new}
    return [c for c in cur if c["id"] not in ids] + [dict(c) for c in new]


def merge_unique(existing: Optional[List[str]], new: Optional[List[str]]) -> List[str]:
    """Reducer for ``seen_ids``: ordered union."""
    out = list(existing or [])
    for x in new or []:
        if x not in out:
            out.append(x)
    return out


class AgentState(_LangChainAgentState):
    """Conversation state.

    ``messages``           chat history (add_messages reducer)
    ``selected_product``   the product the user is currently working on
    ``shortlist``          lines {id, code, name, price, currency, uom, quantity}
                           -- custom reducer ``add_shortlist_items``
    ``pending_choices``    options the search tool asked the user to choose
                           between and that no get_product_details call has
                           resolved yet (custom reducer ``merge_pending``)
    ``seen_ids``           ids a search/lookup tool has returned this session
                           (the grounding set for add_to_shortlist)
    """

    messages: Annotated[list, add_messages]
    selected_product: Annotated[Optional[Dict[str, Any]], last_value]
    shortlist: Annotated[Optional[List[Dict[str, Any]]], add_shortlist_items]
    pending_choices: Annotated[List[Dict[str, Any]], merge_pending]
    seen_ids: Annotated[List[str], merge_unique]
