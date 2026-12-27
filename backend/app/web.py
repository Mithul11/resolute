"""Hosting: serve the built frontend, and find the visitor's network address.

FastAPI serves frontend/dist on the same origin as the API, so there is no CORS.
"""

from __future__ import annotations

import hmac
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


def client_address(request: Request, trust_proxy: bool, origin_secret: str = "") -> str:
    """The address the per-network limit counts. A visitor can't choose it.

    - Through Vercel: Vercel replaces X-Forwarded-For with the visitor's address, so its first
      entry is right. Anyone can send that header straight to Render, so it is believed only
      with the secret Vercel adds (frontend/vercel.json).
    - Straight to Render: Cloudflare sets CF-Connecting-IP itself and replaces one a visitor
      sent. If it is missing, only the last X-Forwarded-For entry, from the nearest proxy, is used.
    """
    if trust_proxy:
        sent = request.headers.get("x-origin-secret", "")
        from_vercel = bool(origin_secret) and hmac.compare_digest(sent.encode(), origin_secret.encode())
        if from_vercel and (first := request.headers.get("x-forwarded-for", "").split(",")[0].strip()):
            return first
        if address := request.headers.get("cf-connecting-ip", "").strip():
            return address
        if last := request.headers.get("x-forwarded-for", "").split(",")[-1].strip():
            return last
    return request.client.host if request.client else "unknown"
