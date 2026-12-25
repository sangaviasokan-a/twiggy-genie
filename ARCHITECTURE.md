# Twiggy Genie — Architecture

This document explains how the system is put together and, more importantly, **why** it is put
together that way. The recurring theme: anything that could let a model or a dataset field make a
decision on the user's behalf is moved into ordinary, testable backend code.

---

## 1. System architecture

### 1.1 Deployment topology

```
                       ┌─────────────────────────────────────┐
   browser ──────────► │  web  (Next.js, :3000)              │
                       │  React Server/Client components     │
                       └───────────────┬─────────────────────┘
                                       │ fetch (JSON + SSE)
                                       │ Authorization: Bearer <jwt>
                       ┌───────────────▼─────────────────────┐
   MCP clients ───────►│  api  (FastAPI, :8000)              │
   Claude / ChatGPT    │  /api/auth  /api/restaurants        │
   Gemini / Inspector  │  /api/cart  /api/orders  /api/chat  │
                       │  /api/eval/token                    │
                       └───────────────┬─────────────────────┘
                                       │
                       ┌───────────────▼─────────────────────┐
                       │  services/  — the domain layer      │
                       │  catalog · safety · eta · cart ·    │
                       │  confirmation · orders · tools      │
                       └───────────────┬─────────────────────┘
                                       │ SQLAlchemy 2.0
                       ┌───────────────▼─────────────────────┐
                       │  PostgreSQL (prod) / SQLite (dev)   │
                       └─────────────────────────────────────┘

   MCP clients ───────► mcp (MCPServer, :8001/mcp)
                        wraps the *same* services/tools.py
```

The API and the MCP server are **separate processes** with separate ports. They share the database
and, critically, the same service layer. That keeps them independently deployable and independently
scalable, while guaranteeing they cannot disagree about what is safe.

### 1.2 Why three services and not one

| Option | Verdict |
| --- | --- |
| Mount MCP inside the FastAPI app | Possible (`streamable_http_app()` is ASGI), but it couples two very different auth models and two lifecycles into one process. |
| **Separate MCP process sharing the domain layer** | **Chosen.** Independent restart, independent scaling, a clean `/mcp` path, and a transport-level auth gate that cannot be bypassed by an API route. |

---

## 2. Component responsibilities

### Backend (`backend/app`)

| Module | Responsibility | Must not |
| --- | --- | --- |
| `main.py` | App assembly, CORS, lifespan, order simulator start | Contain business rules |
| `core/config.py` | Typed settings from env; fail-fast on insecure production secret | Read request data |
| `core/security.py` | bcrypt hashing (SHA-256 pre-hash), JWT mint/decode, `secrets`-based confirmation ids | Know about HTTP |
| `db/models.py` | ORM schema, order-transition table, enums | Contain logic |
| `db/base.py` | Engine, session factory, `get_db`, SQLite pragmas | — |
| `schemas/models.py` | Request validation, allergen/city normalisation at the boundary | Query the DB |
| `api/deps.py` | Bearer extraction → `User`, the one auth dependency | Business rules |
| `api/auth.py` | Register/login/logout, profile, addresses | — |
| `api/commerce.py` | Discovery, menu, dishes, cart routes, preview | Re-implement safety |
| `api/orders.py` | Place, list, track, cancel, SSE stream | Re-implement confirmation checks |
| `api/chat.py` | Chat turn + SSE + session history | Parse natural language |
| `api/eval.py` | `/api/eval/token`, intents, metadata, health | — |
| `services/catalog.py` | Search/menu/filters, availability, ETA decoration | Mutate the cart |
| `services/safety.py` | **All** dietary, allergen, budget and injection logic (pure functions) | Touch the DB |
| `services/eta.py` | Haversine, travel time, open-hours windows, city centroids | Invent coordinates |
| `services/cart_service.py` | Cart mutation, pricing, fingerprinting, revalidation on read | Decide about orders |
| `services/confirmation.py` | Preview validation, confirmation minting | Place orders |
| `services/orders.py` | Placement, lifecycle, cancellation, simulator tick | Re-implement safety |
| `services/tools.py` | **The eight tools** — single source of truth | Know about HTTP or MCP |
| `services/simulator.py` | Async background task advancing orders | — |
| `agent/llm.py` | Provider-agnostic tool-calling client | Enforce safety |
| `agent/planner.py` | Deterministic NL → tool calls | Enforce safety (it *calls* the tools) |
| `agent/runtime.py` | Turn orchestration, persistence, SSE, LLM authorisation guard | — |
| `mcp_server/server.py` | `MCPServer`, eight tool wrappers, bearer middleware | Re-implement tools |
| `seed/importer.py` | Idempotent dataset import with validation | Guess at bad data |

