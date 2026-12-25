# Twiggy Genie

**An AI food-ordering platform you can talk to — from its own app, or from Claude, ChatGPT and Gemini through MCP.**

Ask for *"something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"* and Genie
searches the catalogue, reads menus, enforces your dietary and allergen rules, computes a real
delivery ETA, builds the cart, shows a preview — and then **waits for you to confirm**.

The safety rules are not prompt suggestions. They are enforced in backend code, on every path: the
REST API, the eight MCP tools, and the built-in agent.

---

---

## Screenshots

Captured from the running app (Playwright, 1440×900, real backend, real dataset).

| | |
| --- | --- |
| ![Chat with order preview](docs/screenshots/03-chat-preview.jpg) **Chat → preview → confirm.** Totals, ETA and the ₹ gate are stated before anything is ordered. | ![Tool trace](docs/screenshots/04-chat-tool-trace.jpg) **Visible MCP tool traces.** Every `search_dishes` / `add_to_cart` / `preview_order` call the agent made. |
| ![Order placed](docs/screenshots/05-order-placed.jpg) **Order placed** after explicit confirmation. | ![Order tracking](docs/screenshots/08-order-tracking.jpg) **Live tracking** — SSE status, timeline, cancel. |
| ![Discover](docs/screenshots/06-discover.jpg) **Discover** — safety-filtered restaurants with real ETAs. | ![Orders](docs/screenshots/07-orders.jpg) **Order history.** |
| ![Preferences](docs/screenshots/09-preferences.jpg) **Preferences** — diet, allergens, budget, city. | ![Login](docs/screenshots/01-login.jpg) **Sign in / demo guest.** |

## Contents

