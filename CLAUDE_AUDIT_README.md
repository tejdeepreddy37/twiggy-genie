# Twiggy Genie — Post-Remediation Independent Audit Guide (M1–M3)

## 1. What Twiggy Genie Does
Twiggy Genie is a security-first, transactional AI food-ordering backend built for the **AccioJob India AI Open 2026 Round 2** challenge. It provides restaurant discovery, profile-safe menu filtering, single-restaurant cart management, cryptographic snapshot-bound order previews, high-value (> ₹2,000) consent enforcement, atomic order placement, deterministic order-status tracking, and cancellation over both REST (`/api/v1/*`) and a Remote Streamable HTTP MCP server (`/mcp`).

## 2. Requirements & Technology Stack
- **Python:** Python 3.11+ (verified on Python 3.14.7)
- **Framework:** FastAPI, Pydantic v2, Pydantic Settings, Uvicorn
- **Database & ORM:** PostgreSQL 16, SQLAlchemy 2.x (synchronous), psycopg 3 (`psycopg[binary]`), Alembic
- **Security:** `argon2-cffi` (Argon2id password hashing), `PyJWT` (`HS256`-only stateless JWTs)
- **Testing:** `pytest`, `httpx` with isolated per-test PostgreSQL temporary schemas (`twiggy_genie_test`)

## 3. Project Architecture
Modular monolith following the frozen [ARCHITECTURE.md](ARCHITECTURE.md):
- **Shared Domain Services (`backend/app/services/`):** Single business-logic layer shared by REST routers and `/mcp` handlers.
- **Explicit Commit-Before-Response Transactions:** `get_db_tx` opens and cleans up transactions while mutating endpoints and `/mcp` commit explicitly before returning `200`/`201` responses.
- **Integer-Paise Pricing:** All monetary amounts are stored and computed as integer paise (`100 paise = ₹1`).

## 4. Summary of M3 Audit Remediation (H1–H4) & M4 Readiness
- **H1 — MCP High-Value Acknowledgement:** `place_order` on `/mcp` supports `high_value_acknowledged: bool = False`. When `True` for an unused high-value (> ₹2,000) confirmation owned by the authenticated user, `/mcp` calls `OrderConfirmationService.acknowledge_high_value(...)` and `OrderService.place_order(...)` atomically in the same transaction (preserving idempotent replays via `idempotency_key` and leaving REST `POST /api/v1/orders` strict on server-recorded acknowledgement).
- **H2 — Commit Before Successful Response:** All mutating REST endpoints (`/auth/register`, `/profile`, `/api/eval/token`, `/api/v1/cart*`, `/api/v1/orders/*`, `/api/v1/order-confirmations/*/acknowledge-high-value`) and `/mcp` `tools/call` commit explicitly via `db.commit()` before returning HTTP `200`/`201`. Failed writes roll back cleanly.
- **H3 — Non-Blocking Event Loop & DB Timeouts:** `/mcp` `tools/call` runs `_dispatch_tool_call_with_tx` via FastAPI `run_in_threadpool(...)` on a single thread per request so synchronous SQLAlchemy calls never block the asyncio event loop or `/health`. `create_db_engine()` configures PostgreSQL `lock_timeout` (default `5000ms`) and `statement_timeout` (default `15000ms`) via `connect_args`.
- **H4 — Strict MCP Validation & Error Handling:** `SearchRestaurantsInput` and `PreviewOrderInput` validate paired, finite coordinates; `_dispatch_tool_call_with_tx` catches `ValidationError`, `ValueError`, `DomainError`, `OperationalError`, and unexpected `Exception`s cleanly (returning structured MCP `isError=True` responses without leaking tracebacks/URLs and rolling back failed transactions).
- **M4 Readiness Safeguards:** `/mcp` `get_menu` unconditionally forces `apply_profile_filters=True` so LLM arguments cannot bypass diet or allergen restrictions; `ConversationSessionService` restricts session access and tightening to the owning `user_id`.

## 5. Implemented Milestones vs. Planned Features
- **Implemented (M1–M3):** 10-table PostgreSQL schema + Alembic migration + seeded catalog, `CatalogService`, `GuardrailService`, `EtaService`, `CartService`, `OrderConfirmationService`, `OrderService`, `AuthService`, `ConversationSessionService`, `/auth/*`, `/profile`, `/api/eval/token`, `/api/v1/*` REST APIs, and Streamable HTTP `/mcp` server with all 8 tools.
- **Planned:** **M4** (Gemini AI Orchestrator + `/api/v1/chat`), **M5** (Angular frontend), **M6** (40-intent + adversarial evaluation suite).

## 6. Setup, Migration & Test Commands
1. Copy `.env.example` to `.env` and set `DATABASE_URL` and a 32+ character `JWT_SECRET_KEY`.
2. Start PostgreSQL 16 (e.g., `docker compose up -d`).
3. Install backend dependencies: `cd backend && pip install -e ".[dev]"`.
4. Run Alembic migrations: `cd backend && alembic upgrade head`.
5. Verify schema consistency: `cd backend && alembic check`.
6. Seed catalog: `cd backend && python -m app.db.seed --confirm-db <db_name>`.
7. Run server: `cd backend && uvicorn app.main:app --reload`.
8. Run tests (targets local `twiggy_genie_test` with isolated per-test schemas):
   ```bash
   cd backend && ./.venv/bin/pytest -v
   ```

## 7. Actual Verification Results
- **Full pytest suite (`./.venv/bin/pytest -v`):** **137 passed** in 19.75s (0 failures, 0 skipped), including `tests/test_remediation_h1_h4.py` and `tests/test_mcp_server.py`.
- **Alembic check (`./.venv/bin/alembic check`):** `No new upgrade operations detected.`
- **`git diff --check`:** exited with code `0`.
