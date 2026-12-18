# Ambiguous search -> clarification -> selection

> I had no API key when I recorded this, so the assistant is a scripted stand-in: I wrote the tool calls and the wording myself and replay them. The graph, tools, reducers, middleware and error handling are the real code. It shows my code working, not how a real LLM behaves.

**What I'm showing:** 'cable gland pg16' matches two real products with the same display name, so my search returns the question and options instead of guessing. The reply ('the brass one') picks one, and I then call get_product_details and add it.

**User:** I need a cable gland pg16

- tool call: `search_products(query='cable gland pg16')`
  - result `search_products` (844 chars): `{"status": "needs_clarification", "confidence": 0.04, "question": "I found 3 possible matches for 'cable gland pg16'. Which one do you mean?", "options": [{"n": 1, "id": "P-0017", "code": "CBL-GLD-PG16", "name": "Cable Gland PG16", "price": 1.3, "currency": "MYR", "uom": "PCS", "stock": 700, "score": 1.13, "about": "Nylon cable gland, PG16 thread, IP68 when correctly torqued"}, {"n": 2, "id": "P-0018", "code": "CBL-GLD-PG16-BR", "name": "Cable Gland PG16", "price": 1.55, "currency": "MYR", "uom": "PCS", "stock": 350, "score": 1.12, "about": "Brass cable gland, PG16 thread, nickel plated, IP68"}, {"n": 3, "id": "P-0020", "code": "CBL-TRK-25X16", "name": "Cable Trunking 25 x 16mm", "price": 4.5, "currency": "MYR", "uom": "MTR", "stock": 340, "score": 0.22, "about": "Self-adhesive PVC cable trunking with clip-on lid, 2 metre length"}]}`

**Assistant:** I found 3 possible matches for 'cable gland pg16'. Which one do you mean?
1. Cable Gland PG16 [CBL-GLD-PG16] - Nylon cable gland, PG16 thread, IP68 when correctly torqued - 1.3 MYR/PCS, stock 700
2. Cable Gland PG16 [CBL-GLD-PG16-BR] - Brass cable gland, PG16 thread, nickel plated, IP68 - 1.55 MYR/PCS, stock 350
3. Cable Trunking 25 x 16mm [CBL-TRK-25X16] - Self-adhesive PVC cable trunking with clip-on lid, 2 metre length - 4.5 MYR/MTR, stock 340


_state after turn:_ {"selected_product": null, "shortlist": [], "pending_choices": ["P-0017", "P-0018", "P-0020"]}

---

**User:** the brass one, add 4

- tool call: `get_product_details(product_id='P-0018')`
  - result `get_product_details` (291 chars): `{"status": "ok", "product": {"id": "P-0018", "code": "CBL-GLD-PG16-BR", "name": "Cable Gland PG16", "category": "Cables & Wiring", "price": 1.55, "currency": "MYR", "uom": "PCS", "stock": 350, "description": "Brass cable gland, PG16 thread, nickel plated, IP68."}, "already_in_shortlist": 0}`
- tool call: `add_to_shortlist(product_id='P-0018', quantity=4)`
  - result `add_to_shortlist` (102 chars): `{"status": "added", "item": {"id": "P-0018", "name": "Cable Gland PG16", "quantity": 4, "uom": "PCS"}}`

**Assistant:** Selected Cable Gland PG16 (brass, CBL-GLD-PG16-BR) and added 4 to your shortlist.


_state after turn:_ {"selected_product": "P-0018", "shortlist": [["P-0018", 4]], "pending_choices": []}

---

