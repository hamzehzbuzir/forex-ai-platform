"""Dependency-free candlestick charts (numpy + zlib PNG) for the chart-reading test.

Charts are anonymised: no dates, prices rescaled so the price at the
decision time reads 1000.0. Each decision gets three images, H4 / H1 / M15,
built from M1 bars known BEFORE the decision time. The last candle is the
forming one, built from M1 up to the decision.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

# ------------------------------------------------------------------ PNG
def png_write(path: Path, img: np.ndarray) -> None:
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    Path(path).write_bytes(png)


# ------------------------------------------------------------------ 5x7 font
G = {
    "0": [" ### ", "#   #", "#  ##", "# # #", "##  #", "#   #", " ### "],
    "1": ["  #  ", " ##  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "],
    "2": [" ### ", "#   #", "    #", "   # ", "  #  ", " #   ", "#####"],
    "3": ["#####", "   # ", "  #  ", "   # ", "    #", "#   #", " ### "],
    "4": ["   # ", "  ## ", " # # ", "#  # ", "#####", "   # ", "   # "],
    "5": ["#####", "#    ", "#### ", "    #", "    #", "#   #", " ### "],
    "6": ["  ## ", " #   ", "#    ", "#### ", "#   #", "#   #", " ### "],
    "7": ["#####", "    #", "   # ", "  #  ", " #   ", " #   ", " #   "],
    "8": [" ### ", "#   #", "#   #", " ### ", "#   #", "#   #", " ### "],
    "9": [" ### ", "#   #", "#   #", " ####", "    #", "   # ", " ##  "],
    ".": ["     ", "     ", "     ", "     ", "     ", " ##  ", " ##  "],
    "-": ["     ", "     ", "     ", "#####", "     ", "     ", "     "],
    " ": ["     "] * 7,
    "H": ["#   #", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"],
    "M": ["#   #", "## ##", "# # #", "# # #", "#   #", "#   #", "#   #"],
    "N": ["#   #", "##  #", "# # #", "#  ##", "#   #", "#   #", "#   #"],
    "O": [" ### ", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "],
    "W": ["#   #", "#   #", "#   #", "# # #", "# # #", "## ##", "#   #"],
}


def text(img, x, y, s, color, scale=2):
    for ch in s:
        g = G.get(ch, G[" "])
        for r, row in enumerate(g):
            for c, px in enumerate(row):
                if px == "#":
                    img[y + r * scale:y + (r + 1) * scale, x + c * scale:x + (c + 1) * scale] = color
        x += 6 * scale


# ------------------------------------------------------------------ chart
BG = (255, 255, 255)
GRID = (228, 228, 228)
DAYLINE = (200, 200, 215)
UP = (38, 166, 91)
DOWN = (214, 69, 65)
AXIS = (90, 90, 90)
NOW = (40, 90, 220)


def nice_step(span: float, target: int = 8) -> float:
    raw = span / target
    mag = 10 ** np.floor(np.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return float(m * mag)
    return float(10 * mag)


def draw(bars: pd.DataFrame, title: str, scale: float, day_marks: list[int], w: int = 1100, h: int = 640) -> np.ndarray:
    img = np.full((h, w, 3), BG, dtype=np.uint8)
    left, right, top, bottom = 14, 120, 40, 20
    pw, ph = w - left - right, h - top - bottom
    o, hi, lo, c = (bars[k].to_numpy() * scale for k in ("open", "high", "low", "close"))
    pmin, pmax = float(lo.min()), float(hi.max())
    pad = (pmax - pmin) * 0.06 or 1.0
    pmin, pmax = pmin - pad, pmax + pad
    def y_of(p):
        return int(round(top + (pmax - p) / (pmax - pmin) * ph))
    step = nice_step(pmax - pmin)
    p = np.ceil(pmin / step) * step
    while p <= pmax:
        y = y_of(p)
        img[y, left:left + pw] = GRID
        lab = f"{p:.1f}" if step < 10 else f"{p:.0f}"
        text(img, left + pw + 8, y - 7, lab, AXIS)
        p += step
    n = len(bars)
    slot = pw / n
    body = max(1, int(slot * 0.62))
    for k in day_marks:
        x = int(left + k * slot)
        img[top:top + ph:3, x] = DAYLINE
    for i in range(n):
        x0 = int(left + i * slot + (slot - body) / 2)
        xc = x0 + body // 2
        col = UP if c[i] >= o[i] else DOWN
        y_h, y_l = y_of(hi[i]), y_of(lo[i])
        img[min(y_h, y_l):max(y_h, y_l) + 1, xc] = col
        y_o, y_c = y_of(o[i]), y_of(c[i])
        img[min(y_o, y_c):max(y_o, y_c) + 1, x0:x0 + body] = col
    y_now = y_of(c[-1])
    img[y_now, left:left + pw:2] = NOW
    img[y_now - 9:y_now + 10, left + pw + 2:w - 2] = NOW
    text(img, left + pw + 8, y_now - 7, f"{c[-1]:.1f}", (255, 255, 255))
    text(img, left + 4, 10, title, AXIS, scale=3)
    img[top:top + ph, left + pw] = AXIS
    return img


def bars_upto(m1: pd.DataFrame, t_dec: pd.Timestamp, minutes: int, n: int) -> pd.DataFrame:
    sub = m1[(m1.index < t_dec) & (m1.index >= t_dec - pd.Timedelta(minutes=minutes * n * 3 + 4 * 1440))]
    rs = sub.resample(f"{minutes}min", origin="start_day").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return rs.iloc[-n:]


def day_marks(idx: pd.DatetimeIndex, every: str) -> list[int]:
    if every == "day":
        keys = idx.normalize()
    else:  # 4-hour blocks
        keys = idx.floor("4h")
    return [i for i in range(1, len(idx)) if keys[i] != keys[i - 1]]


def decision_charts(m1: pd.DataFrame, t_dec: pd.Timestamp, out_dir: Path) -> dict:
    """Write h4.png, h1.png, m15.png for a decision at t_dec (UTC). Returns
    the price at the decision (last M1 close before it) and the scale."""
    known = m1[m1.index < t_dec]
    p0 = float(known["close"].iloc[-1])
    scale = 1000.0 / p0
    out_dir.mkdir(parents=True, exist_ok=True)
    info = {"p0": p0, "scale": scale}
    for name, minutes, n, marks in (("h4", 240, 120, "day"), ("h1", 60, 120, "day"), ("m15", 15, 128, "4h")):
        b = bars_upto(m1, t_dec, minutes, n)
        img = draw(b, name.upper(), scale, day_marks(b.index, marks))
        png_write(out_dir / f"{name}.png", img)
        rng = (b["high"] - b["low"]).tail(50).mean() * scale
        info[f"{name}_avg_range"] = round(float(rng), 2)
    return info