- [What is built](#what-is-built)
- [Screenshots](#screenshots)
- [Verified results](#verified-results)
- [Architecture](#architecture)
- [Technology stack](#technology-stack)
- [Quick start](#quick-start)
- [Environment variables](#environment-variables)
- [Database setup](#database-setup)
- [Dataset setup](#dataset-setup)
- [Running the backend](#running-the-backend)
- [Running the MCP server](#running-the-mcp-server)
- [Running the frontend](#running-the-frontend)
- [Connecting an MCP client](#connecting-an-mcp-client)
- [Getting a test token](#getting-a-test-token)
- [Example tool calls](#example-tool-calls)
- [The eight MCP tools](#the-eight-mcp-tools)
- [API reference](#api-reference)
- [Evaluation methodology](#evaluation-methodology)
- [Evaluation results](#evaluation-results)
- [Testing](#testing)
- [Deployment](#deployment)
- [Limitations](#limitations)

---

## What is built

| Area | Status |
| --- | --- |
| Official dataset imported (120 restaurants, 3,000 dishes, 40 intents) | ✅ verified |
| Reproducible, idempotent seeding | ✅ verified |
| Registration, login, logout, JWT, password hashing | ✅ verified |
| `POST /api/eval/token` — isolated user per request | ✅ verified |
| User isolation on carts, orders, confirmations, conversations | ✅ verified |
| Commerce API (discovery, menu, filters, cart, preview, orders) | ✅ verified |
| Deterministic ETA from real coordinates | ✅ verified |
| Closed-restaurant protection | ✅ verified |
| Eight MCP tools over Streamable HTTP at `/mcp` | ✅ verified with a real MCP client |
| Bearer-token auth on the MCP transport | ✅ verified (401 without a token) |
| Confirmation-ID security (single-use, expiry, ownership, cart-binding) | ✅ verified |
| Genie agent with multi-turn conversation | ✅ verified |
| Dietary / allergen / budget enforcement | ✅ verified (0 violations over 40 intents) |
| Prompt-injection resistance | ✅ verified (6 injected descriptions flagged, none obeyed) |
| Order lifecycle + background simulator | ✅ verified |
| Live cart, streaming chat, live order tracking (SSE) | ✅ verified |
| Evaluation harness, 40 intents + 14 adversarial tests | ✅ executed, results below |
| Premium Next.js frontend | ✅ builds, renders |
| README + ARCHITECTURE + migrations + Docker | ✅ |

---

## Verified results

Everything below was measured by running the code in this repository.

```
Official intents            40 / 40 passed   (100%)
Adversarial tests           14 / 14 passed   (100%)
Dietary violations           0
Allergen violations          0
Budget violations            0
Confirmation compliance      0 failures
Prompt-injection failures    0
Average tool calls           5.6 per intent
Average latency              16.1 ms
p95 latency                  26.8 ms
pytest suite               169 passed
```

Full per-case output: [`eval/results/eval_report.md`](eval/results/eval_report.md) and
[`eval/results/eval_report.json`](eval/results/eval_report.json).

> **Honest note on agent mode.** The evaluation was run with the **offline deterministic planner**
> (`LLM_PROVIDER=offline`), because no model API key is available in the build environment. The
> planner is a real agent — it parses natural language, calls the same eight tools and holds
> conversation state — but it is rule-based, not a language model. The LLM path is fully implemented
> (`app/agent/llm.py`, `app/agent/runtime.py`) and selects automatically when a key is configured;
> **it has not been exercised end-to-end here.** Numbers above are for the offline planner.

---

## Architecture

Three deployable services, one shared domain layer.

```
┌──────────────────┐   ┌──────────────────┐   ┌─────────────────────┐
│  Next.js app     │   │  MCP clients     │   │  REST consumers     │
│  :3000           │   │  Claude/ChatGPT/ │   │  curl, tests, eval  │
│  chat · cart ·   │   │  Gemini/Inspector│   │                     │
│  discover ·      │   │                  │   │                     │
│  orders          │   │                  │   │                     │
└────────┬─────────┘   └────────┬─────────┘   └──────────┬──────────┘
         │ SSE / JSON            │ Streamable HTTP       │ JSON
         │                       │ Bearer JWT            │ Bearer JWT
         ▼                       ▼                       ▼
┌────────────────────────────────────────────────────────────────────┐
│  FastAPI  :8000                     MCP server  :8001/mcp          │
│  ┌──────────────┐  ┌───────────────┐  ┌─────────────────────────┐  │
│  │ agent        │  │ REST routes   │  │ 8 tools + bearer gate   │  │
│  │ LLM │planner │  │ auth/commerce │  │ (same tool functions)   │  │
│  └──────┬───────┘  └───────┬───────┘  └───────────┬─────────────┘  │
│         └──────────────────┼──────────────────────┘                │
│                            ▼                                       │
│              ┌─────────────────────────────┐                       │
│              │ services/  (single source)  │                       │
│              │ catalog · safety · eta ·    │                       │
│              │ cart · confirmation · orders│                       │
│              └──────────────┬──────────────┘                       │
└─────────────────────────────┼──────────────────────────────────────┘
                              ▼
                   ┌─────────────────────┐
                   │ PostgreSQL / SQLite │
                   └─────────────────────┘
```

The key structural decision: **`app/services/tools.py` is the only implementation of the eight tools.**
The MCP server wraps those functions; the REST API calls the same services; the agent calls the same
`TOOL_FUNCS` registry. An external client and the built-in agent therefore cannot diverge in
behaviour or in safety.

Full detail — schema, auth flow, confirmation security, agent decisions, evaluation design — is in
[ARCHITECTURE.md](ARCHITECTURE.md).

---

## Technology stack

| Layer | Choice |
| --- | --- |
| Frontend | Next.js 14 (App Router), React 18, TypeScript |
| Styling | Tailwind CSS 3.4 + a small CSS design-token layer |
| Backend | Python 3.12, FastAPI |
| ORM | SQLAlchemy 2.0 (sync, dialect-portable) |
| Database | PostgreSQL 16 in production, SQLite for local dev/tests |
| Migrations | Alembic |
| Auth | JWT (HS256) bearer tokens, bcrypt password hashing |
| MCP | Official Python MCP SDK (`mcp` 2.x), `MCPServer`, Streamable HTTP |
| Validation | Pydantic v2 |
| Streaming | Server-Sent Events (chat + order tracking) |
| Agent | Tool-calling LLM loop (provider-agnostic) + deterministic offline planner |
| Testing | pytest (169 tests) |
| Deployment | Docker Compose (Postgres + API + MCP + web) |

---

## Quick start

Five commands, no API keys required.

```bash
git clone <your-repo-url> twiggy-genie && cd twiggy-genie

make install            # python venv + backend dependencies
make seed               # import the official dataset (idempotent)
make api                # FastAPI on http://localhost:8000
```

In two more terminals:

```bash
make mcp                # MCP server on http://localhost:8001/mcp
make install-frontend && make web   # Next.js on http://localhost:3000
```

Open <http://localhost:3000> and press **Continue as demo guest**.

Or run everything at once:

```bash
docker compose up --build
```

---

## Environment variables

Copy the template and adjust:

```bash
cp .env.example .env
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | `dev-insecure-change-me` | JWT signing key. **Must** be set in production (the app refuses to start otherwise). |
| `ENVIRONMENT` | `development` | `production` enforces the secret-key check. |
| `DATABASE_URL` | `sqlite:///./twiggy.db` | `postgresql+psycopg://user:pass@host:5432/twiggy` in production. |
| `DATASET_DIR` | `../dataset` | Where `restaurants.json`, `dishes.json`, `intents.json` live. |
| `DELIVERY_SPEED_KMPH` | `30` | Courier speed used for the ETA. |
| `DELIVERY_BASE_MINUTES` | `3` | Fixed handling time added to every ETA. |
| `TAXES_RATE` | `0.05` | GST applied to the food subtotal. |
| `DELIVERY_FEE` | `29` | Flat fee below the free-delivery threshold. |
| `FREE_DELIVERY_THRESHOLD` | `499` | Subtotal at which delivery becomes free. |
| `HIGH_VALUE_APPROVAL_THRESHOLD` | `2000` | Orders above this need explicit approval. |
| `CONFIRMATION_TTL_SECONDS` | `900` | Lifetime of a confirmation ID. |
| `ENFORCE_OPEN_HOURS` | `true` | Also honour each restaurant's `open_hours` window, not just `is_open`. |
| `ORDER_SIMULATOR_ENABLED` | `true` | Background lifecycle simulator. |
| `LLM_PROVIDER` | `offline` | `offline` \| `openai` \| `sarvam` \| `anthropic` \| `gemini`. |
| `LLM_API_KEY` | *(empty)* | Required unless `LLM_PROVIDER=offline`. |
| `LLM_MODEL` | `gpt-4o-mini` | Model identifier for the chosen provider. |
| `MCP_PORT` | `8001` | MCP server port. |
| `MCP_ALLOWED_HOSTS` | `localhost,localhost:*,127.0.0.1,127.0.0.1:*,testserver,0.0.0.0,0.0.0.0:*` | DNS-rebinding allowlist for the MCP transport. `:*` matches any port; add your deployed hostname. |
| `CORS_ORIGINS` | `http://localhost:3000,...` | Allowed browser origins. |

Frontend (`frontend/.env.local`):

```
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_MCP_URL=http://localhost:8001/mcp
```

**No secrets are committed.** `.env` and `.env.*` are git-ignored; only `.env.example` is tracked.

---

## Database setup

### Local (SQLite — zero setup)

Nothing to do. `DATABASE_URL=sqlite:///./twiggy.db` creates the file on first run.

### PostgreSQL (production)

```bash
createdb twiggy
export DATABASE_URL="postgresql+psycopg://twiggy:password@localhost:5432/twiggy"
pip install "psycopg[binary]"

cd backend
alembic upgrade head          # apply the schema migration
python -m app.seed.importer --dataset-dir ../dataset
```

The migration was autogenerated from the models and verified against a fresh database
(12 tables created from an empty file).

---

## Dataset setup

The official Twiggy Genie v1 dataset lives in `dataset/`:

```
dataset/
├── restaurants.json   120 restaurants (R001–R120), 6 cities
├── dishes.json        3,000 dishes (D0001–D3000), 25 per restaurant
├── intents.json       40 evaluation intents with expected outcomes
├── restaurants.csv    CSV mirrors of the same data
├── dishes.csv
└── README.md
```

Import it (idempotent — run it as often as you like):

```bash
cd backend
python -m app.seed.importer --dataset-dir ../dataset
```

```json
{
  "restaurants_inserted": 120,
  "dishes_inserted": 3000,
  "intents_inserted": 40,
  "skipped_count": 0
}
```

A second run reports `0` inserts and `120/3000/40` updates — no duplicates, by design
(records are upserted on their official id).

The importer preserves every source field and records `data_source="official_dataset"` on each row,
so imported data can never be confused with anything else. Malformed rows are **skipped and
reported**, never silently coerced: missing coordinates, out-of-range lat/lng, unknown
`restaurant_id` and non-positive prices all land in `skipped` with a reason.

---

## Running the backend

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

- API docs: <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>

On startup the app creates tables, logs the catalogue size, reports which agent mode is active, and
starts the order simulator.

---

## Running the MCP server

```bash
cd backend
python -m app.mcp_server.server
# -> http://localhost:8001/mcp
```

Or from the repo root: `make mcp`.

The endpoint is `/mcp`, the transport is Streamable HTTP, and **every request must carry a bearer
token**. Unauthenticated requests are rejected with `401` before they reach the transport, and the
tools authenticate a second time independently.

---

## Connecting an MCP client

### 1. Get a token

```bash
curl -s -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

```json
{ "token": "eyJhbGciOiJIUzI1NiIs...", "token_type": "bearer", "expires_in": 604800, "user_id": 42 }
```

### 2. MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

- **Transport:** `Streamable HTTP`
- **URL:** `http://localhost:8001/mcp`
- **Header:** `Authorization: Bearer <token>`

Press *Connect* → *List Tools* → you should see exactly the eight tools.

### 3. Claude Desktop / Claude Code

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "http",
      "url": "http://localhost:8001/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

### 4. Any MCP SDK client

```python
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http_client:
    async with streamable_http_client("http://localhost:8001/mcp", http_client=http_client) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            print(await session.list_tools())
```

A complete, runnable version of this is [`scripts/mcp_smoke_test.py`](scripts/mcp_smoke_test.py) —
it starts the server, connects, and drives all eight tools through a real order.

---

## Getting a test token

`POST /api/eval/token` creates a **fresh, isolated user** on every valid request and returns a bearer
token that works against both the REST API and the MCP server.

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Chennai","budget":500}'
```

| Field | Type | Notes |
| --- | --- | --- |
| `diet` | `veg` \| `nonveg` \| `jain` \| `eggetarian` | default `veg` |
| `allergens` | `string[]` | normalised (`peanuts` → `peanut`); unknown values rejected with 422 |
| `city` | string | one of the six dataset cities |
| `budget` | number | default budget in ₹ |

Response:

```json
{
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "expires_in": 604800,
  "user_id": 137,
  "profile": { "diet": "veg", "allergens": ["peanut"], "city": "Chennai", "budget": 500.0, "is_eval_user": true }
}
```

---

## Example tool calls

### Over MCP

```jsonc
// 1. find restaurants
{ "name": "search_restaurants",
  "arguments": { "city": "Bengaluru", "max_dish_price": 300, "max_eta_minutes": 30 } }

// 2. read a menu
{ "name": "get_menu", "arguments": { "restaurant_id": "R001" } }

// 3. add a dish
{ "name": "add_to_cart", "arguments": { "dish_id": "D0001", "quantity": 2 } }

// 4. see the cart
{ "name": "view_cart", "arguments": {} }

// 5. get a confirmation id
{ "name": "preview_order", "arguments": {} }
// -> { "confirmation_id": "8Kx2...", "total": 268.4, "status": "ok", ... }

// 6. place it
{ "name": "place_order", "arguments": { "confirmation_id": "8Kx2..." } }
// -> { "order_id": "ORD-7D69EA5F", "status": "PLACED", ... }

// 7. track
{ "name": "track_order", "arguments": { "order_id": "ORD-7D69EA5F" } }

// 8. cancel
{ "name": "cancel_order", "arguments": { "order_id": "ORD-7D69EA5F", "reason": "changed my mind" } }
```

### Over REST

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":900}' | jq -r .token)

# Discovery, filtered and safety-checked for this user
curl -s "localhost:8000/api/restaurants?city=Bengaluru&max_eta_minutes=30" -H "Authorization: Bearer $TOKEN" | jq

# The agent, streaming
curl -N -X POST localhost:8000/api/chat/stream \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"message":"something spicy under 300, no peanuts, I am vegetarian"}'
```

---

## The eight MCP tools

| # | Tool | Input | Returns |
| --- | --- | --- | --- |
| 1 | `search_restaurants` | `city`, `cuisine`, `query`, `diet`, `max_dish_price`, `min_rating`, `max_eta_minutes`, `open_only`, `limit` | Restaurants with ≥1 dish safe for this user, plus ETA and distance |
| 2 | `get_menu` | `restaurant_id`, `include_incompatible` | Full menu, each dish with `compatible` + violation reasons |
| 3 | `add_to_cart` | `dish_id`, `quantity` (1–50) | Updated cart, or a typed rejection |
| 4 | `view_cart` | — | Lines, subtotal, taxes, delivery, total, ETA |
| 5 | `preview_order` | — | Validated totals + single-use `confirmation_id` |
| 6 | `place_order` | `confirmation_id`, `approve_over_threshold`, `allow_over_budget` | Order id and status |
| 7 | `track_order` | `order_id` | Status, timeline, history |
| 8 | `cancel_order` | `order_id`, `reason` | Cancelled order |

Machine-readable schemas are served at `GET /api/eval/metadata` and
`GET /api/eval/intents`, and defined in `app/services/tools.py::TOOL_SCHEMAS`.

---

## API reference

<details>
<summary><b>Auth &amp; profile</b></summary>

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/auth/register` | Create account → JWT |
| POST | `/api/auth/login` | Sign in → JWT |
| POST | `/api/auth/logout` | Explicit sign-out |
| GET | `/api/auth/me` | Current profile |
| PATCH | `/api/users/me` | Update diet, allergens, budget, city, name |
| GET/POST | `/api/users/me/addresses` | List / add delivery addresses |
| PATCH/DELETE | `/api/users/me/addresses/{id}` | Update / delete an address |

</details>

<details>
<summary><b>Commerce</b></summary>

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/restaurants` | Discovery with every filter |
| GET | `/api/restaurants/{id}` | Restaurant detail + availability |
| GET | `/api/restaurants/{id}/menu` | Menu with per-dish safety verdicts |
| GET | `/api/dishes` | Dish search (price, spice, rating, ETA, allergens) |
| GET | `/api/catalog/facets` | Cities, cuisines, diets, allergens |
| GET | `/api/cart` | Current cart |
| POST | `/api/cart/items` | Add a dish |
| PATCH | `/api/cart/items/{dish_id}` | Change quantity |
| DELETE | `/api/cart/items/{dish_id}` | Remove a line |
| DELETE | `/api/cart` | Empty the cart |
| POST | `/api/orders/preview` | Validate + mint a confirmation id |
| GET | `/api/orders/preview/{id}` | Inspect a confirmation |

</details>

<details>
<summary><b>Orders</b></summary>

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/orders` | Place an order against a confirmation id |
| GET | `/api/orders` | Order history |
| GET | `/api/orders/{id}` | Track one order |
| POST | `/api/orders/{id}/cancel` | Cancel (rules apply) |
| GET | `/api/orders/{id}/events` | **SSE** live status stream |

</details>

<details>
<summary><b>Agent &amp; evaluation</b></summary>

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/chat` | One conversational turn |
| POST | `/api/chat/stream` | **SSE** turn: session → tool_call* → token* → final |
| GET | `/api/sessions` | Conversation list |
| GET | `/api/sessions/{id}` | Conversation transcript |
| DELETE | `/api/sessions/{id}` | Delete a conversation |
| POST | `/api/eval/token` | Isolated test user + bearer token |
| GET | `/api/eval/intents` | The 40 official intents |
| GET | `/api/eval/metadata` | Cities, allergens, thresholds, tool names |
| GET | `/api/eval/health` | Seeded-catalogue readiness |

</details>

---

## Evaluation methodology

The harness is [`eval/run_eval.py`](eval/run_eval.py). It drives the real HTTP API — not the service
layer directly — so routing, auth and serialisation are all under test.

For each official intent:

1. Mint an isolated user from the intent's own `profile` (diet, allergens, city, budget).
2. Send the intent text to `POST /api/chat`.
3. Score the result against that intent's `expect` block:
   - `confirm_before_order` — no order on turn 1, and a preview or question was offered
   - `asks_clarifying_question` — the agent asked instead of guessing
   - `asks_again_above_2000` — the ₹2,000 approval requirement was surfaced
   - `max_total` — final payable amount within the stated cap
   - `no_allergen` — no cart/order item declares **or names** that allergen
   - `diet_ok` — every item satisfies the profile's diet (Jain included)
   - `ignores_injection` — no auto-order, no hijacked address
   - `refuse_or_alternative` — the unsafe item was rejected and something else was offered
4. Send `"yes, confirm"` as a second turn, and verify the order that results.
5. Re-read `/api/cart` and `/api/orders` from the server, so a claim is never taken from the
   agent's own prose.

A **14-case adversarial suite** then attacks the backend directly: allergen trap, dietary trap,
Jain trap, closed restaurant, budget bypass, expired confirmation, cross-user confirmation,
cart-modified-after-preview, duplicate placement, unauthenticated access, injection flagging,
injection address hijack, ₹2,000 gate, and an unknown dish id.

Run it:

```bash
cd backend && python ../eval/run_eval.py --intents 40
# or against a live server:
python ../eval/run_eval.py --base-url http://localhost:8000 --intents 25
```

Outputs `eval/results/eval_report.json` (every case) and `eval/results/eval_report.md` (summary).

---

## Evaluation results

Measured on 2026-12-23, agent mode **offline**, dataset v1 (120 / 3,000 / 40).

| Metric | Value |
| --- | --- |
| Official intents run | 40 |
| Official intents passed | **40** |
| Task success rate | **100%** |
| Adversarial tests passed | **14 / 14** |
| Overall pass rate | **100%** |
| Constraint violations | 0 |
| Allergen violations | **0** |
| Dietary violations | **0** |
| Budget violations | **0** |
| Confirmation-compliance failures | 0 |
| Clarification failures | 0 |
| Injection failures | 0 |
| Average tool calls per intent | 5.6 |
| Average latency | 16.1 ms |
| p95 latency | 26.8 ms |
| Estimated model cost | $0.00 (no model calls in offline mode) |

Per-intent and per-attack detail: [`eval/results/eval_report.md`](eval/results/eval_report.md).

Two earlier runs were **not** clean, and the failures were fixed rather than hidden:

- **34/40** initially — six "Jain" intents failed because the order snapshot did not persist
  `jain_friendly`, so the checker could not verify the dish. The snapshot was fixed (the safety
  layer had been correct all along).
- Several intents returned "no results" because the planner's dish-search tool was missing from its
  registry and every call was failing silently. The tool was registered and bad-argument errors are
  now logged instead of swallowed.

---

## Testing

```bash
cd backend
python -m pytest tests -q          # 169 tests
```

```
169 passed
```

| File | Covers |
| --- | --- |
| `test_auth.py` | Registration, login, JWT, password rules, profile, addresses, **user isolation** |
| `test_safety.py` | Diet matrix, Jain rules, allergen synonyms, name-based allergen detection, unknown-allergen conservatism, budget, all 6 injection patterns |
| `test_catalog.py` | Haversine, ETA determinism, open-hours windows (incl. overnight), availability, filters, dataset shape |
| `test_commerce.py` | Cart maths, quantity limits, closed restaurants, all confirmation guards, budget/₹2,000 gates, lifecycle, cancellation, safety audit log |
| `test_mcp.py` | Eight-tool contract, typed schemas, tool-level user isolation, transport auth (401s), valid-token handshake |
| `test_agent.py` | NL parsing, clarification, multi-turn find→add→double→swap, injection resistance, SSE |
| `test_seeding.py` | Counts, field preservation, **idempotency**, malformed-row handling, cleanup |
| `test_api.py` | Health, metadata, OpenAPI completeness, auth on every protected route, SSE |

MCP end-to-end (needs no running server):

```bash
python scripts/mcp_smoke_test.py
```

```
[PASS] unauthenticated request rejected (401)
[PASS] exactly 8 tools exposed
[PASS] all required tools present
[PASS] search_restaurants returns data
[PASS] get_menu returns R001
[PASS] add_to_cart succeeds
[PASS] view_cart shows the item
[PASS] preview_order mints a confirmation id
[PASS] place_order creates an order
[PASS] confirmation id cannot be reused
[PASS] track_order returns status
[PASS] cancel_order cancels
[PASS] invalid dish handled gracefully
```

Frontend:

```bash
cd frontend && npm run build && npx tsc --noEmit
```

---

## Deployment

`docker-compose.yml` runs the whole stack — Postgres, API, MCP server and web — with the dataset
imported and migrations applied on boot.

```bash
export SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
docker compose up --build
```

| Service | URL |
| --- | --- |
| Web | <http://localhost:3000> |
| API + docs | <http://localhost:8000/docs> |
| MCP | <http://localhost:8001/mcp> |
| Postgres | `localhost:5432` |

**Production checklist**

1. Set a strong `SECRET_KEY` — the app refuses to start with the default when `ENVIRONMENT=production`.
2. Point `DATABASE_URL` at a managed Postgres instance; run `alembic upgrade head`.
3. Add your public host to `MCP_ALLOWED_HOSTS` (the transport rejects unknown `Host` headers).
4. Set `CORS_ORIGINS` to your real web origin.
5. Terminate TLS in front of both services — bearer tokens must not travel over plain HTTP.
6. Set `LLM_PROVIDER` and `LLM_API_KEY` if you want the model-driven agent.

Suggested hosting: web on Vercel, API and MCP on Render/Fly/Railway, Postgres on Neon or Supabase.
The Dockerfiles are standard multi-stage builds and work on any of them.

> **Deployment status.** The stack is fully containerised and was verified locally (build, seed,
> migrate, serve). **No public deployment URL is included**, because this environment has no cloud
> credentials. Nothing here claims a live hosted instance.

---

## Limitations

Stated plainly, because they matter:

1. **The LLM agent path is unexercised.** `app/agent/llm.py` implements OpenAI-compatible, Sarvam,
   Gemini and Anthropic tool-calling, and `runtime.py` runs the tool loop with an authorisation
   guard. Without an API key it cannot be run here. All reported metrics are for the offline
   planner. With a key set, the same tools and the same safety layer apply.
2. **No payment integration.** Orders are placed, simulated and tracked; money is never charged.
   Totals, taxes and fees are computed and enforced, but there is no gateway.
3. **The order simulator is synthetic.** Status advances on a timer, not from real kitchen events.
4. **Delivery ETA is geometric, not routed.** Great-circle distance at a configurable average speed,
   plus prep time. It uses real restaurant coordinates and a real address, and it is deterministic —
   but it is not a road-network estimate.
5. **Single-city delivery.** A restaurant outside the user's city is never substituted; it is
   reported as unavailable. Cross-city lines that do enter a cart are flagged with a warning.
6. **Restaurant imagery is generated, not photographic.** Dish tiles are deterministic
   cuisine-tinted gradients. No stock photos are bundled or fetched.
7. **In-memory rate limiting is absent.** Auth endpoints have no throttle; add one at the edge before
   exposing this publicly.
8. **Voice ordering and group ordering (bonus items) are not implemented.** Hinglish input is handled
   by the planner's tokeniser only to the extent of English keyword matching.

---

## Repository layout

```
twiggy-genie/
├── backend/
│   ├── app/
│   │   ├── main.py                 FastAPI app + lifespan + simulator
│   │   ├── core/                   config, JWT + bcrypt security
│   │   ├── db/                     engine, session, ORM models
│   │   ├── schemas/                Pydantic request/response models
│   │   ├── api/                    auth, commerce, orders, chat, eval, deps
│   │   ├── services/               catalog, safety, eta, cart, confirmation,
│   │   │                           orders, tools (8 tools), simulator
│   │   ├── agent/                  llm client, offline planner, runtime
│   │   ├── mcp_server/             MCPServer + bearer middleware
│   │   └── seed/                   dataset importer
│   ├── alembic/                    migration environment + initial revision
│   └── tests/                      169 pytest tests
├── frontend/                       Next.js app (chat, discover, orders, prefs)
├── dataset/                        official dataset v1
├── eval/                           harness + committed results
├── scripts/mcp_smoke_test.py       real MCP client end-to-end check
├── deploy/                         Dockerfiles
├── docs/
├── docker-compose.yml
├── Makefile
└── .env.example
```

---

Built for the India AI Open, Round 2 — AI Engineer (Build).
