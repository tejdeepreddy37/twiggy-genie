"""Repeatable, non-destructive production smoke verification for Twiggy Genie.

Performs 9 independent checks against the deployed frontend and backend without
placing real orders, charging payments, or mutating existing user data.
Exits nonzero if any required check fails.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from typing import Any

import httpx

DEFAULT_FRONTEND_URL = os.environ.get(
    "SMOKE_FRONTEND_URL", "https://twiggy-genie-zeta-two.vercel.app"
)
DEFAULT_BACKEND_URL = os.environ.get(
    "SMOKE_BACKEND_URL", "https://twiggy-genie-api-outn.onrender.com"
)
EXPECTED_MCP_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _timed(fn: Any) -> tuple[Any, float]:
    t0 = time.perf_counter()
    res = fn()
    return res, (time.perf_counter() - t0) * 1000.0


def main() -> int:
    parser = argparse.ArgumentParser(description="Non-destructive production smoke verification")
    parser.add_argument("--frontend-url", default=DEFAULT_FRONTEND_URL)
    parser.add_argument("--backend-url", default=DEFAULT_BACKEND_URL)
    parser.add_argument(
        "--expect-eval-enabled",
        action="store_true",
        default=True,
        help="Expect POST /api/eval/token to return 200 {token} for judged evaluation",
    )
    args = parser.parse_args()

    frontend = args.frontend_url.rstrip("/")
    backend = args.backend_url.rstrip("/")
    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    email = f"smoke_{uuid.uuid4().hex[:10]}@example.com"
    password = f"SmokeTest!{uuid.uuid4().hex[:10]}"

    with httpx.Client(base_url=frontend, timeout=60.0, follow_redirects=True) as client:
        # 1. Frontend availability
        r_fe, ms = _timed(lambda: client.get("/"))
        record(
            "1. Frontend availability",
            r_fe.status_code == 200 and "<app-root" in r_fe.text.lower(),
            f"HTTP {r_fe.status_code} ({ms:.1f}ms)",
        )

        # 2. Backend health and database connectivity
        r_be, ms = _timed(lambda: httpx.get(f"{backend}/health", timeout=60.0))
        be_ok = r_be.status_code == 200 and r_be.json().get("database") == "connected"
        record("2. Backend /health & DB", be_ok, f"HTTP {r_be.status_code} {r_be.text} ({ms:.1f}ms)")

        # 3. Registration and login using disposable test account
        r_reg, ms_reg = _timed(
            lambda: client.post(
                "/auth/register",
                json={
                    "email": email,
                    "password": password,
                    "profile": {"diet": "veg", "default_city": "Bengaluru", "allergens": []},
                },
            )
        )
        r_login, ms_log = _timed(
            lambda: client.post("/auth/login", json={"email": email, "password": password})
        )
        tok = r_login.json().get("access_token") if r_login.status_code == 200 else None
        auth_ok = r_reg.status_code == 201 and r_login.status_code == 200 and bool(tok)
        record(
            "3. Disposable register & login",
            auth_ok,
            f"register={r_reg.status_code} ({ms_reg:.1f}ms), login={r_login.status_code} ({ms_log:.1f}ms)",
        )
        if not tok:
            return 1
        hdr = {"Authorization": f"Bearer {tok}"}

        # 4. Authenticated profile/location validation
        r_prof, ms = _timed(lambda: client.get("/profile", headers=hdr))
        prof_ok = r_prof.status_code == 200 and r_prof.json().get("default_city") == "Bengaluru"
        record(
            "4. Authenticated profile check",
            prof_ok,
            f"HTTP {r_prof.status_code} city={r_prof.json().get('default_city')} ({ms:.1f}ms)",
        )

        # 5. MCP initialize and session handling
        r_init, ms = _timed(
            lambda: client.post(
                "/mcp",
                headers=hdr,
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            )
        )
        mcp_sid = r_init.headers.get("Mcp-Session-Id")
        init_ok = r_init.status_code == 200 and bool(mcp_sid)
        record("5. MCP initialize & session", init_ok, f"HTTP {r_init.status_code} has_sid={bool(mcp_sid)} ({ms:.1f}ms)")

        # 6. Availability of all 8 MCP tools
        mcp_hdr = {**hdr, "Mcp-Session-Id": mcp_sid or ""}
        r_tools, ms = _timed(
            lambda: client.post(
                "/mcp",
                headers=mcp_hdr,
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
        )
        names = (
            {t["name"] for t in r_tools.json().get("result", {}).get("tools", [])}
            if r_tools.status_code == 200
            else set()
        )
        record(
            "6. MCP 8 tools available",
            names == EXPECTED_MCP_TOOLS,
            f"HTTP {r_tools.status_code} count={len(names)} ({ms:.1f}ms)",
        )
        client.delete("/mcp", headers=mcp_hdr)

        # 7. Preview rejection when delivery information is missing
        r_menu = client.get("/api/v1/restaurants/R001/menu", headers=hdr)
        dishes = r_menu.json().get("dishes", []) if r_menu.status_code == 200 else []
        dish_id = dishes[0]["id"] if dishes else "D0001"
        client.post("/api/v1/cart/items", headers=hdr, json={"dish_id": dish_id, "quantity": 1})

        r_prev_missing, ms = _timed(lambda: client.post("/api/v1/orders/preview", headers=hdr, json={}))
        missing_ok = r_prev_missing.status_code == 422 and r_prev_missing.json().get("code") in {
            "DELIVERY_ADDRESS_REQUIRED",
            "COORDINATES_REQUIRED",
        }
        record(
            "7. Preview rejected without delivery info",
            missing_ok,
            f"HTTP {r_prev_missing.status_code} code={r_prev_missing.json().get('code')} ({ms:.1f}ms)",
        )

        # 8. Preview succeeds when valid delivery information is supplied (no order placed)
        client.patch(
            "/profile",
            headers=hdr,
            json={
                "default_city": "Bengaluru",
                "default_address": "12 Indiranagar 100ft Rd, Bengaluru",
                "default_lat": 12.9784,
                "default_lng": 77.6408,
            },
        )
        r_prev_ok, ms = _timed(lambda: client.post("/api/v1/orders/preview", headers=hdr, json={}))
        prev_ok = r_prev_ok.status_code == 200 and bool(r_prev_ok.json().get("confirmation_token"))
        record(
            "8. Preview succeeds with valid location",
            prev_ok,
            f"HTTP {r_prev_ok.status_code} total_paise={r_prev_ok.json().get('total_paise')} ({ms:.1f}ms)",
        )
        client.delete("/api/v1/cart", headers=hdr)

        # 9. Evaluation-token endpoint check
        r_eval, ms = _timed(
            lambda: client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
            )
        )
        if args.expect_eval_enabled:
            eval_tok = r_eval.json().get("token") if r_eval.status_code == 200 else None
            eval_iso = (
                client.get("/api/v1/cart", headers={"Authorization": f"Bearer {eval_tok}"}).status_code == 401
                if eval_tok
                else False
            )
            eval_ok = r_eval.status_code == 200 and bool(eval_tok) and eval_iso
            record(
                "9. POST /api/eval/token (enabled + isolated)",
                eval_ok,
                f"HTTP {r_eval.status_code} scope_isolated={eval_iso} ({ms:.1f}ms)",
            )
        else:
            record(
                "9. POST /api/eval/token (disabled)",
                r_eval.status_code == 404,
                f"HTTP {r_eval.status_code} ({ms:.1f}ms)",
            )

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\nSMOKE SUMMARY: {passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