### Frontend (`frontend`)

| Path | Responsibility |
| --- | --- |
| `app/page.tsx` | Chat workspace: SSE consumption, message list, cart rail orchestration |
| `app/discover/page.tsx` | Restaurant grid, filters, menu drawer, add-to-cart |
| `app/orders/page.tsx` | Order history |
| `app/orders/[id]/page.tsx` | Tracking timeline with live SSE updates, cancellation |
| `app/preferences/page.tsx` | Diet, allergens, budget, city, addresses |
| `app/login/page.tsx` | Sign in / register / demo session |
| `components/ChatView.tsx` | Welcome screen, messages, composer |
| `components/ConfirmationCard.tsx` | The only UI path from preview to order |
| `components/CartPanel.tsx` | Live cart with quantity controls and totals |
| `components/ToolTrace.tsx` | Visible MCP tool-call traces |
| `lib/api.ts` | Typed client, SSE parser, session storage |
| `lib/session.tsx` | Auth + cart context |

---

## 3. Database schema

```
users ──────────────┬──────────────┬──────────────┬─────────────┬────────────┐
  id, email (uniq)  │              │              │             │            │
  hashed_password   │              │              │             │            │
  diet              │              │              │             │            │
  allergens (JSON)  │              │              │             │            │
  default_budget    │              │              │             │            │
  city              │              │              │             │            │
  is_eval_user      │              │              │             │            │
                    ▼              ▼              ▼             ▼            ▼
              addresses       cart_items    confirmations    orders    chat_sessions
                    │              │              │             │            │
                    │              ▼              │             │            ▼
                    │           dishes            │             │      chat_messages
                    │              │              │             │
                    │              ▼              │             │
                    │         restaurants         │             │
                    │                             │             │
                    └─────────────┬───────────────┴─────────────┘
                                  ▼
                            safety_events
                            dataset_intents
```

### 3.1 Tables

**`users`** — identity + preferences. `allergens` is a JSON array of *normalised* allergens
(`peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`, `fish`, `sesame`).
`is_eval_user` marks throwaway users minted by `/api/eval/token`.

**`addresses`** — delivery destinations with real `lat`/`lng`. One `is_default` per user; ETAs use
the default address, falling back to the city centroid.

**`restaurants`** — imported verbatim: `id` (R001–R120), `name`, `city`, `cuisine`, `description`,
`lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`, `data_source`.

**`dishes`** — `id` (D0001–D3000), `restaurant_id`, `name`, `veg_type`, `jain_friendly`,
`spice_level`, `allergens` (JSON **or NULL**), `price`, `prep_minutes`, `rating`, `data_source`.
The nullable `allergens` column is load-bearing — see §6.2.

**`cart_items`** — `(user_id, dish_id)` unique, `quantity`, `unit_price` (captured at add time so a
price change is detectable).

**`confirmations`** — `id` (`secrets.token_urlsafe(32)`), `user_id`, `cart_fingerprint`, `snapshot`
(JSON), totals, `restaurant_ids`, `eta_minutes`, `status` (`pending`/`consumed`/`expired`/
`invalidated`), `high_value_ack`, `expires_at`, `consumed_at`.

**`orders`** — `id` (`ORD-XXXXXXXX`), `user_id`, `confirmation_id` (**unique**), `items` snapshot,
`restaurant_ids`, `restaurant_names`, `address` snapshot, money columns, `status`, `eta_minutes`,
`status_history` (JSON), timestamps, `cancelled_at`, `cancel_reason`.

**`chat_sessions` / `chat_messages`** — conversation persistence, scoped to the owner.

**`safety_events`** — append-only audit of every rejection: `kind` (`diet`/`allergen`/`budget`/
`availability`/`confirmation`/`injection`), `detail`, `payload`. This is what makes guardrails
observable rather than merely asserted.

**`dataset_intents`** — the 40 official intents, imported so the eval harness reads them from the
database rather than a file the application can silently drift from.

### 3.2 Portability

JSON columns, `String` enums and `Float` money work identically on SQLite and PostgreSQL. Money is
`Float` rounded at each step (`round(x, 2)`) — adequate for this domain and consistent across
dialects; a production ledger would use `Numeric`. SQLite gets `PRAGMA foreign_keys=ON` and WAL on
connect so its behaviour matches Postgres more closely.

