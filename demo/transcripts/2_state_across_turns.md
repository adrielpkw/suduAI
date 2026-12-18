# State across turns -> quantities merged

> I had no API key when I recorded this, so the assistant is a scripted stand-in: I wrote the tool calls and the wording myself and replay them. The graph, tools, reducers, middleware and error handling are the real code. It shows my code working, not how a real LLM behaves.

**What I'm showing:** I add items over several messages. The 2 extra bolts merge into the existing line (5 + 2 = 7), and get_shortlist reads the state, not the catalog, for the total.

**User:** add 5 of FST-HB-M12X50

- tool call: `search_products(query='FST-HB-M12X50')`
  - result `search_products` (392 chars): `{"status": "selected", "message": "Matched 'Hex Bolt M12 x 50mm' with high confidence.", "confidence": 1.0, "product": {"id": "P-0001", "code": "FST-HB-M12X50", "name": "Hex Bolt M12 x 50mm", "category": "Fasteners", "price": 1.85, "currency": "MYR", "uom": "PCS", "stock": 420, "description": "Grade 8.8 zinc-plated hexagon head bolt, coarse thread, 50mm shank."}, "already_in_shortlist": 0}`
- tool call: `add_to_shortlist(product_id='P-0001', quantity=5)`
  - result `add_to_shortlist` (105 chars): `{"status": "added", "item": {"id": "P-0001", "name": "Hex Bolt M12 x 50mm", "quantity": 5, "uom": "PCS"}}`

**Assistant:** Added 5 x Hex Bolt M12 x 50mm.


_state after turn:_ {"selected_product": "P-0001", "shortlist": [["P-0001", 5]], "pending_choices": []}

---

**User:** add 3 hex nuts, FST-HN-M12

- tool call: `search_products(query='FST-HN-M12')`
  - result `search_products` (365 chars): `{"status": "selected", "message": "Matched 'Hex Nut M12' with high confidence.", "confidence": 1.0, "product": {"id": "P-0004", "code": "FST-HN-M12", "name": "Hex Nut M12", "category": "Fasteners", "price": 0.35, "currency": "MYR", "uom": "PCS", "stock": 2400, "description": "Grade 8 zinc-plated hexagon nut to suit M12 coarse thread."}, "already_in_shortlist": 0}`
- tool call: `add_to_shortlist(product_id='P-0004', quantity=3)`
  - result `add_to_shortlist` (97 chars): `{"status": "added", "item": {"id": "P-0004", "name": "Hex Nut M12", "quantity": 3, "uom": "PCS"}}`

**Assistant:** Added 3 x Hex Nut M12.


_state after turn:_ {"selected_product": "P-0004", "shortlist": [["P-0001", 5], ["P-0004", 3]], "pending_choices": []}

---

**User:** 2 more of the first bolt

- tool call: `add_to_shortlist(product_id='P-0001', quantity=2)`
  - result `add_to_shortlist` (105 chars): `{"status": "added", "item": {"id": "P-0001", "name": "Hex Bolt M12 x 50mm", "quantity": 2, "uom": "PCS"}}`

**Assistant:** Added 2 more Hex Bolt M12 x 50mm.


_state after turn:_ {"selected_product": "P-0004", "shortlist": [["P-0001", 7], ["P-0004", 3]], "pending_choices": []}

---

**User:** what's on my list?

- tool call: `get_shortlist()`
  - result `get_shortlist` (316 chars): `{"status": "ok", "line_count": 2, "total_units": 10, "currency": "MYR", "total": 14.0, "lines": [{"id": "P-0001", "name": "Hex Bolt M12 x 50mm", "qty": 7, "uom": "PCS", "unit_price": 1.85, "line_total": 12.95}, {"id": "P-0004", "name": "Hex Nut M12", "qty": 3, "uom": "PCS", "unit_price": 0.35, "line_total": 1.05}]}`

**Assistant:** Your shortlist:
- 7 x Hex Bolt M12 x 50mm @ 1.85 = 12.95
- 3 x Hex Nut M12 @ 0.35 = 1.05
Total: 14.0 MYR (10 units)


_state after turn:_ {"selected_product": "P-0004", "shortlist": [["P-0001", 7], ["P-0004", 3]], "pending_choices": []}

---

