"""
OmniSpace SVG Digital Twin & Room Label Sanitizer (Step 4).

Validates and strips executable attributes (onload, onclick, onerror, etc.),
<script>/<foreignObject> elements, javascript:/data: URIs, and external href
references whenever floorplan SVGs or custom room labels are ingested or rendered.
"""

from __future__ import annotations

import html
import re
from typing import Tuple


_FORBIDDEN_TAG_BLOCK_RE = re.compile(
    r"<\s*(script|foreignobject|iframe|object|embed|style)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_FORBIDDEN_SELF_CLOSING_TAG_RE = re.compile(
    r"<\s*(script|foreignobject|iframe|object|embed)\b[^>]*?/?>",
    re.IGNORECASE,
)
_EVENT_HANDLER_ATTR_RE = re.compile(
    r"""\s+on[a-zA-Z0-9_\-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""",
    re.IGNORECASE,
)
_EXTERNAL_HREF_ATTR_RE = re.compile(
    r"""\s+(?:xlink:)?href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.IGNORECASE,
)
_DANGEROUS_URI_RE = re.compile(r"^\s*(javascript|vbscript|data|http|https|ftp):", re.IGNORECASE)
_SVG_PATH_SAFE_RE = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9.,\-\s]+$")


def sanitize_svg_markup(svg_text: str) -> Tuple[str, int]:
    """
    Strip executable scripts, inline event handlers (onload, onclick, etc.),
    and external href/xlink:href attributes from SVG floorplan markup.
    Returns (sanitized_svg, stripped_count).
    """
    if not svg_text:
        return "", 0
    stripped = 0
    cleaned = svg_text

    cleaned, c1 = _FORBIDDEN_TAG_BLOCK_RE.subn("", cleaned)
    stripped += c1

    cleaned, c2 = _FORBIDDEN_SELF_CLOSING_TAG_RE.subn("", cleaned)
    stripped += c2

    cleaned, c3 = _EVENT_HANDLER_ATTR_RE.subn("", cleaned)
    stripped += c3

    def _filter_href(match: re.Match[str]) -> str:
        nonlocal stripped
        val = (match.group(1) or match.group(2) or match.group(3) or "").strip()
        # Allow only internal fragment references (#id)
        if val.startswith("#") and not _DANGEROUS_URI_RE.match(val):
            return match.group(0)
        stripped += 1
        return ""

    cleaned = _EXTERNAL_HREF_ATTR_RE.sub(_filter_href, cleaned)
    return cleaned, stripped


def sanitize_svg_path_d(path_d: str) -> str:
    """Validate an SVG path `d` attribute contains only safe SVG path commands and numbers."""
    candidate = (path_d or "").strip()
    if not candidate:
        return ""
    if not _SVG_PATH_SAFE_RE.match(candidate):
        raise ValueError("Invalid SVG path data: contains disallowed characters or executable content.")
    return candidate


def sanitize_room_label(label: str, max_len: int = 120) -> str:
    """Strip HTML/SVG tags and event-handler payloads from custom room labels."""
    raw = (label or "").strip()
    if not raw:
        return ""
    cleaned, _ = sanitize_svg_markup(raw)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    cleaned = re.sub(r"(?i)javascript\s*:", "", cleaned)
    cleaned = html.escape(cleaned.strip(), quote=False)
    return cleaned[:max_len]
