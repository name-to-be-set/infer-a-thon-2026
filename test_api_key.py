#!/usr/bin/env python3
"""
Verify the Superlinked (SIE) key the project is allowed to use.

Run:  python test_api_key.py

The key must live in .env (gitignored), never in a committed file. With no key
the app runs in deterministic MOCK mode and this script only reports that.
"""

import json
import sys
from pathlib import Path


def _configured_key():
    """Read the key from .env via the app settings, never print it."""
    try:
        from app.config import settings
    except Exception as exc:  # pragma: no cover - dependency guard
        print(f"[ERROR] Could not load app settings: {exc}")
        return None
    key = (settings.SIE_API_KEY or "").strip()
    if not key or "YOUR_API_KEY" in key:
        return None
    return key


def test_mcp_config():
    """Check the optional MCP config (mcp.json is gitignored)."""
    path = Path("mcp.json")
    if not path.exists():
        print("[INFO] No mcp.json (optional; the app reads .env).")
        return True
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print("[ERROR] mcp.json is not valid JSON.")
        return False
    sie_config = config.get("superlinked")
    if not sie_config:
        print("[ERROR] 'superlinked' section missing from mcp.json.")
        return False
    key = sie_config.get("api_key", "")
    if "YOUR_API_KEY" in key or not key.startswith("sk-sie-"):
        print("[ERROR] mcp.json has a placeholder or invalid API key.")
        return False
    print("[OK] mcp.json has a Superlinked key (value hidden).")
    return True


def test_env_file():
    """Check .env presence without ever printing the key."""
    path = Path(".env")
    if not path.exists():
        print("[INFO] No .env — MOCK mode (offline, deterministic).")
        return True
    content = path.read_text(encoding="utf-8")
    print("[OK] .env found (key value hidden).")
    if "DATABASE_URL" not in content:
        print("[INFO] DATABASE_URL not set; default SQLite path is used.")
    return True


def test_live_sie():
    """Make one real SIE call: proof the key works, not just config parsing."""
    key = _configured_key()
    if not key:
        print("[INFO] No live SIE key in .env — skipping live call (MOCK mode).")
        return True

    from app.sie_client import SIEGateway

    gateway = SIEGateway(api_key=key)
    if not gateway.live:
        print("[ERROR] SIE SDK not initialised — check sie-sdk install and key.")
        return False

    try:
        embed = gateway.encode("maggi 2 min")
        rerank = gateway.rerank(
            "magi noodles", ["Maggi Masala 12-pack | Maggi 2 min | magi noodles"]
        )
    except Exception as exc:
        print(f"[ERROR] Live SIE call failed: {exc}")
        return False

    if embed.mock or rerank.mock or not rerank.data.get("scores"):
        print("[ERROR] SIE fell back to MOCK — check the key/credits.")
        return False
    print(
        f"[OK] Live SIE verified: embed={embed.model}, "
        f"rerank={rerank.model}, score={rerank.data['scores'][0]:.3f}"
    )
    return True


if __name__ == "__main__":
    ok = test_mcp_config() and test_env_file() and test_live_sie()
    if ok:
        print("\n[OK] Superlinked configuration verified.")
        print("If this key was ever committed/pushed, regenerate it and keep only .env.")
    else:
        print("\n[ERROR] Superlinked verification failed.")
    sys.exit(0 if ok else 1)