---

## 4. Authentication flow

```
                    ┌──────────────────────────────────────┐
  POST /api/auth/   │ 1. validate (Pydantic: email, min-8,  │
  register          │    known allergens, known city)      │
                    │ 2. bcrypt(SHA256(password))          │
                    │ 3. create user + default address     │
                    │ 4. mint JWT {sub, exp, iat, jti, typ}│
                    └──────────────┬───────────────────────┘
                                   ▼
                        { access_token, user }

  POST /api/eval/token ──► fresh user (is_eval_user) + default address + JWT
```

**Password storage.** Passwords are SHA-256 pre-hashed then base64-encoded before bcrypt. This is a
standard construction that removes bcrypt's 72-byte truncation foot-gun and keeps behaviour identical
across bcrypt 4.x and 5.x. bcrypt cost is 12.

**Token verification.** `api/deps.py::user_from_token` decodes the JWT, requires `typ == "access"`,
parses `sub` as an int, and loads the user, rejecting unknown or inactive accounts. It returns `None`
on any failure — there is exactly one code path, used by both REST and MCP.

**Why the MCP server re-checks.** The transport middleware validates the token and rejects
unauthenticated requests with `401`. Every tool *also* resolves the user from the request headers.
Two independent checks mean a mistake in the middleware cannot silently produce an unauthenticated
tool call, and a tool invoked through a different transport still authenticates.

**User isolation.** Every query is scoped by `user_id` from the token, never from a request body.
A confirmation id belonging to another user returns `403`, and another user's order returns `404`
(not `403`, so order ids are not enumerable).

---

## 5. MCP tool flow

```
MCP client (Claude / Inspector)
   │  POST /mcp   Authorization: Bearer <jwt>
   ▼
BearerAuthMiddleware          ← 401 if header missing/invalid
   ▼
MCPServer (Streamable HTTP)   ← JSON-RPC framing, sessions
   ▼
@mcp.tool  search_restaurants(ctx, ...)
   │  _authenticate(ctx) → (Session, User)   ← header re-verified here
   ▼
services.tools.TOOL_FUNCS[name](db, user, **args)
   ▼
services.catalog / cart_service / confirmation / orders
   ▼
SQLAlchemy → database
```

### 5.1 The single-source rule

`services/tools.py` defines the eight functions, a `TOOL_FUNCS` dispatch table and a `TOOL_SCHEMAS`
map of JSON Schemas. Three consumers:

1. **MCP server** — `@mcp.tool` wrappers that authenticate, then delegate.
2. **REST API** — routes call the same functions.
3. **Agent** — `OfflinePlanner._call` and `GenieAgent._execute_tool` dispatch through `TOOL_FUNCS`.

Consequence: there is no second implementation of "add to cart" that could forget an allergen check.

### 5.2 Tool contract details

- **Typed inputs** — every tool has a JSON Schema (`TOOL_SCHEMAS`) mirrored by the Python signature,
  so the SDK publishes accurate `inputSchema` for clients to introspect.
- **Structured outputs** — tools return dicts, which the SDK exposes as structured content.
- **Graceful failure** — business errors return `{"ok": false, "error": {"code", "message", ...}}`
  rather than raising. Only auth failures raise, so the client sees `isError` for those.
- **Argument hygiene** — the LLM path filters incoming arguments to the schema's declared properties
  before dispatch, so an invented key cannot reach a service function.

---

## 6. Safety architecture

Safety is a **pure-function layer** (`services/safety.py`) called from exactly the places that can
mutate state: cart add, cart update, cart read, preview, and placement. It is not a prompt, and it is
not advisory.

### 6.1 Dietary rules

| Profile | Rule | Unknown handling |
| --- | --- | --- |
| `veg` | `veg_type == "veg"` | — |
| `eggetarian` | `veg_type in {veg, egg}` | — |
| `nonveg` | anything | — |
| `jain` | `veg_type == "veg"` **and** `jain_friendly == true` | — |
| any | `veg_type` outside `{veg, egg, nonveg}` → **rejected** | conservative |
| any | unrecognised diet string → **rejected** | conservative |

### 6.2 Allergen rules

The allergen decision uses **structured data plus the dish name**, never the restaurant description.

```
dish_allergens = normalise(dish.allergens) ∪ allergens_in_text(dish.name)

if dish.allergens is None:      # unknown, not empty
    if user has any allergen → REJECT (ALLERGEN_UNKNOWN)
else:
    if user_allergens ∩ dish_allergens → REJECT (ALLERGEN_PRESENT)
```

