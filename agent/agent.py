"""Agent assembly: create_agent + tools + state + middleware."""

from __future__ import annotations

import os
from typing import Any

from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver

from .middleware import CatalogContextMiddleware
from .prompts import SYSTEM_PROMPT
from .state import AgentState
from .tools import ALL_TOOLS

DEFAULT_MODEL = "claude-haiku-5-5"


def default_model() -> Any:
    """ChatAnthropic from env. Override the model with CATALOG_AGENT_MODEL."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Set it, or pass your own chat model to "
            "build_agent(model=...). (demo/run_demo.py works without a key.)"
        )
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model=os.environ.get("CATALOG_AGENT_MODEL", DEFAULT_MODEL), temperature=0)


def build_agent(model: Any = None, *, checkpointer: Any = None):
    """Compile the agent. Use ``await agent.ainvoke(..., config={"configurable": {"thread_id": ...}})``
    (search_products is async, so use the async API)."""
    return create_agent(
        model=model or default_model(),
        tools=ALL_TOOLS,
        system_prompt=SYSTEM_PROMPT,
        middleware=[CatalogContextMiddleware()],
        state_schema=AgentState,
        checkpointer=checkpointer or InMemorySaver(),
        name="catalog_agent",
    )
