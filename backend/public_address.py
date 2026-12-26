"""
The address under which people reach this program. Render, or Caddy on an institution's own server, takes https and passes the
request on as http. What is printed on a door or sent with a key must still name the https address.
"""

from __future__ import annotations

from starlette.requests import Request


def is_https(request: Request) -> bool:
    """Whether the person's own connection is encrypted."""
    first = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()  # each entrance on the way adds one
    return request.url.scheme == "https" or first == "https"


def public_address(request: Request) -> str:
    address = str(request.base_url)
    return "https://" + address.removeprefix("http://") if is_https(request) and address.startswith("http://") else address