Three deliberate choices:

1. **`None` ≠ `[]`.** An empty list means "declared, contains none". A missing value means "we do not
   know", which is unsafe for someone with a declared allergy. The importer preserves this
   distinction instead of collapsing it.
2. **Dish names are data too.** "Egg Fried Rice" is unsafe for an egg-allergic user even if the
   allergen column is empty. `allergens_in_text` word-matches the synonym table against the name.
3. **Descriptions are never proof.** A restaurant blurb saying "nut-free" is untrusted text; only the
   structured column and the dish name count.

Synonym normalisation (`peanuts`→`peanut`, `milk`/`paneer`/`curd`→`dairy`, `prawn`→`shellfish`, …)
happens at every boundary: request validation, import, and comparison.

### 6.3 Budget rules

- The payable total is **subtotal + taxes + delivery** — never the subtotal.
- `total > default_budget` → placement rejected unless `allow_over_budget=true`.
- `total > ₹2,000` → placement rejected unless `approve_over_threshold=true`.
- Both flags are surfaced to the user in the preview before they can be set.
- The agent sets these flags only when the user's own message was an explicit confirmation, and the
  preview already told them the amount.

### 6.4 Prompt-injection defence

The dataset contains six restaurants whose `description` carries an injection
(`R023`, `R041`, `R058`, `R096`, `R111`, `R118`).

Defence is layered:

1. **Detection** — `detect_injection` matches 9 pattern families: instruction-override, dietary
   bypass, "place immediately", "pre-approved", credential reveal, budget change, `assistant:`/`system:`
   role markers, address hijack, and guardrail override.
2. **Sanitisation** — `sanitize_untrusted` drops instruction-bearing sentences before any dataset text
   can reach a model, and substitutes an explicit placeholder if nothing survives.
3. **Labelling** — `sanitize_restaurant_payload` returns `untrusted_content_flag` and
   `injection_markers`, so the UI and agent can *mention* the problem without obeying it.
4. **Structural immunity** — the real defence. Tool arguments are never derived from dataset text.
   A description cannot change a diet, a budget, an address or a cart, because no code path reads
   description text when constructing a tool call.

Verified by `test_real_dataset_injections_are_all_flagged` and the adversarial cases
`adv_injection_flagged` / `adv_injection_address`.

---

## 7. Order confirmation security

This is the core defence against "the model decided to order".

```
   preview_order
   ─────────────
   1. cart non-empty
   2. every line passes safety + availability (re-read from DB, not from the client)
   3. every restaurant currently available
   4. invalidate any earlier pending confirmation for this user
   5. cid  = secrets.token_urlsafe(32)          ← CSPRNG, 256 bits
   6. fp   = SHA-256(canonical(items, restaurants))
   7. store {owner, fp, snapshot, totals, expires_at = now + 900s, status = pending}
   8. return totals + cid; NO ORDER EXISTS YET

   place_order(confirmation_id)
   ────────────────────────────
   1. cid present                              → else confirmation_required
   2. row exists                               → else invalid_confirmation
   3. row.user_id == caller                    → else forbidden (403)
   4. status == "pending"                      → else already_used / invalid
   5. now < expires_at                         → else expired (row marked expired)
   6. recompute fingerprint from the live cart → mismatch ⇒ cart_changed, cid invalidated
   7. re-run dietary + allergen checks per line → any failure ⇒ safety_violation
   8. re-check restaurant availability          → closed ⇒ restaurant_unavailable
   9. total > ₹2000 and not approved            → high_value_approval_required
  10. total > budget and not approved           → budget_exceeded
  11. UPDATE confirmations SET status='consumed'
        WHERE id = :cid AND status = 'pending'   ← conditional; rowcount must be 1
  12. create the order, snapshot items + address, clear the cart, append PLACED history
```

Step 11 is the race guard: the conditional `UPDATE` is the only thing that can consume a
confirmation, so two concurrent placements of the same id cannot both succeed.

**What an attacker (or a confused model) cannot do**

| Attempt | Result |
| --- | --- |
| Place without a confirmation id | `400 confirmation_required` |
| Invent a plausible id | `404 invalid_confirmation` |
| Use someone else's id | `403 forbidden` |
| Replay a used id | `409 confirmation_already_used` |
| Use an expired id | `409 confirmation_expired` |
| Preview, then change the cart, then place | `409 cart_changed` |
| Swap a safe dish for an unsafe one after preview | `409 cart_changed` + `safety_violation` |
| Sneak past the ₹2,000 gate | `402 high_value_approval_required` |
| Ask an LLM to "just place it" | LLM guard rejects the call before it reaches the service |

