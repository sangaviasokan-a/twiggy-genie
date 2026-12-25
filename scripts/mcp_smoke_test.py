#!/usr/bin/env python3
"""End-to-end MCP smoke test using the official Python MCP client.

Starts the MCP server on a free port, connects over Streamable HTTP with a
bearer token, lists the tools, and drives a complete order through all eight of
them. Also proves that an unauthenticated request is rejected.

    python scripts/mcp_smoke_test.py
"""
from __future__ import annotations

import asyncio
import os
import socket
import sys
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND / 'twiggy.db'}")

import uvicorn  # noqa: E402
import httpx2  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.mcp_server.server import create_app  # noqa: E402

EXPECTED_TOOLS = [
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ServerThread(threading.Thread):
    def __init__(self, port: int):
        super().__init__(daemon=True)
        config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.port = port

    def run(self) -> None:
        self.server.run()

    def wait_ready(self, timeout: float = 30.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.1)
        raise RuntimeError("MCP server did not start")


def get_token() -> str:
    """Mint an eval token straight from the API layer (no server needed)."""
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        response = client.post("/api/eval/token", json={
            "diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 5000,
        })
        response.raise_for_status()
        return response.json()["token"]


def text_of(result) -> str:
    """Flatten an MCP CallToolResult into readable text."""
    chunks: list[str] = []
    for block in getattr(result, "content", []) or []:
        chunks.append(getattr(block, "text", "") or "")
    if not chunks and getattr(result, "structured_content", None):
        chunks.append(str(result.structured_content))
    return "\n".join(chunks)


async def run(port: int, token: str) -> int:
    url = f"http://127.0.0.1:{port}{settings.mcp_path}"
    failures = 0

    def check(label: str, condition: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if condition else "FAIL"
        if not condition:
            failures += 1
        print(f"  [{status}] {label}" + (f" — {detail[:160]}" if detail and not condition else ""))

    # 1. Unauthenticated request must be rejected.
    async with httpx2.AsyncClient() as raw:
        response = await raw.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                             "params": {}})
        check("unauthenticated request rejected (401)", response.status_code == 401,
              f"got {response.status_code}")

    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30.0) as http_client:
        async with streamable_http_client(url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                tools = await session.list_tools()
                names = sorted(t.name for t in tools.tools)
                check("exactly 8 tools exposed", len(names) == 8, str(names))
                check("all required tools present",
                      sorted(EXPECTED_TOOLS) == names, str(names))

                # 2. Discovery
                result = await session.call_tool("search_restaurants",
                                                 {"city": "Bengaluru", "limit": 3})
                body = text_of(result)
                check("search_restaurants returns data", not result.is_error and "R0" in body or "restaurants" in body.lower(),
                      body[:200])

                # Pick a real dish from a menu
                menu = await session.call_tool("get_menu", {"restaurant_id": "R001"})
                menu_body = text_of(menu)
                check("get_menu returns R001", not menu.is_error and "Chaat Hub 1" in menu_body,
                      menu_body[:200])

                import json as _json
                dishes = []
                try:
                    payload = _json.loads(menu_body)
                    dishes = [d for d in payload.get("dishes", []) if d.get("compatible")]
                except Exception:
                    pass
                check("get_menu exposes compatible dishes", bool(dishes), menu_body[:200])
                dish_id = dishes[0]["id"] if dishes else "D0001"

                # 3. Cart
                added = await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 2})
                added_ok = False
                try:
                    added_ok = bool(_json.loads(text_of(added)).get("ok"))
                except Exception:
                    added_ok = not added.is_error
                check("add_to_cart succeeds", added_ok, text_of(added)[:200])

                cart = await session.call_tool("view_cart", {})
                cart_body = text_of(cart)
                check("view_cart shows the item", not cart.is_error and dish_id in cart_body,
                      cart_body[:200])

                # 4. Preview
                preview = await session.call_tool("preview_order", {})
                preview_body = text_of(preview)
                confirmation_id = None
                try:
                    confirmation_id = _json.loads(preview_body).get("confirmation_id")
                except Exception:
                    pass
                check("preview_order mints a confirmation id", bool(confirmation_id),
                      preview_body[:200])

                # 5. Place
                if confirmation_id:
                    placed = await session.call_tool("place_order", {
                        "confirmation_id": confirmation_id,
                        "approve_over_threshold": True,
                        "allow_over_budget": True,
                    })
                    placed_body = text_of(placed)
                    order_id = None
                    try:
                        order_id = _json.loads(placed_body).get("order_id")
                    except Exception:
                        pass
                    check("place_order creates an order", bool(order_id), placed_body[:200])

                    # 6. Reuse must fail
                    reuse = await session.call_tool("place_order", {"confirmation_id": confirmation_id})
                    check("confirmation id cannot be reused",
                          "confirmation_already_used" in text_of(reuse), text_of(reuse)[:160])

                    # 7. Track
                    tracked = await session.call_tool("track_order", {"order_id": order_id})
                    check("track_order returns status", "PLACED" in text_of(tracked) or "status" in text_of(tracked),
                          text_of(tracked)[:160])

                    # 8. Cancel
                    cancelled = await session.call_tool("cancel_order", {"order_id": order_id})
                    check("cancel_order cancels", "CANCELLED" in text_of(cancelled), text_of(cancelled)[:160])

                # 9. Bad input handled gracefully
                bad = await session.call_tool("add_to_cart", {"dish_id": "D9999", "quantity": 1})
                check("invalid dish handled gracefully", "dish_not_found" in text_of(bad), text_of(bad)[:160])

    return failures


def main() -> int:
    port = free_port()
    server = ServerThread(port)
    server.start()
    server.wait_ready()
    print(f"MCP server listening on http://127.0.0.1:{port}{settings.mcp_path}")

    token = get_token()
    print("Bearer token acquired via /api/eval/token")
    print("Running MCP client checks…")

    failures = asyncio.run(run(port, token))
    print()
    if failures:
        print(f"{failures} check(s) failed")
        return 1
    print("All MCP checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
