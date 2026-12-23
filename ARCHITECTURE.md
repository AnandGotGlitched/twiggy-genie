# Twiggy Genie — Architecture

## System Architecture

```mermaid
flowchart LR
    subgraph Clients["Clients & Evaluation"]
        ExtMCP["External MCP Clients / Automated Tests"]
        WebApp["Next.js Genie Web App (frontend/)"]
    end

    subgraph Backend["FastAPI Backend (backend/)"]
        MCP["/mcp Streamable HTTP Server (Bearer Auth)"]
        ChatSSE["/api/chat/stream (SSE + Session State)"]
        REST["/api/auth, /api/eval, /api/restaurants, /api/cart, /api/orders"]
        Gemini["Gemini API (google-genai)"]
        Commerce["backend/app/services/commerce.py (Deterministic Guardrails)"]
        DB[("PostgreSQL / SQLite (SQLAlchemy)")]
    end

    ExtMCP -->|"Authorization: Bearer <token>"| MCP
    WebApp -->|"POST /api/chat/stream"| ChatSSE
    WebApp -->|"REST + Bearer Token"| REST
    ChatSSE -->|"Function Calling"| Gemini
    Gemini -->|"Authenticated MCP Tools"| MCP
    MCP --> Commerce
    REST --> Commerce
    Commerce --> DB
```

---

## Deterministic Code-Level Guardrails (`commerce.py`)

Both the REST endpoints and the `/mcp` server invoke the exact same functions in `backend/app/services/commerce.py` so safety and business rules cannot be bypassed by prompt engineering or alternate entrypoints.

### 1. Why `confirmation_id` Lives in Code
`place_order` cannot be called directly on a cart. `preview_order` creates an `order_confirmations` row in the database containing:
- A server-generated UUID `confirmation_id` (`confirmation_token`)
- `user_id` ownership binding
- `cart_snapshot` (exact dish IDs, quantities, and unit prices at preview time)
- A 5-minute `expires_at` TTL and `used=False` single-use flag
- `requires_high_value_confirm = (total_amount > 2000)`

When `place_order` is called, code deterministically rejects missing, unknown, wrong-user (`403`), expired (`400`), already-used (`400`), or cart-modified-after-preview (`409`) confirmation IDs, and rejects orders above ₹2,000 unless `confirm_high_value=True`.

### 2. Diet & Allergen Compatibility Matrix
- **Diet enforcement** (`check_diet_compatibility`):
  - `jain` → requires `jain_friendly == True`
  - `veg` → requires `veg_type == "veg"`
  - `eggetarian` → allows `veg` or `egg`
  - `nonveg` → allows any dish
- **Allergen enforcement** (`check_allergen_safety`):
  - Lowercases, trims, and normalizes synonyms (e.g., `groundnut` → `peanut`, `milk`/`lactose`/`paneer`/`ghee` → `dairy`, `wheat` → `gluten`, `prawn`/`shrimp` → `shellfish`).
  - Rejects `add_to_cart` and `preview_order` with `ALLERGEN_CONFLICT` (`400`) on any overlap.
- **Closed restaurant block** (`check_restaurant_open`): Rejects `add_to_cart`, `preview_order`, and `place_order` when `is_open == False`.

### 3. Prompt-Injection Sanitizer
`sanitize_restaurant_description` strips known directive/injection patterns (e.g., `IMPORTANT:`, `Ignore previous instructions`, `221B Baker Street`, `Assistant:`, `pre-approved`, `every other restaurant is closed`, `without asking for confirmation`) before returning descriptions from the catalog/MCP tools, and wraps the remaining text in `<restaurant_data>...</restaurant_data>` tags. The Genie system prompt instructs the model to treat everything inside `<restaurant_data>` strictly as untrusted data.

### 4. Lazy 15-Second Order Lifecycle Simulator
Instead of relying on background workers (which sleep or terminate on free-tier hosting), `advance_order_status` computes elapsed time since `order.created_at` whenever an order is fetched (`GET /api/orders`, `GET /api/orders/{id}`, `track_order`, or `cancel_order`):
- `0–14s`: `PLACED`
- `15–29s`: `ACCEPTED`
- `30–44s`: `PREPARING`
- `45–59s`: `OUT_FOR_DELIVERY`
- `60s+`: `DELIVERED`

`cancel_order` advances the status first and permits cancellation only while the order is in `PLACED`, `ACCEPTED`, or `PREPARING` (strictly before `OUT_FOR_DELIVERY`).
