from agent.state import REPLACE, add_shortlist_items as r, merge_unique


def item(i, q=1, **kw):
    return {"id": i, "name": i, "price": 1.0, "uom": "PCS", "quantity": q, **kw}


def test_append_and_sum():
    s = r(None, [item("A", 5)])
    s = r(s, [item("B", 3)])
    s = r(s, [item("A", 2)])
    assert [(l["id"], l["quantity"]) for l in s] == [("A", 7), ("B", 3)]


def test_duplicates_inside_one_update_are_folded():
    assert [(l["id"], l["quantity"]) for l in r([], [item("A", 1), item("A", 4)])] == [("A", 5)]


def test_replace_clears_and_resets():
    s = r(None, [item("A", 5), item("B", 1)])
    assert [(l["id"], l["quantity"]) for l in r(s, {REPLACE: [item("C", 2)]})] == [("C", 2)]
    assert r(s, {REPLACE: []}) == []
    assert r(s, {REPLACE: None}) == []


def test_none_is_noop_and_inputs_not_mutated():
    s = [item("A", 1)]
    assert r(s, None) is s
    out = r(s, [item("A", 9)])
    assert s[0]["quantity"] == 1 and out[0]["quantity"] == 10


def test_bad_items_are_dropped_not_fatal():
    out = r([], [item("A", 0), item("B", -1), item("C", True), {"name": "no id"}, item("D", 2)])
    assert [l["id"] for l in out] == ["D"]


def test_merge_unique_keeps_order():
    assert merge_unique(["a", "b"], ["b", "c"]) == ["a", "b", "c"]
