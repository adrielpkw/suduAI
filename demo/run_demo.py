"""Run the demo conversations and write transcripts to demo/transcripts/.

    python -m demo.run_demo            # scripted stand-in model, no API key needed
    python -m demo.run_demo --live     # real model (needs ANTHROPIC_API_KEY)

IMPORTANT: without --live the "assistant" is demo/scripted_model.py, i.e. every
model decision (which tool, which arguments, what to say) was written by hand
and is replayed. That exercises the REAL graph, tools, reducers, middleware and
error paths -- not the language model's judgement. --live runs the same user
turns against a real model and writes demo/transcripts/live_*.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from agent import build_agent
from agent.scripted_model import ScriptedChatModel, ai, call

OUT = Path(__file__).resolve().parent / "transcripts"


# ------------------------------------------------------------ scripted text
def last_tool_json(msgs, name=None):
    for m in reversed(msgs):
        if m.type == "tool" and (name is None or m.name == name):
            return json.loads(m.content)
    return {}


def say_options(msgs):
    r = last_tool_json(msgs, "search_products")
    if r["status"] == "selected":
        p = r["product"]
        return ai(f"I matched {p['name']} [{p['code']}] - {p['price']} {p['currency']}/{p['uom']}, stock {p['stock']}.")
    if r["status"] == "no_results":
        return ai(r["message"])
    lines = [r["question"]]
    for o in r["options"]:
        price = f"{o['price']} {o['currency']}/{o['uom']}" if o["price"] is not None else "price n/a"
        lines.append(f"{o['n']}. {o['name']} [{o['code']}] - {o['about']} - {price}, stock {o['stock']}")
    return ai("\n".join(lines))


def say(text):
    return ai(text)


def say_view(msgs):
    r = last_tool_json(msgs, "get_shortlist")
    lines = ["Your shortlist:"]
    for l in r["lines"]:
        lines.append(f"- {l['qty']} x {l['name']} @ {l['unit_price']} = {l['line_total']}")
    lines.append(f"Total: {r['total']} {r['currency']} ({r['total_units']} units)")
    return ai("\n".join(lines))


def say_error(msgs):
    r = last_tool_json(msgs, "add_to_shortlist")
    msg = r["message"]
    return ai(msg if "nothing was added" in msg.lower() else f"Nothing was added. {msg}")


SCENARIOS = {
    "1_ambiguous_search": {
        "title": "Ambiguous search -> clarification -> selection",
        "note": "'cable gland pg16' matches two real products with the same display name, so my search "
                "returns the question and options instead of guessing. The reply ('the brass one') picks one, "
                "and I then call get_product_details and add it.",
        "turns": [
            ("I need a cable gland pg16", [
                ai("", call("search_products", query="cable gland pg16")), say_options]),
            ("the brass one, add 4", [
                ai("", call("get_product_details", product_id="P-0018")),
                ai("", call("add_to_shortlist", product_id="P-0018", quantity=4)),
                say("Selected Cable Gland PG16 (brass, CBL-GLD-PG16-BR) and added 4 to your shortlist.")]),
        ],
    },
    "2_state_across_turns": {
        "title": "State across turns -> quantities merged",
        "note": "I add items over several messages. The 2 extra bolts merge into the existing line "
                "(5 + 2 = 7), and get_shortlist reads the state, not the catalog, for the total.",
        "turns": [
            ("add 5 of FST-HB-M12X50", [
                ai("", call("search_products", query="FST-HB-M12X50")),
                ai("", call("add_to_shortlist", product_id="P-0001", quantity=5)),
                say("Added 5 x Hex Bolt M12 x 50mm.")]),
            ("add 3 hex nuts, FST-HN-M12", [
                ai("", call("search_products", query="FST-HN-M12")),
                ai("", call("add_to_shortlist", product_id="P-0004", quantity=3)),
                say("Added 3 x Hex Nut M12.")]),
            ("2 more of the first bolt", [
                ai("", call("add_to_shortlist", product_id="P-0001", quantity=2)),
                say("Added 2 more Hex Bolt M12 x 50mm.")]),
            ("what's on my list?", [ai("", call("get_shortlist")), say_view]),
        ],
    },
    "3_error_handling": {
        "title": "Error cases handled gracefully",
        "note": "Three failures, none of which changes the shortlist: an invalid quantity, a product id that "
                "does not exist, and an id the model made up without searching (rejected as ungrounded). "
                "In the last turn I recover by searching, then adding.",
        "turns": [
            ("add 0 of FST-HB-M12X50", [
                ai("", call("search_products", query="FST-HB-M12X50")),
                ai("", call("add_to_shortlist", product_id="P-0001", quantity=0)),
                say_error]),
            ("then add P-9999", [
                ai("", call("add_to_shortlist", product_id="P-9999", quantity=1)), say_error]),
            ("add 2 flexible cables", [  # the 'model' tries an id it never saw
                ai("", call("add_to_shortlist", product_id="P-0014", quantity=2)),
                ai("", call("search_products", query="flexible cable")),
                ai("", call("add_to_shortlist", product_id="P-0014", quantity=2)),
                say("My first attempt was rejected because that id had not come from a search. I searched, "
                    "matched Flexible Cable 0.75mm [CBL-FLX-075] and added 2 x Flexible Cable 0.75mm.")]),
        ],
    },
    "4_bonus_batch": {
        "title": "Bonus: batch operation, 'add 5 of A and 3 of B' in one turn",
        "note": "One message, three add calls (the bolt appears twice). The reducer merges the bolt to 6 "
                "without losing the nuts.",
        "turns": [
            ("add 5 of FST-HB-M12X50 and 3 of FST-HN-M12 and another 1 of the bolt", [
                ai("", call("search_products", query="FST-HB-M12X50"), call("search_products", query="FST-HN-M12")),
                ai("", call("add_to_shortlist", product_id="P-0001", quantity=5),
                       call("add_to_shortlist", product_id="P-0004", quantity=3),
                       call("add_to_shortlist", product_id="P-0001", quantity=1)),
                ai("", call("get_shortlist")), say_view]),
        ],
    },
}


# ------------------------------------------------------------ transcript
def render_turn(user, new_msgs, state_after):
    out = [f"**User:** {user}", ""]
    for m in new_msgs:
        if m.type == "ai":
            for tc in m.tool_calls:
                out.append(f"- tool call: `{tc['name']}({', '.join(f'{k}={v!r}' for k, v in tc['args'].items())})`")
            if m.content:
                out.append(f"\n**Assistant:** {m.content}\n")
        elif m.type == "tool":
            out.append(f"  - result `{m.name}` ({len(m.content)} chars): `{m.content}`")
    sl = state_after.get("shortlist") or []
    out.append("")
    out.append("_state after turn:_ " + json.dumps({
        "selected_product": (state_after.get("selected_product") or {}).get("id"),
        "shortlist": [(l["id"], l["quantity"]) for l in sl],
        "pending_choices": [c["id"] for c in state_after.get("pending_choices") or []],
    }))
    return "\n".join(out)


async def run_scenario(key, sc, live):
    steps = [s for _, ss in sc["turns"] for s in ss]
    model = None if live else ScriptedChatModel(steps=steps, seen_system_prompts=[])
    agent = build_agent(model)
    cfg = {"configurable": {"thread_id": key}}
    parts = [f"# {sc['title']}", "",
             ("> Live model run." if live else
              "> I had no API key when I recorded this, so the assistant is a scripted stand-in: I wrote the "
              "tool calls and the wording myself and replay them. The graph, tools, reducers, middleware and "
              "error handling are the real code. It shows my code working, not how a real LLM behaves."),
             "", f"**What I'm showing:** {sc['note']}", ""]
    seen = 0
    for user, _ in sc["turns"]:
        res = await agent.ainvoke({"messages": [("user", user)]}, config=cfg)
        new = res["messages"][seen:]  # everything added during this turn
        seen = len(res["messages"])
        parts += [render_turn(user, [m for m in new if m.type != "human"], res), "", "---", ""]
    return "\n".join(parts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--only")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    for key, sc in SCENARIOS.items():
        if args.only and args.only not in key:
            continue
        text = asyncio.run(run_scenario(key, sc, args.live))
        path = OUT / (("live_" if args.live else "") + key + ".md")
        path.write_text(text + "\n", encoding="utf-8")
        print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
