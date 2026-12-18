"""Whole-graph tests: real create_agent graph, real tools/reducers/middleware,
scripted (non-LLM) model."""
import json

from agent.scripted_model import ai, call
from agent.tools import RESULT_LIMIT, fit_payload, get_services, dumps
from tests.conftest import converse, run, tool_messages


def last_json(result, name):
    return json.loads(tool_messages(result, name)[-1].content)


def test_clarification_then_selection_then_add(make_agent):
    agent, model = make_agent([
        ai("", call("search_products", query="cable gland pg16")),
        ai("Which one?"),
        ai("", call("get_product_details", product_id="P-0018")),
        ai("", call("add_to_shortlist", product_id="P-0018", quantity=4)),
        ai("added"),
    ])
    r1 = run(converse(agent, "I need a cable gland pg16"))
    assert last_json(r1, "search_products")["status"] == "needs_clarification"
    assert {"P-0017", "P-0018"} <= {c["id"] for c in r1["pending_choices"]}
    r2 = run(converse(agent, "the brass one", thread="t"))
    assert r2["selected_product"]["id"] == "P-0018" and not r2["pending_choices"]
    assert r2["shortlist"][0]["quantity"] == 4
    # the middleware told the model about the pending clarification on the 2nd turn
    assert any("PENDING CLARIFICATION" in s for s in model.seen_system_prompts)


def test_state_across_turns_merges_quantities(make_agent):
    agent, _ = make_agent([
        ai("", call("search_products", query="FST-HB-M12X50")),
        ai("", call("add_to_shortlist", product_id="P-0001", quantity=5)),
        ai("ok"),
        ai("", call("add_to_shortlist", product_id="P-0001", quantity=3)),
        ai("", call("get_shortlist")),
        ai("ok"),
    ])
    run(converse(agent, "add 5 FST-HB-M12X50"))
    r = run(converse(agent, "3 more of the same"))
    assert [(l["id"], l["quantity"]) for l in r["shortlist"]] == [("P-0001", 5 + 3)]
    v = last_json(r, "get_shortlist")
    assert v["lines"][0]["qty"] == 8 and v["total"] == round(8 * 1.85, 2)


def test_batch_in_one_turn_uses_reducer(make_agent):
    agent, _ = make_agent([
        ai("", call("search_products", query="FST-HB-M12X50"), call("search_products", query="hex nut m12")),
        ai("", call("add_to_shortlist", product_id="P-0001", quantity=5),
               call("add_to_shortlist", product_id="P-0004", quantity=3),
               call("add_to_shortlist", product_id="P-0001", quantity=1)),
        ai("done"),
    ])
    r = run(converse(agent, "add 5 hex bolts FST-HB-M12X50 and 3 hex nut m12"))
    assert {l["id"]: l["quantity"] for l in r["shortlist"]} == {"P-0001": 6, "P-0004": 3}


def test_error_cases_are_graceful_and_do_not_touch_state(make_agent):
    agent, _ = make_agent([
        ai("", call("search_products", query="FST-HB-M12X50")),
        ai("", call("add_to_shortlist", product_id="P-0001", quantity=0),
               call("add_to_shortlist", product_id="P-0001", quantity=-3),
               call("add_to_shortlist", product_id="P-0001", quantity="two"),
               call("add_to_shortlist", product_id="P-0001", quantity=2.5),
               call("add_to_shortlist", product_id="P-9999", quantity=1)),
        ai("sorry"),
    ])
    r = run(converse(agent, "add 0 of FST-HB-M12X50"))
    msgs = [json.loads(m.content) for m in tool_messages(r, "add_to_shortlist")]
    assert [m["error"] for m in msgs] == ["invalid_quantity"] * 4 + ["product_not_found"]
    assert not r.get("shortlist")


def test_invented_id_is_rejected_even_when_it_exists(make_agent):
    agent, _ = make_agent([
        ai("", call("add_to_shortlist", product_id="P-0014", quantity=1)),  # real id, never surfaced
        ai("", call("get_product_details", product_id="P-0014")),
        ai("no"),
    ])
    r = run(converse(agent, "add a flexible cable"))
    errs = [json.loads(m.content)["error"] for m in tool_messages(r)]
    assert errs == ["ungrounded_id", "ungrounded_id"] and not r.get("shortlist")


