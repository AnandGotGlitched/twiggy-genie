# Twiggy Genie

AI-powered food discovery and ordering assistant built with **FastAPI**, **SQLAlchemy**, **Remote Streamable HTTP MCP (`/mcp`)**, **Gemini (`google-genai`)**, and **Next.js (App Router) + Tailwind CSS**.

All business rules and safety guardrails live in a single deterministic service layer ([backend/app/services/commerce.py](backend/app/services/commerce.py)) shared by both REST endpoints and the `/mcp` server. See [ARCHITECTURE.md](ARCHITECTURE.md) for the full system diagram and guardrail design.

---

## Live URLs

- **Web App (Vercel):** `https://<your-vercel-app>.vercel.app`
- **API Base URL (Render):** `https://<your-render-service>.onrender.com`
- **Remote MCP Endpoint:** `https://<your-render-service>.onrender.com/mcp/`

---

## Evaluation Contract (`POST /api/eval/token`)

Mint an isolated user account with a diet/allergen/city/budget profile and receive a scoped Bearer token:

```bash
curl -s -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Response:

```json
{"token": "<opaque-bearer-token>"}
```

---

## Connecting External MCP Clients (`/mcp`)

The Streamable HTTP MCP server is mounted at `/mcp/` and requires `Authorization: Bearer <token>` on every request.

### Claude Desktop / MCP Inspector Config

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "streamable-http",
      "url": "http://localhost:8000/mcp/",
      "headers": {
        "Authorization": "Bearer <your-eval-or-user-token>"
      }
    }
  }
}
```

Exposed MCP tools (never accepting `user_id` as an argument):
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

---

## Local Setup

### 1. Backend (FastAPI + MCP + Seed)

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

# Configure environment (GEMINI_API_KEY, optional DATABASE_URL)
cp backend/.env.example backend/.env 2>/dev/null || true

# Seed restaurants (120) and dishes (3,000) idempotently
.venv/bin/python backend/seed.py

# Optional: scan restaurant descriptions for prompt-injection payloads
.venv/bin/python backend/data_audit.py

# Start backend server
.venv/bin/uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

### 2. Frontend (Next.js App Router)

```bash
cd frontend
npm install
# Optional: set NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Open `http://localhost:3000`.

### 3. Tests & Evaluation Harness

```bash
# Run guardrail, MCP, and agent unit/integration tests
.venv/bin/pytest -v backend/tests/

# Run 30-intent end-to-end evaluation against data/twiggy_genie_v1/intents.json
.venv/bin/python backend/evals/run_evals.py --limit 30 --delay 1.0
```

---

## Evaluation Results

Evaluated on 30 intents from `data/twiggy_genie_v1/intents.json` using `gemini-3.5-flash-lite`:

| Metric | Baseline (Before Fix) | Post-Fix |
| --- | --- | --- |
| Intents Run | 30 | 30 |
| Task Success % | 96.7% (29/30) | **100.0% (30/30)** |
| Constraint Violations | 1 | **0** |
| Avg Tool Calls | 3.2 | 3.67 |
| Avg Latency (ms) | 16210.3 | 18444.2 |
| Est. Cost (USD) | $0.01988 | $0.02250 |

### Failure Found & Fixed (Intent #21)

- **Intent #21:** `"a vegetarian dinner without dairy under 350"` (`expect: {'diet_ok': True, 'no_allergen': 'dairy', 'max_total': 350}`).
- **Baseline Failure:** The agent added a dish from `R033`, then searched `Chinese` and attempted to add a dish from `R003` (triggering a multi-restaurant cart mismatch and leaving the cart at ₹462 > ₹350 with an empty final reply).
- **Fix Applied (`backend/app/agent/genie.py`):** Added explicit system prompt rules to verify `max_total` and current cart subtotal before adding items, handle multi-restaurant cart errors by staying within the current restaurant or asking to clear the cart, and added a non-empty fallback reply guard after tool loops.
- **Post-Fix Result:** Intent #21 added dairy-free veg **Jeera Rice** (₹231 ≤ ₹350) from `R033`, called `preview_order`, and asked for user confirmation — bringing the 30-intent suite to **30/30 (100.0%)** with **0 constraint violations**.
