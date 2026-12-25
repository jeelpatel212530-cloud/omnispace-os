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
import ipaddress
import os
import re
import socket
import struct
import urllib.parse
import urllib.request
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.core import (
    OmniSpaceStore,
    PermissionDeniedError,
    ZeroPIIViolationError,
    iso_now,
    utc_now,
    validate_zero_pii,
)
from backend.engines import RBACEnforcer, SanitizedETLWorker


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

    def assert_can_scan(self, role: str) -> None:
        """Dedicated QR Scanner is restricted to Admin, Faculty (Instructor), and Facility Managers."""
        self.rbac.check(role, "early_release")

    def resolve_qr_scan_payload(self, tenant_id: str, qr_payload: str) -> Dict[str, Any]:
        """Resolve a scanned QR URL, plaque/rotating token, space_id, or room code within tenant_id."""
        self.store._assert_tenant(tenant_id)
        raw = (qr_payload or "").strip()
        if not raw:
            raise ValueError("QR payload cannot be empty.")

        if "qr_room=" in raw:
            parsed = urllib.parse.urlparse(raw)
            qs = urllib.parse.parse_qs(parsed.query)
            qr_room = (qs.get("qr_room") or [""])[0].strip()
            if qr_room:
                sp = self.store.get_by_tenant(self.store.spaces, tenant_id, qr_room)
                self._assert_plaque_token(tenant_id, sp, (qs.get("plaque") or [""])[0].strip())
                return sp

        if raw in self.store.spaces and self.store.spaces[raw]["tenant_id"] == tenant_id:
            return self.store.spaces[raw]

        upper = raw.upper()
        tenant_spaces = [s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id]
        for sp in tenant_spaces:
            code = sp["code"].upper()
            if upper == code:
                return sp
            if upper.startswith(f"PLQ-{code}-"):
                self._assert_plaque_token(tenant_id, sp, raw)
                return sp
            if upper.startswith(f"QR-{code}-"):
                self._assert_rotating_token(tenant_id, sp, raw)
                return sp
        for sp in tenant_spaces:
            code = sp["code"].upper()
            if re.search(rf"(?<![A-Z0-9]){re.escape(code)}(?![A-Z0-9])", upper):
                return sp

        raise ValueError(f"Could not match QR payload '{raw[:60]}' to any room in tenant '{tenant_id}'.")

    def _plaque_token(self, tenant_id: str, sp: Dict[str, Any]) -> str:
        sig = hmac.new(
            self.store.secret_key.encode(),
            f"{tenant_id}:{sp['space_id']}:plaque".encode(),
            hashlib.sha256,
        ).hexdigest()[:12]
        return f"PLQ-{sp['code']}-{sig}"

    def _assert_plaque_token(self, tenant_id: str, sp: Dict[str, Any], provided: str) -> None:
        if not hmac.compare_digest(self._plaque_token(tenant_id, sp).upper(), provided.upper()):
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

  <text x="210" y="476" text-anchor="middle" fill="#0f172a" font-family="system-ui,-apple-system,sans-serif" font-size="14" font-weight="700">Scan to Check In • Early Release • Report Fault</text>
  <text x="210" y="498" text-anchor="middle" fill="#475569" font-family="system-ui,-apple-system,sans-serif" font-size="11.5">Instructors: release room early if class ends ahead of schedule.</text>
  <text x="210" y="516" text-anchor="middle" fill="#475569" font-family="system-ui,-apple-system,sans-serif" font-size="11.5">Students: scan to verify live availability &amp; ad-hoc study claim.</text>

  <rect x="28" y="536" width="364" height="38" rx="8" fill="#ecfdf5" stroke="#a7f3d0"/>
  <text x="210" y="553" text-anchor="middle" fill="#065f46" font-family="system-ui,-apple-system,sans-serif" font-size="10.5" font-weight="700">ZERO-PII PRIVACY VERIFIED (GDPR &amp; INDIA DPDP ACT)</text>
  <text x="210" y="567" text-anchor="middle" fill="#047857" font-family="monospace" font-size="9.5">Anonymous occupancy telemetry only • Plaque {token_esc}</text>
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

        title = html.escape(f"OmniSpace Printable Door Plaques — {org['name']}")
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
    <div><strong>{title}</strong><br/><span style="font-size:12px;color:#475569">{len(spaces)} printable room QR plaques ready for 2-week single-block shadow pilot</span></div>
    <button class="btn" onclick="window.print()">Print / Save PDF</button>
  </div>
  <div class="grid">{"".join(cards)}</div>
