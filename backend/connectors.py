"""
OmniSpace Stage 4: Pilot Hardware & Calendar Connectors.

Zero external dependencies (100% Python stdlib) for free-tier Render deployment:
1. CalendarICSConnector — Real RFC 5545 Google Calendar / ICS timetable sync
   (inbound .ics upload / live URL fetch with SSRF protection + outbound .ics export)
   with mandatory GDPR/DPDP zero-PII scrubbing.
2. QRPlaqueRenderer — Real ISO/IEC 18004 scannable QR code generator outputting
   print-ready door plaques in SVG, raw scannable PNG, and batch block print sheets.
3. WiFiSNMPCollector — Zero-PII AP-to-Space occupancy collector supporting Cisco/Aruba
   SNMP, UniFi/Meraki client counts, optional X-Connector-Key auth, downloadable LAN
   collector script, and 2-week shadow pilot spot-check logging.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import os
import re
import struct
import urllib.parse
import urllib.request
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend import outbound
from backend.archive import KINDS
from backend.core import (
    ROLE_PERMISSIONS,
    OmniSpaceStore,
    PermissionDeniedError,
    ZeroPIIViolationError,
    campus_timezone,
    campus_when,
    class_title,
    iso_now,
    parse_iso,
    stays_where_it_is,
    utc_now,
    validate_zero_pii,
)
from backend.days_off import settle
from backend.engines import RBACEnforcer, SanitizedETLWorker, priority_from_name
from backend.ics_calendar import read_calendar
from backend.room_names import RoomNames, building_called

# ==============================================================================
# 1. Pure-Python ISO/IEC 18004 QR Code Generator (Byte Mode, EC Level M, V1–V10)
# ==============================================================================

# (total_codewords, ec_codewords_per_block, num_blocks, data_codewords_total) for EC Level M
_QR_VERSION_PARAMS: Dict[int, Tuple[int, int, int, int]] = {
    1: (26, 10, 1, 16),
    2: (44, 16, 1, 28),
    3: (70, 26, 1, 44),
    4: (100, 18, 2, 64),
    5: (134, 24, 2, 86),
    6: (172, 16, 4, 108),
    7: (196, 18, 4, 124),
    8: (242, 22, 4, 154),
    9: (292, 22, 5, 182),
    10: (346, 26, 5, 216),
}

# Exact group-1 / group-2 block structure for EC Level M: (g1_blocks, g1_data_cw, g2_blocks, g2_data_cw)
_QR_BLOCK_LAYOUT: Dict[int, Tuple[int, int, int, int]] = {
    1: (1, 16, 0, 0),
    2: (1, 28, 0, 0),
    3: (1, 44, 0, 0),
    4: (2, 32, 0, 0),
    5: (2, 43, 0, 0),
    6: (4, 27, 0, 0),
    7: (4, 31, 0, 0),
    8: (2, 38, 2, 39),
    9: (3, 36, 2, 37),
    10: (4, 43, 1, 44),
}

_QR_ALIGN_POSITIONS: Dict[int, List[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

# Precomputed 15-bit format strings for EC Level M (00) and masks 0..7 (XORed with 0x5412)
_QR_FORMAT_M: List[int] = [
    0x5412, 0x5125, 0x5E7C, 0x5B4B, 0x45F9, 0x40CE, 0x4F97, 0x4AA0,
]

# Precomputed 18-bit version info for versions 7..10
_QR_VERSION_INFO: Dict[int, int] = {
    7: 0x07C94,
    8: 0x085BC,
    9: 0x09A99,
    10: 0x0A4D3,
}


def _gf_init() -> Tuple[List[int], List[int]]:
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_GF_EXP, _GF_LOG = _gf_init()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coef in enumerate(poly):
            next_poly[j] ^= coef
            next_poly[j + 1] ^= _gf_mul(coef, root)
        poly = next_poly
    return poly


def _rs_compute_ec(data: List[int], ec_len: int) -> List[int]:
    gen = _rs_generator_poly(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data):]


def encode_qr_matrix(text: str) -> List[List[int]]:
    """
    Encode UTF-8 text into a scannable ISO/IEC 18004 QR matrix (0=light, 1=dark).
    Uses Byte mode, Error Correction Level M, Versions 1..10 (up to 213 bytes).
    """
    raw = text.encode("utf-8")
    version = None
    for v in range(1, 11):
        # Byte mode header: 4 bits mode + (8 bits len for v<=9, 16 bits for v>=10)
        len_bits = 8 if v <= 9 else 16
        capacity_bytes = (_QR_VERSION_PARAMS[v][3] * 8 - 4 - len_bits) // 8
        if len(raw) <= capacity_bytes:
            version = v
            break
    if version is None:
        raw = raw[:210]
        version = 10

    _total_cw, ec_per_block, _num_blocks, data_cw_total = _QR_VERSION_PARAMS[version]
    len_bits = 8 if version <= 9 else 16

    # Build bit stream: 0100 (Byte mode) + length + payload + terminator + padding
    bits: List[int] = [0, 1, 0, 0]
    for shift in range(len_bits - 1, -1, -1):
        bits.append((len(raw) >> shift) & 1)
    for b in raw:
        for shift in range(7, -1, -1):
            bits.append((b >> shift) & 1)

    max_bits = data_cw_total * 8
    for _ in range(min(4, max_bits - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: List[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for j in range(8):
            val = (val << 1) | bits[i + j]
        data_cw.append(val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < data_cw_total:
        data_cw.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    # Split into blocks and interleave data + RS error-correction codewords
    g1_b, g1_len, g2_b, g2_len = _QR_BLOCK_LAYOUT[version]
    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    offset = 0
    for _ in range(g1_b):
        blk = data_cw[offset : offset + g1_len]
        offset += g1_len
        data_blocks.append(blk)
        ec_blocks.append(_rs_compute_ec(blk, ec_per_block))
    for _ in range(g2_b):
        blk = data_cw[offset : offset + g2_len]
        offset += g2_len
        data_blocks.append(blk)
        ec_blocks.append(_rs_compute_ec(blk, ec_per_block))

    interleaved: List[int] = []
    max_data_len = max(len(b) for b in data_blocks)
    for i in range(max_data_len):
        for blk in data_blocks:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_per_block):
        for ec in ec_blocks:
            interleaved.append(ec[i])

    # Place function patterns on NxN grid
    size = 17 + 4 * version
    grid = [[0] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            is_func[r][c] = True

    def draw_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, 1 if (in_outer and (on_border or in_center)) else 0)

    draw_finder(0, 0)
    draw_finder(0, size - 7)
    draw_finder(size - 7, 0)

    # Alignment patterns
    align = _QR_ALIGN_POSITIONS[version]
    for r_pos in align:
        for c_pos in align:
            if is_func[r_pos][c_pos]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (max(abs(dr), abs(dc)) in (0, 2)) else 0
                    set_func(r_pos + dr, c_pos + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        if not is_func[6][i]:
            set_func(6, i, 1 if i % 2 == 0 else 0)
        if not is_func[i][6]:
            set_func(i, 6, 1 if i % 2 == 0 else 0)

    # Dark module
    set_func(4 * version + 9, 8, 1)

    # Reserve format info areas
    for i in range(9):
        if not is_func[8][i]:
            set_func(8, i, 0)
        if not is_func[i][8]:
            set_func(i, 8, 0)
    for i in range(size - 8, size):
        set_func(8, i, 0)
        set_func(i, 8, 0)

    # Version info (v >= 7)
    if version in _QR_VERSION_INFO:
        vinfo = _QR_VERSION_INFO[version]
        for i in range(18):
            bit = (vinfo >> i) & 1
            r = i // 3
            c = size - 11 + (i % 3)
            set_func(r, c, bit)
            set_func(c, r, bit)

    # Place data bits in upward/downward zigzag columns
    bit_stream: List[int] = []
    for cw in interleaved:
        for shift in range(7, -1, -1):
            bit_stream.append((cw >> shift) & 1)

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    grid[r][c] = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
        col -= 2
        upward = not upward

    # Apply mask pattern 0 ((r + c) % 2 == 0) — fast, valid, and reliable across all scanners
    mask_id = 0
    for r in range(size):
        for c in range(size):
            if not is_func[r][c] and (r + c) % 2 == 0:
                grid[r][c] ^= 1

    # Write 15-bit format information
    fmt = _QR_FORMAT_M[mask_id]
    # Around top-left finder
    fmt_coords_1 = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    fmt_coords_2 = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    for i in range(15):
        bit = (fmt >> (14 - i)) & 1
        r1, c1 = fmt_coords_1[i]
        r2, c2 = fmt_coords_2[i]
        grid[r1][c1] = bit
        grid[r2][c2] = bit

    return grid


def render_qr_png_bytes(text: str, scale: int = 8, border: int = 4) -> bytes:
    """Render a real scannable QR code as a valid 8-bit grayscale PNG using Python stdlib only."""
    matrix = encode_qr_matrix(text)
    n = len(matrix)
    img_size = (n + 2 * border) * scale

    raw_rows = bytearray()
    for y in range(img_size):
        raw_rows.append(0)  # PNG filter type 0 (None)
        my = y // scale - border
        for x in range(img_size):
            mx = x // scale - border
            is_dark = (0 <= my < n and 0 <= mx < n and matrix[my][mx] == 1)
            raw_rows.append(15 if is_dark else 255)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", img_size, img_size, 8, 0, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


class QRPlaqueRenderer:
    """Generates print-ready SVG door plaques, raw scannable PNGs, and block print sheets."""

    def __init__(self, store: OmniSpaceStore, rbac: Optional[RBACEnforcer] = None) -> None:
        self.store = store
        self.rbac = rbac or RBACEnforcer(store)

    def assert_can_print(self, role: str) -> None:
        """Dedicated QR Generator & Printer is restricted to CENTRAL_ADMIN only."""
        self.rbac.check(role, "manage_pilot")

    def room_of_door_code(self, tenant_id: str, qr_payload: str) -> Optional[Dict[str, Any]]:
        """The room of a code that hangs on its door. None for anything else, such as a room number that somebody typed."""
        raw = (qr_payload or "").strip()
        if "qr_room=" in raw:
            parsed = urllib.parse.urlparse(raw)
            qs = urllib.parse.parse_qs(parsed.query)
            qr_room = (qs.get("qr_room") or [""])[0].strip()
            if qr_room:
                sp = self.store.get_by_tenant(self.store.spaces, tenant_id, qr_room)
                self._assert_plaque_token(tenant_id, sp, (qs.get("plaque") or [""])[0].strip())
                return sp

        upper = raw.upper()
        for sp in self._longest_code_first(tenant_id):
            code = sp["code"].upper()
            if upper.startswith(f"PLQ-{code}-"):
                self._assert_plaque_token(tenant_id, sp, raw)
                return sp
            if upper.startswith(f"QR-{code}-"):
                self._assert_rotating_token(tenant_id, sp, raw)
                return sp
        return None

    def _longest_code_first(self, tenant_id: str) -> List[Dict[str, Any]]:
        """So that LAB-1-2 is never read as LAB-1."""
        return sorted((s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id), key=lambda s: len(s["code"]), reverse=True)

    def resolve_qr_scan_payload(self, tenant_id: str, qr_payload: str, signed_only: bool = False) -> Dict[str, Any]:
        """Find the room of a scanned door code. Unless `signed_only`, a plain room code or id works too."""
        self.store._assert_tenant(tenant_id)
        raw = (qr_payload or "").strip()
        if not raw:
            raise ValueError("No code was read. Please scan it again.")
        room = self.room_of_door_code(tenant_id, raw)
        if room:
            return room
        if signed_only:
            raise PermissionDeniedError("Scan the code on the room's door to check in.")
        if raw in self.store.spaces and self.store.spaces[raw]["tenant_id"] == tenant_id:
            return self.store.spaces[raw]
        for sp in self._longest_code_first(tenant_id):
            code = sp["code"].upper()
            if re.search(rf"(?<![A-Z0-9]){re.escape(code)}(?![A-Z0-9])", raw.upper()):
                return sp

        raise ValueError(f"'{raw[:60]}' is not the code of any room here.")

    def _plaque_token(self, tenant_id: str, sp: Dict[str, Any]) -> str:
        sig = hmac.new(
            self.store.secret_key.encode(),
            f"{tenant_id}:{sp['space_id']}:plaque".encode(),
            hashlib.sha256,
        ).hexdigest()[:12]
        return f"PLQ-{sp['code']}-{sig}"

    def _assert_plaque_token(self, tenant_id: str, sp: Dict[str, Any], provided: str) -> None:
        # Only the signature counts, so a printed code still works after the room gets another code.
        expected = self._plaque_token(tenant_id, sp).rsplit("-", 1)[-1]
        if not hmac.compare_digest(expected.upper(), provided.rsplit("-", 1)[-1].upper()):
            raise PermissionDeniedError("This door QR code is not valid. Print a new one for this room.")

    def _assert_rotating_token(self, tenant_id: str, sp: Dict[str, Any], provided: str) -> None:
        """Rotating codes change every 5 minutes; the previous one still works for a slow scan."""
        window = int(utc_now().timestamp() // 300)
        for w in (window, window - 1):
            msg = f"{tenant_id}:{sp['space_id']}:{w}".encode()
            sig = hmac.new(self.store.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:20]
            if hmac.compare_digest(f"QR-{sp['code']}-{sig}".upper(), provided.upper()):
                return
        raise PermissionDeniedError("This QR code has expired. Scan the code on the screen again.")

    def build_checkin_url(self, tenant_id: str, space_id: str, base_url: str) -> Tuple[str, str]:
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        plaque_token = self._plaque_token(tenant_id, sp)
        clean_base = base_url.rstrip("/")
        url = f"{clean_base}/?qr_room={urllib.parse.quote(space_id)}&tenant={urllib.parse.quote(tenant_id)}&plaque={plaque_token}"
        return url, plaque_token

    def render_door_plaque_svg(
        self, tenant_id: str, space_id: str, base_url: str, role: Optional[str] = None
    ) -> str:
        if role is not None:
            self.assert_can_print(role)
        org = self.store._assert_tenant(tenant_id)
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        bldg = self.store.buildings.get(sp["building_id"], {})
        checkin_url, plaque_token = self.build_checkin_url(tenant_id, space_id, base_url)
        matrix = encode_qr_matrix(checkin_url)
        n = len(matrix)
        qr_box = 230.0
        cell = qr_box / n
        qr_x0 = (420.0 - qr_box) / 2.0
        qr_y0 = 205.0

        rects: List[str] = []
        for r in range(n):
            for c in range(n):
                if matrix[r][c]:
                    x = round(qr_x0 + c * cell, 2)
                    y = round(qr_y0 + r * cell, 2)
                    w = round(cell + 0.15, 2)
                    rects.append(f'<rect x="{x}" y="{y}" width="{w}" height="{w}" fill="#0f172a"/>')

        org_name = html.escape(org["name"][:44])
        room_code = html.escape(sp["code"])
        room_name = html.escape(sp["name"][:38])
        bldg_name = html.escape(bldg.get("name", "Campus Block")[:38])
        meta_line = html.escape(f"{bldg_name}  •  Capacity {sp['capacity']}  •  {sp['type'].replace('_', ' ').title()}")
        token_esc = html.escape(plaque_token)

        return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 595" width="420" height="595">
  <rect width="420" height="595" rx="18" fill="#ffffff" stroke="#cbd5e1" stroke-width="2"/>
  <rect x="0" y="0" width="420" height="84" rx="18" fill="#0f172a"/>
  <rect x="0" y="64" width="420" height="20" fill="#0f172a"/>
  <circle cx="34" cy="42" r="10" fill="#38bdf8"/>
  <text x="54" y="38" fill="#f8fafc" font-family="system-ui,-apple-system,sans-serif" font-size="18" font-weight="700">OmniSpace OS</text>
  <text x="54" y="58" fill="#94a3b8" font-family="system-ui,-apple-system,sans-serif" font-size="11">{org_name}</text>

  <text x="210" y="132" text-anchor="middle" fill="#0f172a" font-family="system-ui,-apple-system,sans-serif" font-size="42" font-weight="800">{room_code}</text>
  <text x="210" y="158" text-anchor="middle" fill="#334155" font-family="system-ui,-apple-system,sans-serif" font-size="16" font-weight="600">{room_name}</text>
  <text x="210" y="180" text-anchor="middle" fill="#64748b" font-family="system-ui,-apple-system,sans-serif" font-size="11.5">{meta_line}</text>

  <rect x="{qr_x0 - 14:.1f}" y="{qr_y0 - 14:.1f}" width="{qr_box + 28:.1f}" height="{qr_box + 28:.1f}" rx="12" fill="#f8fafc" stroke="#e2e8f0" stroke-width="2"/>
  {"".join(rects)}

  <text x="210" y="480" text-anchor="middle" fill="#0f172a" font-family="system-ui,-apple-system,sans-serif" font-size="17" font-weight="700">Scan with the camera of your phone</text>
  <text x="210" y="505" text-anchor="middle" fill="#334155" font-family="system-ui,-apple-system,sans-serif" font-size="12.5">Teachers: check in, free the room, report a fault</text>
  <text x="210" y="525" text-anchor="middle" fill="#334155" font-family="system-ui,-apple-system,sans-serif" font-size="12.5">Students: see if the room is free, and check in</text>
  <text x="210" y="565" text-anchor="middle" fill="#64748b" font-family="monospace" font-size="10">{token_esc}</text>
</svg>'''

    def render_door_plaque_png(
        self, tenant_id: str, space_id: str, base_url: str, role: Optional[str] = None
    ) -> bytes:
        if role is not None:
            self.assert_can_print(role)
        checkin_url, _ = self.build_checkin_url(tenant_id, space_id, base_url)
        return render_qr_png_bytes(checkin_url, scale=8, border=4)

    def render_block_plaques_html(
        self,
        tenant_id: str,
        base_url: str,
        building_id: Optional[str] = None,
        role: Optional[str] = None,
    ) -> str:
        if role is not None:
            self.assert_can_print(role)
        org = self.store._assert_tenant(tenant_id)
        spaces = self.store.get_enriched_spaces(tenant_id)
        if building_id:
            spaces = [s for s in spaces if s["building_id"] == building_id]
        cards = []
        for sp in spaces:
            svg = self.render_door_plaque_svg(tenant_id, sp["space_id"], base_url)
            cards.append(f'<div class="plaque-item">{svg}</div>')

        title = html.escape(f"QR codes for the doors of {org['name']}")
        return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>{title}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #f1f5f9; margin: 0; padding: 20px; color: #0f172a; }}
    .toolbar {{ display: flex; justify-content: space-between; align-items: center; max-width: 920px; margin: 0 auto 18px; background: #fff; padding: 12px 18px; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
    .btn {{ background: #0284c7; color: #fff; border: 0; padding: 8px 14px; border-radius: 7px; font-weight: 600; cursor: pointer; }}
    .grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 18px; max-width: 920px; margin: 0 auto; }}
    .plaque-item {{ display: flex; justify-content: center; page-break-inside: avoid; break-inside: avoid; }}
    .plaque-item svg {{ width: 100%; max-width: 420px; height: auto; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .toolbar {{ display: none; }}
      .grid {{ gap: 10px; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <div><strong>{title}</strong><br/><span style="font-size:12px;color:#475569">{len(spaces)} {"room" if len(spaces) == 1 else "rooms"}, two signs beside each other. Cut them out and put each one on its door.</span></div>
    <button class="btn" id="print">Print or save as PDF</button>
  </div>
  <div class="grid">{"".join(cards)}</div>
  <script src="/static/print.js"></script>
</body>
</html>'''


# ==============================================================================
# 2. Google Calendar / RFC 5545 ICS Timetable Sync Connector
# ==============================================================================
class CalendarICSConnector:
    """
    Puts the classes of a calendar file (Google Calendar, Outlook, registrar exports) into the timetable.
    The file itself is read by backend/ics_calendar.py. Reading the same file again changes nothing.
    """

    OWN_UID = "@omnispace.local"

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    @staticmethod
    def _scrub_pii_text(text: str) -> Tuple[str, int]:
        cleaned = " ".join(text.split())
        redactions = 0
        for pattern, token in SanitizedETLWorker.PRIVATE_TEXT:
            cleaned, cnt = pattern.subn(token, cleaned)
            redactions += cnt
        return cleaned, redactions

    def fetch_ics_url(self, url: str, timeout: int = 12) -> str:
        if not url.strip().startswith(("https://", "http://")):
            raise ValueError("Please enter the whole address of the calendar. It starts with https://.")
        req = urllib.request.Request(url.strip(), headers={"User-Agent": "OmniSpace-Calendar-Sync/1.0"})
        try:
            with outbound.urlopen(req, timeout=timeout) as resp:
                return resp.read(10 * 1024 * 1024).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raise ValueError("The calendar could not be read. Please check that its address can be opened without signing in.") from exc
        except OSError as exc:  # no such name, no answer, broken off
            raise ValueError("There is no calendar at this address, or it does not answer. Please check the address.") from exc

    @staticmethod
    def _find_room(names: RoomNames, location: str) -> Tuple[Optional[Dict[str, Any]], str]:
        """The one room a location names, or why there is none. It must be the code or the name of the room, alone or as
        a part ('East Block - LH-204')."""
        if not location:
            return None, "it does not say which room."
        parts = list(dict.fromkeys(p.strip().upper() for p in (location, *re.split(r"\s-\s|[,;/|()]", location)) if p.strip()))
        building = next((p for p in parts[1:] if building_called(p, names.buildings, loosely=True)), "")
        found = names.find(location) if len(parts) == 1 else []
        if not found:
            found = list({r["space_id"]: r for p in parts if p != building for r in names.find(p, building)}.values())
        found = found or [r for r in names.rooms if r["name"].upper() in parts]
        if not found:
            return None, f"no room here has the code or name '{location}'."
        return (None, f"'{location}' names more than one room.") if len(found) > 1 else (found[0], "")

    def import_ics(
        self,
        tenant_id: str,
        role: str,
        ics_text: str,
        source_label: str = "google_calendar_ics",
        default_priority: int = 50,
        created_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        may_change_all = bool(ROLE_PERMISSIONS.get(role, {}).get("manage_hierarchy"))
        if not may_change_all:
            self.rbac.check(role, "schedule_events")
        if not 0 <= default_priority <= 100:
            raise ValueError("The priority must be between 0 and 100.")
        org = self.store._assert_tenant(tenant_id)
        now = utc_now()
        calendar = read_calendar(ics_text, campus_timezone(org), now)

        rows: Dict[Tuple[str, str], Dict[str, Any]] = {}  # classes that came from a calendar before
        for ev in self.store.schedules.values():
            if ev["tenant_id"] == tenant_id:
                rows[(f"{ev['event_id']}{self.OWN_UID}", "")] = ev
                if ev.get("ics_uid"):
                    rows[(ev["ics_uid"], ev.get("ics_occurrence", ""))] = ev
        busy = self.store.classes_by_room(tenant_id, now, datetime.max.replace(tzinfo=timezone.utc))
        left_out = {(p["uid"], p["reason"]): {**p, "times": 1} for p in calendar.problems}
        counts = {"imported": 0, "updated": 0, "cancelled": 0}
        changed: Dict[str, Dict[str, Any]] = {}
        redactions = 0
        names = RoomNames(self.store, tenant_id)
        rooms: Dict[str, Tuple[Optional[Dict[str, Any]], str]] = {}  # each location is looked up once

        def is_theirs(ev: Dict[str, Any]) -> bool:
            return may_change_all or bool(created_by and ev.get("created_by") == created_by)

        def leave_out(uid: str, name: str, location: str, reason: str) -> None:
            entry = left_out.setdefault((uid, reason), {
                "uid": uid, "summary": name, "location": location, "reason": f"Left out: {reason}", "times": 0})
            entry["times"] += 1

        def cancel(ev: Dict[str, Any]) -> None:
            if not (ev["status"] == "ACTIVE" or ev.get("day_off")) or parse_iso(ev["end_time"]) <= now:
                return
            if is_theirs(ev):
                ev.pop("day_off", None)
                ev["status"] = "CANCELLED"
                counts["cancelled"] += 1
            else:
                leave_out(ev.get("ics_uid", ""), class_title(ev), "", "it belongs to somebody else, so it was not cancelled.")

        for key, ev in rows.items():
            if key in calendar.cancelled or (key[0], None) in calendar.cancelled:
                cancel(ev)

        too_old = now - timedelta(days=KINDS["schedules"].leaves_after_days)  # those are in the archive already
        for item in calendar.classes:
            if item.end < too_old:
                continue
            name, hidden = self._scrub_pii_text(item.name)
            location, hidden_too = self._scrub_pii_text(item.location)
            redactions += hidden + hidden_too
            name = name or "Untitled class"
            if location not in rooms:
                rooms[location] = self._find_room(names, location)
            room, why_not = rooms[location]
            if room is None:
                leave_out(item.uid, name, location, why_not)
                continue

            key = (item.uid, item.occurrence)
            # Older versions kept only the first date of a series, without saying which date it was.
            row = rows.get(key) or (rows.pop((item.uid, ""), None) if item.occurrence else None)
            # A class known by our own export keeps the ID of the calendar it first came from.
            origin = {} if row and item.uid == f"{row['event_id']}{self.OWN_UID}" else {"ics_uid": item.uid, "ics_occurrence": item.occurrence}
            same_slot = bool(row) and room["space_id"] in (row["space_id"], self.store.planned_room(row)) and [  # calendar files hold whole seconds
                parse_iso(row[k]).replace(microsecond=0) for k in ("start_time", "end_time")
            ] == [item.start, item.end]
            if same_slot and name in (class_title(row), row["course_or_dept_code"]) and (
                row["status"] in ("ACTIVE", "RELEASED_EARLY", "RELEASED_GHOST") or row.get("cancelled_in_app") or row.get("day_off")
            ):
                row.update(origin)
                if origin and row.get("dated") != (not item.occurrence) and not row.get("groups_by"):
                    row["dated"] = not item.occurrence  # settle() below makes a pause on a holiday, or lets it take place
                if origin and row["space_id"] == room["space_id"]:  # our own export also names the room a class was moved to
                    stays_where_it_is(row)
                rows[key] = row
                counts["updated"] += 1
                continue
            if row and not is_theirs(row):
                leave_out(item.uid, name, location, "it belongs to somebody else, so it was not changed.")
                continue
            in_the_way = None if may_change_all else next((
                ev for ev in busy.get(room["space_id"], [])
                if ev is not row and ev["status"] == "ACTIVE" and ev["space_id"] == room["space_id"]
                and parse_iso(ev["start_time"]) < item.end and parse_iso(ev["end_time"]) > item.start
            ), None)
            if in_the_way:
                when = campus_when(in_the_way["start_time"], in_the_way["end_time"], org)
                leave_out(item.uid, name, location, f"{room['code']} is taken by {class_title(in_the_way)}, {when}.")
                continue

            if row:
                counts["updated"] += 1
            else:
                event_id = f"ev-ics-{uuid.uuid4().hex[:10]}"
                row = self.store.schedules[event_id] = {
                    "event_id": event_id, "tenant_id": tenant_id, "cohort_id": "ICS-SYNC", "buffer_mins": 10,
                    "attendee_count": None, "created_by": created_by,
                }
                counts["imported"] += 1
            stays_where_it_is(row)
            for mark in ("groups_by", "day_off"):  # from now on this calendar says what it is
                row.pop(mark, None)
            if row.get("start_time") and parse_iso(row["start_time"]) != item.start:
                row.pop("checked_in_at", None)  # that was at the old time
            row.update({
                "space_id": room["space_id"],
                "title": name,
                "course_or_dept_code": name,
                "start_time": item.start.isoformat(),
                "end_time": item.end.isoformat(),
                "priority_weight": priority_from_name(name, default_priority),
                "status": "ACTIVE",
                "dated": not item.occurrence,  # one event, not a series: it also takes place on a holiday
                "sync_source": source_label,
                **origin,
            })
            rows[key] = row
            changed[row["event_id"]] = row
            busy.setdefault(room["space_id"], []).append(row)

        # Dates that are no longer in a series this file holds in full.
        listed = {(c.uid, c.occurrence) for c in calendar.classes}
        for key, ev in rows.items():
            if key[0] in calendar.complete and key not in listed:
                cancel(ev)

        settle(self.store, tenant_id)
        self.store.emit_event(tenant_id, "CALENDAR_ICS_SYNC", {
            "source": source_label,
            "imported": counts["imported"],
            "updated": counts["updated"],
            "unmapped": len(left_out),
            "pii_lines_dropped": calendar.private_lines,
        })
        return {
            "status": "synced",
            "source": source_label,
            "events_parsed": calendar.events,
            **counts,
            "unmapped_events": list(left_out.values()),
            "overlaps": self.store.overlapping_classes(tenant_id, changed),
            "repeats_added_until": calendar.until.astimezone(campus_timezone(org)).date().isoformat(),
            "zero_pii_verified": True,
            "pii_properties_dropped": calendar.private_lines,
            "inline_pii_redactions": redactions,
        }

    def export_tenant_ics(self, tenant_id: str) -> str:
        org = self.store._assert_tenant(tenant_id)

        def escaped(text: str) -> str:
            return re.sub(r"([\\,;])", r"\\\1", text).replace("\n", "\\n")

        def utc(value: Any) -> str:
            return parse_iso(value).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//OmniSpace OS//Campus Timetable Sync//EN",
            "CALSCALE:GREGORIAN",
            f"X-WR-CALNAME:{escaped('OmniSpace - ' + org['name'])}",
        ]
        for ev in self.store.list_by_tenant(self.store.schedules, tenant_id):
            if ev.get("status") != "ACTIVE":
                continue
            room = self.store.spaces.get(ev["space_id"], {})
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{ev['event_id']}{self.OWN_UID}",
                f"DTSTAMP:{utc(iso_now())}",
                f"DTSTART:{utc(ev['start_time'])}",
                f"DTEND:{utc(ev['end_time'])}",
                f"SUMMARY:{escaped(class_title(ev))}",
                f"LOCATION:{escaped(' - '.join((room.get('code', ''), room.get('name', ''))))}",
                f"DESCRIPTION:Priority {ev.get('priority_weight', 50)} | Zero-PII OmniSpace Sync",
                "STATUS:CONFIRMED",
                "END:VEVENT",
            ])
        lines.append("END:VCALENDAR")
        return "\r\n".join(lines) + "\r\n"


# ==============================================================================
# 3. SNMP / Wi-Fi AP Occupancy Collector & 2-Week Shadow Pilot Spot-Checks
# ==============================================================================
class WiFiSNMPCollector:
    """
    Zero-PII Wi-Fi AP & SNMP integer client-count collector.
    Maps AP identifiers -> space_id, rejects any MAC/IP/PII fields,
    and updates live occupancy + TimescaleDB-mirror occupancy_logs.
    """

    EXTRA_FORBIDDEN_NET_KEYS = {
        "client_mac", "sta_mac", "bssid", "mac_list", "devices",
        "username", "hostname", "client_ip", "ip", "ipv4", "ipv6",
    }

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    @property
    def ap_mappings(self) -> Dict[str, Dict[str, str]]:
        """Access point -> room, per organisation. Lives in the store so it survives a restart."""
        return self.store.ap_mappings

    def verify_connector_key(self, provided_key: Optional[str]) -> None:
        expected = os.getenv("CONNECTOR_API_KEY", "").strip()
        if not expected:
            if os.getenv("REQUIRE_AUTH", "").strip().lower() == "true":
                raise PermissionDeniedError("CONNECTOR_API_KEY is required when REQUIRE_AUTH=true.")
            return
        if not provided_key or not hmac.compare_digest(provided_key.strip(), expected):
            raise PermissionDeniedError("Invalid or missing X-Connector-Key header.")

    def _assert_zero_pii_network(self, payload: Any) -> None:
        if isinstance(payload, dict):
            validate_zero_pii(payload)
            for k, v in payload.items():
                if str(k).lower() in self.EXTRA_FORBIDDEN_NET_KEYS:
                    raise ZeroPIIViolationError(
                        f"Zero-PII policy violation: forbidden network identifier '{k}' in Wi-Fi/SNMP payload."
                    )
                self._assert_zero_pii_network(v)
        elif isinstance(payload, list):
            for item in payload:
                self._assert_zero_pii_network(item)

    def list_ap_mappings(self, tenant_id: str) -> List[Dict[str, Any]]:
        self.store._assert_tenant(tenant_id)
        mapping = self.ap_mappings.get(tenant_id, {})
        result = []
        for ap_id, sp_id in sorted(mapping.items()):
            sp = self.store.spaces.get(sp_id)
            if sp and sp["tenant_id"] == tenant_id:
                result.append({
                    "ap_id": ap_id,
                    "space_id": sp_id,
                    "room_code": sp["code"],
                    "room_name": sp["name"],
                })
        return result

    def upsert_ap_mapping(self, tenant_id: str, role: str, ap_id: str, space_id: str) -> Dict[str, Any]:
        self.rbac.check(role, "write_spaces")
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        clean_ap = ap_id.strip()
        if not clean_ap:
            raise ValueError("ap_id cannot be empty.")
        self.ap_mappings.setdefault(tenant_id, {})[clean_ap] = space_id
        self.store.emit_event(tenant_id, "WIFI_AP_MAPPED", {"ap_id": clean_ap, "room": sp["code"]})
        return {"ap_id": clean_ap, "space_id": space_id, "room_code": sp["code"]}

    def ingest_ap_readings(
        self,
        tenant_id: str,
        payload: Dict[str, Any],
        connector_key: Optional[str] = None,
        pre_authorized: bool = False,
    ) -> Dict[str, Any]:
        """`pre_authorized` is set by the HTTP route, which has already checked the caller."""
        if not pre_authorized:
            self.verify_connector_key(connector_key)
        org = self.store._assert_tenant(tenant_id)
        if not org.get("wifi_polling_enabled", False):
            raise PermissionDeniedError(
                "Wi-Fi/SNMP polling is disabled for this organization (organizations.wifi_polling_enabled=false)."
            )
        self._assert_zero_pii_network(payload)

        readings = payload.get("readings")
        if not isinstance(readings, list) or not readings:
            raise ValueError("Payload must include a non-empty 'readings' list.")

        tenant_map = self.ap_mappings.get(tenant_id, {})
        names: Optional[RoomNames] = None

        updated_rooms = []
        unmapped_aps = []
        room_counts: Dict[str, Dict[str, Any]] = {}
        now = utc_now()
        booked_now = self.store.classes_by_room(tenant_id, now, now)
        measured_at = self._measured_at(org, payload.get("timestamp"), now)
        no_count: List[str] = []
        points_of: Dict[str, set[str]] = {}
        for ap, room_id in tenant_map.items():
            points_of.setdefault(room_id, set()).add(ap)

        for item in readings:
            if not isinstance(item, dict):
                continue
            ap_id = str(item.get("ap_id") or item.get("ap_name") or "").strip()
            space_id = item.get("space_id") or tenant_map.get(ap_id)
            if not space_id and item.get("room_code"):
                names = names or RoomNames(self.store, tenant_id)
                found = names.find(str(item["room_code"]), str(item.get("building") or ""))
                space_id = found[0]["space_id"] if len(found) == 1 else None

            if not space_id or space_id not in self.store.spaces or self.store.spaces[space_id]["tenant_id"] != tenant_id:
                unmapped_aps.append(ap_id or "(unknown)")
                continue

            # Support OmniSpace, Cisco SNMP (bsnAPIfLoadNumOfClients), UniFi (num_sta), Aruba/Meraki (client_count)
            raw_count = (
                item.get("anon_device_count")
                if item.get("anon_device_count") is not None
                else item.get("client_count")
                if item.get("client_count") is not None
                else item.get("bsnAPIfLoadNumOfClients")
                if item.get("bsnAPIfLoadNumOfClients") is not None
                else item.get("num_sta")
            )
            if raw_count is None:  # it does not know, which is not the same as nobody
                no_count.append(ap_id or self.store.spaces[space_id]["code"])
                continue
            count = max(0, int(raw_count))

            entry = room_counts.setdefault(space_id, {"count": 0, "ap_ids": []})
            entry["count"] += count
            if ap_id:
                entry["ap_ids"].append(ap_id)

        # A large hall can have several access points, so add them up before updating the room.
        too_late: List[str] = []
        for space_id, entry in room_counts.items():
            count = entry["count"]
            sp = self.store.spaces[space_id]
            if not count and points_of.get(space_id, set()) - set(entry["ap_ids"]):
                no_count.append(sp["code"])  # another access point in this room has not said anything
                continue
            if not self.store.record_reading(space_id, "WIFI_SNMP", count, measured_at + timedelta(minutes=30), booked_now.get(space_id, []), measured_at):
                too_late.append(sp["code"])
                continue
            self.store.log_occupancy(tenant_id, space_id, count, space_id in booked_now, "WIFI_SNMP_COLLECTOR")
            updated_rooms.append({
                "ap_id": ", ".join(entry["ap_ids"]) or sp["code"],
                "space_id": space_id,
                "room_code": sp["code"],
                "anon_device_count": count,
                "is_occupied": count > 0,
            })

        self.store.emit_event(tenant_id, "WIFI_SNMP_BATCH_INGESTED", {
            "rooms_updated": len(updated_rooms),
            "unmapped_aps": len(unmapped_aps),
        })
        return {
            "status": "ingested",
            "zero_pii_verified": True,
            "rooms_updated": len(updated_rooms),
            "updated": updated_rooms,
            "unmapped_aps": unmapped_aps,
            "without_count": sorted(set(no_count)),
            "older_than_known": sorted(too_late),
        }

    @staticmethod
    def _measured_at(org: Dict[str, Any], text: Any, now: datetime) -> datetime:
        """When the collector counted. A clock without a time zone is the one of the campus."""
        if not text:
            return now
        try:
            at = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"'{str(text)[:40]}' is not a time. Write it like 2027-01-05T09:03:00+05:30.") from None
        at = at.replace(tzinfo=campus_timezone(org)) if at.tzinfo is None else at
        if at > now + timedelta(minutes=5):
            raise ValueError("The time of these counts is in the future. Check the clock of the collector.")
        return min(at.astimezone(timezone.utc), now)

    def record_pilot_spot_check(
        self,
        tenant_id: str,
        role: str,
        space_id: str,
        manual_spot_check_empty: bool,
        wasted_hours_recovered: float = 1.5,
    ) -> Dict[str, Any]:
        self.rbac.check(role, "manage_hierarchy")
        sp = self.store.get_by_tenant(self.store.spaces, tenant_id, space_id)
        shadow_rec = self.store.room_states(tenant_id)[space_id]["unused"]
        entry = {
            "audit_id": f"aud-{uuid.uuid4().hex[:6]}",
            "tenant_id": tenant_id,
            "building_id": sp["building_id"],
            "space_id": space_id,
            "checked_at": iso_now(),
            "shadow_recommended_release": shadow_rec,
            "manual_spot_check_empty": bool(manual_spot_check_empty),
            "wasted_hours_recovered": round(float(wasted_hours_recovered), 2) if (shadow_rec and manual_spot_check_empty) else 0.0,
        }
        self.store.audit_verifications.append(entry)
        self.store.emit_event(tenant_id, "PILOT_SPOT_CHECK_LOGGED", {
            "room": sp["code"],
            "shadow_rec": shadow_rec,
            "manual_empty": manual_spot_check_empty,
        })
        return entry

    def generate_collector_script(self, tenant_id: str, base_url: str) -> str:
        org = self.store._assert_tenant(tenant_id)
        mappings = self.ap_mappings.get(tenant_id, {})
        endpoint = f"{base_url.rstrip('/')}/api/v1/connectors/wifi-snmp/ingest?tenant_id={tenant_id}"
        lines = [
            "#!/usr/bin/env python3",
            f'"""OmniSpace Zero-PII SNMP/Wi-Fi Occupancy Collector for {org["name"]}."""',
            "# Polls ONLY integer associated-client counts (zero MACs, zero IPs, zero PII).",
            "# Usage: CONNECTOR_API_KEY=... python3 omnispace_snmp_collector.py [--dry-run]",
            "",
            "import json, os, subprocess, sys, urllib.request",
            "from datetime import datetime, timezone",
            "",
            f'OMNISPACE_ENDPOINT = "{endpoint}"',
            'SNMP_COMMUNITY = os.getenv("SNMP_COMMUNITY", "public")',
            'CONNECTOR_KEY = os.getenv("CONNECTOR_API_KEY", "")',
            '# Cisco WLC/AP associated-client count OID (integer only, zero MACs):',
            'CLIENT_COUNT_OID = os.getenv("SNMP_CLIENT_OID", "1.3.6.1.4.1.9.9.513.1.1.1.1.54")',
            "",
            "# Map each AP ID -> (AP_IP_on_LAN, OmniSpace_space_id)",
            "AP_TARGETS = {",
        ]
        for idx, (ap_id, sp_id) in enumerate(sorted(mappings.items()), start=11):
            lines.append(f'    "{ap_id}": ("10.20.1.{idx}", "{sp_id}"),')
        lines.extend([
            "}",
            "",
            "def poll_ap_count(ap_ip: str, dry_run: bool) -> int:",
            "    if dry_run:",
            "        return 0",
            "    out = subprocess.check_output(",
            '        ["snmpget", "-v2c", "-c", SNMP_COMMUNITY, "-Oqv", ap_ip, CLIENT_COUNT_OID],',
            "        text=True, timeout=5,",
            "    ).strip()",
            "    return max(0, int(out))",
            "",
            "def main() -> None:",
            '    dry_run = "--dry-run" in sys.argv',
            "    readings = []",
            "    for ap_id, (ap_ip, _sp_id) in AP_TARGETS.items():",
            "        try:",
            "            readings.append({\"ap_id\": ap_id, \"client_count\": poll_ap_count(ap_ip, dry_run)})",
            "        except Exception as exc:",
            '            print(f"[WARN] {ap_id} ({ap_ip}): {exc}", file=sys.stderr)',
            "    body = json.dumps({\"readings\": readings, \"timestamp\": datetime.now(timezone.utc).isoformat()}).encode()",
            '    headers = {"Content-Type": "application/json"}',
            "    if CONNECTOR_KEY:",
            '        headers["X-Connector-Key"] = CONNECTOR_KEY',
            '    req = urllib.request.Request(OMNISPACE_ENDPOINT, data=body, headers=headers, method="POST")',
            "    with urllib.request.urlopen(req, timeout=15) as resp:",
            "        print(resp.read().decode())",
            "",
            'if __name__ == "__main__":',
            "    main()",
            "",
        ])
        return "\n".join(lines)
