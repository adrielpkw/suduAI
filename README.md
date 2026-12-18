# Product Catalog Research Agent

`langchain.agents.create_agent` agent over the starter-kit catalog: hybrid (keyword + TF-IDF) search with
confidence-based auto-select / clarification, a shortlist with a custom reducer, a model-call middleware,
and an async search tool. Write-up: **WRITEUP.md**. Demo transcripts: **demo/transcripts/**.

## Layout
```
agent/state.py            AgentState + reducers (add_shortlist_items, merge_pending, merge_unique, last_value)
agent/tools.py            search_products (async), get_product_details, add_to_shortlist, get_shortlist
agent/middleware.py       CatalogContextMiddleware (wraps every model call)
agent/agent.py            build_agent() = create_agent(...)
agent/prompts.py          system prompt
agent/services/           CatalogGateway (defensive wrapper), HybridSearcher, text normalisation, thesaurus
agent/scripted_model.py   deterministic stand-in chat model for demos/tests (NOT an LLM)
catalog/ data/ eval/queries.json   starter kit, unmodified (see KIT_CHECKSUMS.txt)
eval/run_eval.py          before/after eval + ablations       scripts/audit_catalog.py   CatalogService audit
tests/                    38 tests                            demo/run_demo.py           transcripts
```

## Setup
```bash
python3 -m venv .venv && source .venv/bin/activate     # Python 3.10+
pip install -r requirements.txt                         # pins matter, see the comment in the file
```

## Run
```bash
pytest -q                          # 38 tests, no API key needed
python -m eval.run_eval            # accuracy table + failing query names (add -v for per-query scores)
python -m scripts.audit_catalog    # the CatalogService findings
python -m demo.run_demo            # regenerate demo/transcripts/*.md with the scripted model
export ANTHROPIC_API_KEY=...       # optional, for a real model (CATALOG_AGENT_MODEL overrides the default)
python -m demo.run_demo --live     # same user turns against a live model -> demo/transcripts/live_*.md
```
Use it in code:
```python
from agent import build_agent
agent = build_agent()            # needs ANTHROPIC_API_KEY, or pass build_agent(model=your_chat_model)
cfg = {"configurable": {"thread_id": "me"}}
await agent.ainvoke({"messages": [("user", "add 5 of FST-HB-M12X50")]}, config=cfg)
```
(`search_products` is async; `agent.invoke` also works through a sync shim.)

## Things to know
* **The demos use a scripted model**: I had no API key when I built this. Everything except the LLM's own decisions
  is real. I have not run `--live`, so I don't know how a real model follows the prompt.
* Tool names follow the brief's section 2 table (`search_products`, `get_product_details`, `add_to_shortlist`, `get_shortlist`).
  `replace_existing` on `add_to_shortlist` is how the reducer's replace signal is reachable from the agent.
* Bonus chosen: batch operations (`demo/transcripts/4_bonus_batch.md`, `tests/test_agent_flows.py::test_batch_*`).
* Keep this repository private (the brief asks that solutions not be public).