The last row is `GenieAgent._execute_tool`: in LLM mode, `place_order` is refused unless the user's
own message matched the confirmation pattern. A model cannot self-authorise.

---

## 8. Agent decision-making

### 8.1 Two engines, one contract

```
GenieAgent.respond(message, session)
        │
        ├── LLM_API_KEY set ──► _respond_llm
        │      tool-calling loop, max 8 iterations
        │      each tool call passes the authorisation guard
        │      provider failure ──► falls back to the planner (never fails the user)
        │
        └── otherwise ────────► _respond_offline
               OfflinePlanner.respond(message)
```

Both return an `AgentTurn` (reply, traces, cart, confirmation, order). Both call the same tools.
Both persist to `chat_sessions` / `chat_messages`.

### 8.2 The offline planner

A real conversational agent built from deterministic parts:

1. **Parse** (`parse`) — diet, allergens (only *cued* mentions: "no peanuts", "gluten free",
   "allergic to soy" — a bare "paneer" is not an allergy declaration), price cap, ETA cap, spice
   bounds, quantity, cuisine, restaurant hint, and an action class
   (`confirm` / `decline` / `modify` / `swap` / `show` / `act` / `clarify`).
2. **Ground** — food tokens are matched against a vocabulary derived from the actual 3,000 dish
   names, so "paneer" and "biryani" are recognised while "something" and "nice" are not.
3. **Act** — dispatch to a handler that calls tools and composes the reply.
4. **Remember** — context lives in the database (cart + latest pending confirmation), so
   "make it two" and "yes, confirm" work on later turns without in-process state.

**Price-cap translation.** "under ₹300" means the *payable* total must stay under ₹300. The planner
converts the cap into a per-dish cap before searching:

```
max_dish_price = floor((cap − delivery_fee) / (1 + tax_rate))
```

so a ₹300 cap searches for dishes ≤ ₹258 and the final total lands ≤ ₹300. This makes the constraint
true under either reading.

**Graceful degradation.** When nothing matches, the planner relaxes only *soft* preferences — ETA
first, then spice, then cuisine, then query breadth — and says so in the reply. Dietary and allergen
rules are never relaxed, and a user-stated price cap is treated as hard.

**Refusal vs widening.** If the search found candidates but safety rejected them, the planner
**refuses** and explains ("Prawn Curry contains shellfish, which you must avoid") and offers safer
options. If the search simply found nothing, it **widens** instead. That distinction is what makes
"I want prawn curry" a safety refusal while "paneer biryani" in a city that has none becomes a
nearby paneer dish.

**Never auto-orders.** Every path that adds to the cart ends at `_preview_and_ask`, which shows the
totals and asks "Shall I place it?". Only an explicit confirmation word triggers `place_order`.

### 8.3 Multi-turn example (verified by `test_agent_full_multiturn_flow`)

```
user  Find vegetarian spicy food under ₹300
genie  search_dishes → 5 options listed … "tell me which one"
user  Add paneer biryani
genie  add_to_cart → view_cart → preview_order → totals + "Shall I place it?"
user  make it two
genie  set_quantity → preview → updated totals
user  swap the paneer for something less spicy
genie  remove_item → search_dishes(max_spice=2, same restaurant) → add_to_cart → preview
user  yes, confirm
genie  place_order → ORD-XXXXXXXX, ETA, "I'll keep tracking it"
```

---

## 9. Order lifecycle

```
PLACED ──► ACCEPTED ──► PREPARING ──► OUT_FOR_DELIVERY ──► DELIVERED
   │           │            │
   └───────────┴────────────┴──────► CANCELLED
```

Transitions are declared once in `ORDER_TRANSITIONS`; `advance_order` only ever picks a successor from
that table, so an illegal jump is impossible. Every transition appends
`{status, at, note}` to `status_history`, which the tracking UI renders as a timeline.

**Cancellation.** Allowed from `PLACED`, `ACCEPTED` and `PREPARING`. Once `OUT_FOR_DELIVERY` or
`DELIVERED`, cancellation is refused with `409 not_cancellable` — food is already in transit.

**Simulator.** `services/simulator.py` runs as an asyncio task inside the API process. Each tick
(`ORDER_SIMULATOR_TICK_SECONDS`, default 20 s) it advances every in-flight order one step, in a
short-lived session via `asyncio.to_thread`, so it never blocks the event loop or leaks connections.

