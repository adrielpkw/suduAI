"""Middleware wrapping every model call.

``CatalogContextMiddleware`` re-states the live session state to the model on
each call, because the model otherwise has to infer it from a long transcript:

* if a clarification is pending, it lists the exact options and restates the
  rule that the tool already asked the question (this is the only mechanism, in
  addition to the prompt, that keeps the model from inventing its own
  follow-up questions);
* the selected product and a one-line shortlist summary.

It only appends to the system prompt for that single call; nothing is written
to state.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware, ModelRequest
from langchain.agents.middleware.types import ModelResponse


def build_context_block(state: Any) -> str:
    get = state.get if hasattr(state, "get") else (lambda k, d=None: getattr(state, k, d))
    lines = []
    pending = get("pending_choices") or []
    if pending:
        latest = pending[-1].get("q")  # the most recent clarification
        group = [c for c in pending if c.get("q") == latest]
        opts = "; ".join(f"{c['n']}) {c['id']} {c['name']} [{c['code']}]" for c in group)
        lines.append(
            f"PENDING CLARIFICATION for '{latest}'. The search tool has already asked the user which "
            f"product they mean. Options: {opts}. If the user's latest message answers it, call "
            "get_product_details with the id of the option they chose (if the answer is unclear, "
            "re-show these options). Ask no question of your own. If the user has moved on to "
            "something else, ignore this and handle their new request."
        )
    sel = get("selected_product")
    if sel:
        lines.append(f"Selected product: {sel['id']} {sel['name']}.")
    sl = get("shortlist") or []
    if sl:
        lines.append(
            f"Shortlist: {len(sl)} line(s), {sum(l['quantity'] for l in sl)} unit(s). "
            "Use get_shortlist for details or totals."
        )
    if not lines:
        return ""
    return "\n\n[Live session state - maintained by the tools]\n" + "\n".join(lines)


class CatalogContextMiddleware(AgentMiddleware):
    def _augment(self, request: ModelRequest) -> ModelRequest:
        block = build_context_block(request.state)
        if not block:
            return request
        return request.override(system_prompt=(request.system_prompt or "") + block)

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        return handler(self._augment(request))

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ) -> ModelResponse:
        return await handler(self._augment(request))