</body>
</html>'''


# ==============================================================================
# 2. Google Calendar / RFC 5545 ICS Timetable Sync Connector
# ==============================================================================
class CalendarICSConnector:
    """
    Parses RFC 5545 .ics feeds (Google Calendar, Outlook, Registrar exports),
    enforces GDPR/DPDP zero-PII scrubbing, maps LOCATION -> space_id,
    and upserts schedules idempotently by UID.
    """

    PII_ICS_PROPERTIES = {"ORGANIZER", "ATTENDEE", "CONTACT", "X-MS-OLK-SENDER"}

    def __init__(self, store: OmniSpaceStore, rbac: RBACEnforcer) -> None:
        self.store = store
        self.rbac = rbac

    @staticmethod
    def _unfold_ics(ics_text: str) -> List[str]:
        raw_lines = ics_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        unfolded: List[str] = []
        for line in raw_lines:
            if line.startswith((" ", "\t")) and unfolded:
                unfolded[-1] += line[1:]
            else:
                unfolded.append(line)
        return unfolded

    @staticmethod
    def _parse_ics_dt(raw: str) -> Optional[datetime]:
        val = raw.strip()
        for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S", "%Y%m%d"):
            try:
                dt = datetime.strptime(val, fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    @staticmethod
    def _scrub_pii_text(text: str) -> Tuple[str, int]:
        cleaned = text.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
        redactions = 0
        for pattern, token in (
            (SanitizedETLWorker.EMAIL_RE, "[REDACTED_EMAIL]"),
            (SanitizedETLWorker.AADHAAR_RE, "[REDACTED_AADHAAR]"),
            (SanitizedETLWorker.PHONE_RE, "[REDACTED_PHONE]"),
            (SanitizedETLWorker.PAN_RE, "[REDACTED_PAN]"),
        ):
            cleaned, cnt = pattern.subn(token, cleaned)
            redactions += cnt
        return cleaned, redactions

    @staticmethod
    def _validate_safe_url(url: str) -> None:
        parsed = urllib.parse.urlparse(url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("ICS URL must use http:// or https:// with a valid hostname.")
        host = parsed.hostname.lower()
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "metadata.google.internal"):
            raise ValueError(f"Blocked non-public ICS host: '{host}'.")
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            for info in infos:
                ip = ipaddress.ip_address(info[4][0])
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                    raise ValueError(f"Blocked private/internal ICS destination IP: {ip}")
        except socket.gaierror as exc:
            raise ValueError(f"Could not resolve ICS host '{host}': {exc}") from exc

    def fetch_ics_url(self, url: str, timeout: int = 12) -> str:
        self._validate_safe_url(url)
        req = urllib.request.Request(
            url.strip(),
            headers={"User-Agent": "OmniSpace-Calendar-Sync/1.0"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")

    def _match_space(self, tenant_id: str, location: str) -> Optional[Dict[str, Any]]:
        if not location:
            return None
        loc_upper = location.upper()
        tenant_spaces = [s for s in self.store.spaces.values() if s["tenant_id"] == tenant_id]
        # 1. Exact code match or token inside location (e.g. "East Block - LH-204")
        for sp in tenant_spaces:
            code = sp["code"].upper()
            if loc_upper == code or re.search(rf"(?<![A-Z0-9]){re.escape(code)}(?![A-Z0-9])", loc_upper):
                return sp
        # 2. Room name match
        for sp in tenant_spaces:
            if sp["name"].upper() in loc_upper or loc_upper in sp["name"].upper():
                return sp
        return None

    def import_ics(
        self,
        tenant_id: str,
        role: str,
        ics_text: str,
        source_label: str = "google_calendar_ics",
        default_priority: int = 50,
    ) -> Dict[str, Any]:
        self.rbac.check(role, "schedule_events")
        self.store._assert_tenant(tenant_id)

        lines = self._unfold_ics(ics_text)
        events: List[Dict[str, str]] = []
        current: Optional[Dict[str, str]] = None
        stripped_pii_lines = 0

        for line in lines:
            stripped = line.strip()
            if stripped == "BEGIN:VEVENT":
                current = {}
                continue
            if stripped == "END:VEVENT":
                if current is not None:
                    events.append(current)
                current = None
                continue
            if current is None or ":" not in line:
                continue
            key_part, val = line.split(":", 1)
            prop_name = key_part.split(";", 1)[0].strip().upper()
            if prop_name in self.PII_ICS_PROPERTIES:
                stripped_pii_lines += 1
                continue
            current[prop_name] = val.strip()

        imported = 0
        updated = 0
        cancelled = 0
        unmapped: List[Dict[str, Any]] = []
        inline_redactions = 0

        existing_by_uid = {
            ev.get("ics_uid"): ev_id
            for ev_id, ev in self.store.schedules.items()
            if ev["tenant_id"] == tenant_id and ev.get("ics_uid")
        }

        for idx, raw_ev in enumerate(events, start=1):
            summary_raw = raw_ev.get("SUMMARY", f"Calendar Event {idx}")
            location_raw = raw_ev.get("LOCATION", "")
            summary, r1 = self._scrub_pii_text(summary_raw)
            location, r2 = self._scrub_pii_text(location_raw)
            inline_redactions += r1 + r2

            dt_key = raw_ev.get("DTSTART", idx)
            uid = raw_ev.get("UID") or f"ics-{hashlib.sha256(f'{summary}:{location}:{dt_key}'.encode()).hexdigest()[:12]}"
            status = raw_ev.get("STATUS", "CONFIRMED").upper()

            if status == "CANCELLED":
                if uid in existing_by_uid:
                    self.store.schedules[existing_by_uid[uid]]["status"] = "CANCELLED"
                    cancelled += 1
                continue

            sp = self._match_space(tenant_id, location) or self._match_space(tenant_id, summary)
            if not sp:
                unmapped.append({
                    "uid": uid,
                    "summary": summary,
                    "location": location or "(empty)",
                    "reason": "No matching space_id found in tenant.",
                })
                continue

            dt_start = self._parse_ics_dt(raw_ev.get("DTSTART", "")) or utc_now()
            dt_end = self._parse_ics_dt(raw_ev.get("DTEND", "")) or (dt_start + timedelta(hours=1))
            if dt_end <= dt_start:
                dt_end = dt_start + timedelta(hours=1)

            priority = 100 if re.search(r"\b(exam|final|board)\b", summary, re.I) else default_priority

            if uid in existing_by_uid:
                ev_id = existing_by_uid[uid]
                ev = self.store.schedules[ev_id]
                ev.update({
                    "space_id": sp["space_id"],
                    "course_or_dept_code": summary,
                    "start_time": dt_start.isoformat(),
                    "end_time": dt_end.isoformat(),
                    "priority_weight": priority,
                    "status": "ACTIVE",
                    "sync_source": source_label,
                })
                updated += 1
            else:
                ev_id = f"ev-ics-{uuid.uuid4().hex[:6]}"
                self.store.schedules[ev_id] = {
                    "event_id": ev_id,
                    "tenant_id": tenant_id,
                    "space_id": sp["space_id"],
                    "course_or_dept_code": summary,
                    "cohort_id": "ICS-SYNC",
                    "start_time": dt_start.isoformat(),
                    "end_time": dt_end.isoformat(),
                    "priority_weight": priority,
                    "buffer_mins": 10,
                    "status": "ACTIVE",
                    "attendee_count": max(10, int(sp["capacity"] * 0.6)),
                    "ics_uid": uid,
                    "sync_source": source_label,
                }
                existing_by_uid[uid] = ev_id
                imported += 1

        self.store.emit_event(tenant_id, "CALENDAR_ICS_SYNC", {
            "source": source_label,
            "imported": imported,
            "updated": updated,
            "unmapped": len(unmapped),
            "pii_lines_dropped": stripped_pii_lines,
        })
        return {
            "status": "synced",
            "source": source_label,
            "events_parsed": len(events),
            "imported": imported,
            "updated": updated,
            "cancelled": cancelled,
            "unmapped_events": unmapped,
            "zero_pii_verified": True,
            "pii_properties_dropped": stripped_pii_lines,
            "inline_pii_redactions": inline_redactions,
        }

    def export_tenant_ics(self, tenant_id: str) -> str:
        org = self.store._assert_tenant(tenant_id)
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//OmniSpace OS//Campus Timetable Sync//EN",
            "CALSCALE:GREGORIAN",
            f"X-WR-CALNAME:OmniSpace - {org['name']}",
        ]
        for ev in self.store.list_by_tenant(self.store.schedules, tenant_id):
            if ev.get("status") != "ACTIVE":
                continue
            sp = self.store.spaces.get(ev["space_id"], {})
            dt_s = datetime.fromisoformat(ev["start_time"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            dt_e = datetime.fromisoformat(ev["end_time"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            uid = ev.get("ics_uid") or f"{ev['event_id']}@omnispace.local"
            summary = ev["course_or_dept_code"].replace(",", "\\,").replace(";", "\\;")
            loc = f"{sp.get('code', ev['space_id'])} - {sp.get('name', '')}".strip(" -")
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTART:{dt_s}",
                f"DTEND:{dt_e}",
                f"SUMMARY:{summary}",
                f"LOCATION:{loc}",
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
        code_map = {
            s["code"].upper(): s["space_id"]
            for s in self.store.spaces.values()
            if s["tenant_id"] == tenant_id
        }

        updated_rooms = []
        unmapped_aps = []
        room_counts: Dict[str, Dict[str, Any]] = {}
        now = utc_now()
        now_iso = now.isoformat()

        for item in readings:
            if not isinstance(item, dict):
                continue
            ap_id = str(item.get("ap_id") or item.get("ap_name") or "").strip()
            space_id = item.get("space_id") or tenant_map.get(ap_id)
            if not space_id and item.get("room_code"):
                space_id = code_map.get(str(item["room_code"]).strip().upper())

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
                else item.get("num_sta", 0)
            )
            count = max(0, int(raw_count))

            entry = room_counts.setdefault(space_id, {"count": 0, "ap_ids": []})
            entry["count"] += count
            if ap_id:
                entry["ap_ids"].append(ap_id)

        # A large hall can have several access points, so add them up before updating the room.
        for space_id, entry in room_counts.items():
            count = entry["count"]
            sp = self.store.spaces[space_id]
            live = self.store.space_live_state[space_id]
            live["anon_device_count"] = count
            live["is_occupied"] = count > 0
            live["state_source"] = "WIFI_SNMP"
            live["last_telemetry_at"] = now_iso
            if count > 0:
                live["ghost_candidate"] = False
                live["occupied_until"] = (now + timedelta(minutes=30)).isoformat()

            self.store.occupancy_logs.append({
                "timestamp": now_iso,
                "tenant_id": tenant_id,
                "space_id": space_id,
                "day_of_week": now.strftime("%A"),
                "hour": now.hour,
                "anon_device_count": count,
                "booked": any(
                    ev["tenant_id"] == tenant_id and ev["space_id"] == space_id and ev["status"] == "ACTIVE"
                    for ev in self.store.schedules.values()
                ),
                "event_type": "WIFI_SNMP_COLLECTOR",
            })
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
        }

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
        live = self.store.space_live_state.get(space_id, {})
        shadow_rec = bool(live.get("ghost_candidate") or (not live.get("is_occupied") and live.get("anon_device_count", 0) == 0))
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
            "    body = json.dumps({\"readings\": readings}).encode()",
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
