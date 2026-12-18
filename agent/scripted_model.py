"""A deterministic stand-in chat model for demos and tests.

It lets the REAL agent graph (create_agent, ToolNode, reducers, middleware,
tools) run end-to-end without an API key. It is NOT an LLM: each step is a
pre-written function of the conversation so far. Anything that depends on a
real model's judgement (does it obey the system prompt? does it invent a
follow-up question?) is therefore NOT exercised by it. See README.
"""

from __future__ import annotations

import itertools
from typing import Any, Callable, List, Sequence, Union

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

Step = Union[AIMessage, Callable[[List[BaseMessage]], AIMessage]]
_ids = itertools.count(1)


def call(name: str, **args: Any) -> dict:
    return {"name": name, "args": args, "id": f"call_{next(_ids)}", "type": "tool_call"}


def ai(text: str = "", *calls: dict) -> AIMessage:
    return AIMessage(content=text, tool_calls=list(calls))


class ScriptedChatModel(BaseChatModel):
    steps: List[Any]
    cursor: int = 0
    seen_system_prompts: List[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "ScriptedChatModel":
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if self.cursor >= len(self.steps):
            raise RuntimeError("ScriptedChatModel ran out of steps")
        step = self.steps[self.cursor]
        self.cursor += 1
        # record the system prompt the middleware produced for this call
        sys_msgs = [m.content for m in messages if getattr(m, "type", "") == "system"]
        self.seen_system_prompts.append(sys_msgs[0] if sys_msgs else "")
        msg = step(messages) if callable(step) else step
        return ChatResult(generations=[ChatGeneration(message=msg)])