def test_user_typed_id_is_grounded(make_agent):
    agent, _ = make_agent([ai("", call("add_to_shortlist", product_id="P-0014", quantity=2)), ai("ok")])
    r = run(converse(agent, "add 2 of P-0014 please"))
    assert r["shortlist"][0]["id"] == "P-0014"


def test_cannot_add_an_option_the_user_has_not_chosen(make_agent):
    agent, _ = make_agent([
        ai("", call("search_products", query="cable gland pg16")),
        ai("", call("add_to_shortlist", product_id="P-0018", quantity=1)),  # guessed the first option
        ai("ok"),
    ])
    r = run(converse(agent, "add a cable gland pg16"))
    assert json.loads(tool_messages(r, "add_to_shortlist")[0].content)["error"] == "clarification_pending"
    assert not r.get("shortlist")


def test_batch_with_one_ambiguous_item_adds_the_clear_one_only(make_agent):
    agent, _ = make_agent([
        ai("", call("search_products", query="FST-HN-M12"), call("search_products", query="cable gland pg16")),
        ai("", call("add_to_shortlist", product_id="P-0004", quantity=5),
               call("add_to_shortlist", product_id="P-0017", quantity=3)),
        ai("asked which gland"),
    ])
    r = run(converse(agent, "add 5 FST-HN-M12 and 3 cable gland pg16"))
    assert [(l["id"], l["quantity"]) for l in r["shortlist"]] == [("P-0004", 5)]
    assert {"P-0017", "P-0018"} <= {c["id"] for c in r["pending_choices"]}


def test_replace_existing_resets_list(make_agent):
    agent, _ = make_agent([
        ai("", call("search_products", query="FST-HB-M12X50"), call("search_products", query="FST-HN-M12")),
        ai("", call("add_to_shortlist", product_id="P-0001", quantity=5)),
        ai("", call("add_to_shortlist", product_id="P-0004", quantity=2, replace_existing=True)),
        ai("ok"),
    ])
    r = run(converse(agent, "FST-HB-M12X50 and FST-HN-M12; start a new list with the nut"))
    assert [(l["id"], l["quantity"]) for l in r["shortlist"]] == [("P-0004", 2)]


def test_every_tool_result_fits_2000_chars_for_every_product(make_agent):
    gw, _ = get_services()
    ids = gw.ids
    steps = [ai("", *[call("get_product_details", product_id=i) for i in ids]), ai("ok")]
    agent, _ = make_agent(steps)
    r = run(converse(agent, "details for " + " ".join(ids)))
    contents = [m.content for m in tool_messages(r, "get_product_details")]
    assert len(contents) == len(ids)
    assert max(map(len, contents)) <= RESULT_LIMIT
    big = next(json.loads(c) for c in contents if "P-0061" in c)
    assert big["product"]["id"] == "P-0061" and big["product"]["price"] == 88.0  # decision fields survive
    assert "description_truncated" in big.get("notes", [])


def test_fit_payload_trims_long_shortlist_but_keeps_totals():
    lines = [{"id": f"P-{i:04d}", "name": "x" * 40, "qty": 1, "uom": "PCS", "unit_price": 1.0, "line_total": 1.0} for i in range(60)]
    out = fit_payload({"status": "ok", "total": 60.0, "lines": lines})
    assert len(dumps(out)) <= RESULT_LIMIT and out["total"] == 60.0 and out["omitted_lines"] > 0


def test_unpriced_line_marks_total_partial(make_agent):
    agent, _ = make_agent([ai("", call("search_products", query="Safety Boots Size 7")),
                           ai("", call("add_to_shortlist", product_id="P-0053", quantity=1)),
                           ai("", call("get_shortlist")), ai("ok")])
    r = run(converse(agent, "add safety boots size 7"))
    v = last_json(r, "get_shortlist")
    assert v["total_is_partial"] and v["unpriced_lines"] == 1
    assert any("No price" in w for w in json.loads(tool_messages(r, "add_to_shortlist")[0].content)["warnings"])