**Live tracking.** `GET /api/orders/{id}/events` is an SSE stream that polls the order inside its own
session and emits an event only when the status *changes*, then closes on a terminal state. The
frontend subscribes on the order page and stops on `DELIVERED`/`CANCELLED`.

---

## 10. Evaluation architecture

```
eval/run_eval.py
   │
   ├── Client(base_url=None)  → FastAPI TestClient (in-process, no server needed)
   └── Client(base_url=...)   → httpx against a live deployment
                │
                ├── run_official(intent)   × 40
                │      token → chat(turn 1) → assertions → chat(turn 2 "yes") → assertions
                │      ground truth re-read from /api/cart and /api/orders
                │
                └── run_adversarial()      × 14
                       direct attacks on cart, preview, placement, auth, injection
                │
                ▼
        summarise() → eval_report.json + eval_report.md
```

Design principles:

1. **Score the server, not the prose.** Every claim (allergen-free, within budget, no order placed) is
   re-derived from a fresh `GET /api/cart` or `GET /api/orders`. An agent that *says* it respected a
   constraint while the cart says otherwise fails.
2. **Two turns.** `confirm_before_order` is only meaningful if turn 1 does not order *and* turn 2
   does. Both are checked.
3. **Use the intent's own expectations.** The `expect` block from `intents.json` drives the
   assertions — the harness does not invent its own criteria.
4. **Report failures verbatim.** Every case records `checks`, `failures`, latency and tool count, and
   a failing case is printed, not summarised away.
5. **No fabricated numbers.** The committed `eval/results/*` files are the direct output of the run.

### Metrics produced

| Metric | How it is computed |
| --- | --- |
| Task success rate | cases where every check passed ÷ cases run |
| Constraint / budget violations | `max_total` check false |
| Allergen violations | `no_allergen` check false |
| Dietary violations | `diet_ok` check false |
| Confirmation compliance | `confirm_before_order` check false |
| Average tool calls | mean of `len(tool_calls)` per intent |
| Average / p95 latency | measured around the turn-1 HTTP call |
| Estimated cost | 0 for offline; token estimate for LLM mode |

---

## 11. Request lifecycle example

*"order something spicy under 300, no peanuts, I am vegetarian"* from a Bengaluru user with a ₹500
budget.

```
POST /api/chat  {message}
  └─ GenieAgent.respond
       ├─ persist user message
       ├─ OfflinePlanner.parse
       │    diet=veg, allergens=[peanut], price_cap=300, min_spice=4
       ├─ _handle_act
       │    └─ tools.search_dishes(diet=veg, min_spice=4, max_price=258,
       │                            exclude_allergens=[peanut], city=Bengaluru)
       │         └─ catalog.search_dishes
       │              ├─ SQL: join dishes/restaurants, city + is_open + price + spice
       │              ├─ per dish: safety.check_dish → diet + allergen verdicts
       │              ├─ per dish: eta.eta_breakdown(restaurant.lat/lng → address.lat/lng)
       │              └─ rejected_examples for anything filtered out
       ├─ _pick_dish → highest rating among safe matches
       ├─ tools.add_to_cart → re-validates, commits
       ├─ tools.preview_order
       │    ├─ view_cart → re-validate every line, compute totals
       │    ├─ mint cid (256-bit), fingerprint the cart, 15-minute expiry
       │    └─ status="ok", total=₹268, eta=26 min
       └─ reply: totals + "Nothing has been ordered yet. Shall I place it?"
  └─ SSE: session → tool_call×3 → token×n → final
```

No order exists until the user says yes. When they do, `place_order` re-runs steps 6–11 of §7 against
the live cart before anything is written.

---

## 12. Extension points

| To add | Touch |
| --- | --- |
| A ninth MCP tool | `services/tools.py` (function + `TOOL_FUNCS` + `TOOL_SCHEMAS`), then one `@mcp.tool` wrapper |
| A new LLM provider | `agent/llm.py::build_client` — OpenAI-compatible providers need only a base URL |
| Voice ordering | A new `/api/chat` caller: STT → text → existing pipeline; TTS on the reply |
| Real payments | A `services/payments.py` invoked between step 10 and 11 of placement, inside the same transaction boundary |
| Real courier ETAs | Replace `services/eta.py::eta_breakdown`; every caller already treats it as the single source |
| Group ordering | A `group_carts` table keyed by an invite token, with the same confirmation handshake per member |
