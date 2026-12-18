# Error cases handled gracefully

> I had no API key when I recorded this, so the assistant is a scripted stand-in: I wrote the tool calls and the wording myself and replay them. The graph, tools, reducers, middleware and error handling are the real code. It shows my code working, not how a real LLM behaves.

**What I'm showing:** Three failures, none of which changes the shortlist: an invalid quantity, a product id that does not exist, and an id the model made up without searching (rejected as ungrounded). In the last turn I recover by searching, then adding.

**User:** add 0 of FST-HB-M12X50

- tool call: `search_products(query='FST-HB-M12X50')`
  - result `search_products` (392 chars): `{"status": "selected", "message": "Matched 'Hex Bolt M12 x 50mm' with high confidence.", "confidence": 1.0, "product": {"id": "P-0001", "code": "FST-HB-M12X50", "name": "Hex Bolt M12 x 50mm", "category": "Fasteners", "price": 1.85, "currency": "MYR", "uom": "PCS", "stock": 420, "description": "Grade 8.8 zinc-plated hexagon head bolt, coarse thread, 50mm shank."}, "already_in_shortlist": 0}`
- tool call: `add_to_shortlist(product_id='P-0001', quantity=0)`
  - result `add_to_shortlist` (126 chars): `{"status": "error", "error": "invalid_quantity", "message": "'0' is not a valid quantity. Use a whole number from 1 to 9999."}`

**Assistant:** Nothing was added. '0' is not a valid quantity. Use a whole number from 1 to 9999.


_state after turn:_ {"selected_product": "P-0001", "shortlist": [], "pending_choices": []}

---

**User:** then add P-9999

- tool call: `add_to_shortlist(product_id='P-9999', quantity=1)`
  - result `add_to_shortlist` (175 chars): `{"status": "error", "error": "product_not_found", "message": "No product with id 'P-9999', so nothing was added.", "did_you_mean": [], "hint": "Search for the product first."}`

**Assistant:** No product with id 'P-9999', so nothing was added.


_state after turn:_ {"selected_product": "P-0001", "shortlist": [], "pending_choices": []}

---

**User:** add 2 flexible cables

- tool call: `add_to_shortlist(product_id='P-0014', quantity=2)`
  - result `add_to_shortlist` (189 chars): `{"status": "error", "error": "ungrounded_id", "message": "'P-0014' did not come from a search result or from the user, so nothing was added. Run search_products and use an id it returned."}`
- tool call: `search_products(query='flexible cable')`
  - result `search_products` (397 chars): `{"status": "selected", "message": "Matched 'Flexible Cable 0.75mm' with high confidence.", "confidence": 0.78, "product": {"id": "P-0014", "code": "CBL-FLX-075", "name": "Flexible Cable 0.75mm", "category": "Cables & Wiring", "price": 0.9, "currency": "MYR", "uom": "MTR", "stock": 4100, "description": "Multi-strand flexible PVC cable for appliance and panel wiring."}, "already_in_shortlist": 0}`
- tool call: `add_to_shortlist(product_id='P-0014', quantity=2)`
  - result `add_to_shortlist` (107 chars): `{"status": "added", "item": {"id": "P-0014", "name": "Flexible Cable 0.75mm", "quantity": 2, "uom": "MTR"}}`

**Assistant:** That id was rejected because I had not searched for it. I searched, matched Flexible Cable 0.75mm [CBL-FLX-075] and added 2 x to your shortlist.


_state after turn:_ {"selected_product": "P-0014", "shortlist": [["P-0014", 2]], "pending_choices": []}

---

