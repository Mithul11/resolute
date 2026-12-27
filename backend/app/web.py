"""Hosting: serve the built frontend, and find the visitor's network address.

FastAPI serves frontend/dist on the same origin as the API, so there is no CORS.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

# resolute/backend/app/web.py -> resolute/frontend/dist
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def serve_frontend(api: FastAPI, dist: Path) -> bool:
    """Serve the built site at "/". Call it after every API route, which then win. False if not built."""
    if not (dist / "index.html").is_file():
        return False
    api.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return True


def cache_control(path: str) -> str | None:
    """Built files have a hash in their name and never change; the page itself is always checked."""
    if path.startswith("/assets/"):
        return "public, max-age=31536000, immutable"
    return "no-cache" if path in ("/", "/index.html") else None


def client_address(request: Request, trust_proxy: bool) -> str:
    """The address the per-network limit counts.

    Behind Render, Cloudflare sets CF-Connecting-IP itself and replaces one sent by a visitor.
    The first X-Forwarded-For entry can be faked, so only the last one, added by the nearest
    proxy, is used, and only when Cloudflare's header is missing.
    """
    if trust_proxy:
        if address := request.headers.get("cf-connecting-ip", "").strip():
            return address
        if last := request.headers.get("x-forwarded-for", "").split(",")[-1].strip():
            return last
    return request.client.host if request.client else "unknown"
