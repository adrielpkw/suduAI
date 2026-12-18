import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from agent import build_agent
from agent.scripted_model import ScriptedChatModel


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def make_agent():
    def _make(steps):
        model = ScriptedChatModel(steps=steps, seen_system_prompts=[])
        return build_agent(model), model
    return _make


async def converse(agent, *user_turns, thread="t"):
    """Send each user turn; returns the final state values."""
    out = None
    for text in user_turns:
        out = await agent.ainvoke({"messages": [("user", text)]},
                                  config={"configurable": {"thread_id": thread}})
    return out


def tool_messages(result, name=None):
    return [m for m in result["messages"] if m.type == "tool" and (name is None or m.name == name)]
