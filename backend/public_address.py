"""
The address under which people reach this program. Render, or Caddy on an institution's own server, takes https and passes the
request on as http. What is printed on a door or sent with a key must still name the https address.
"""

from __future__ import annotations

import os
from typing import List

from starlette.requests import Request


def is_https(request: Request) -> bool:
    """Whether the person's own connection is encrypted."""
    first = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()  # each entrance on the way adds one
    return request.url.scheme == "https" or first == "https"


def public_address(request: Request) -> str:
    address = str(request.base_url)
    return "https://" + address.removeprefix("http://") if is_https(request) and address.startswith("http://") else address


def trusted_hops() -> int:
    return max(0, int(os.getenv("TRUSTED_PROXY_HOPS", "0") or "0"))


def passed_on(request: Request) -> List[str]:
    """The addresses in X-Forwarded-For: each entrance on the way adds the one it saw at the end, the visitor can write anything before."""
    return [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]


def sender_of(request: Request) -> str:
    """
    The network address a request came from. Only the entry added by our own proxy is trusted,
    because earlier entries in X-Forwarded-For are written by the caller.
    """
    hops, forwarded = trusted_hops(), passed_on(request)
    if hops and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"
