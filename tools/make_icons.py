#!/usr/bin/env python3
"""Builds the app icons in immich_quick_rate/static/ from one motif: a rating star whose five arms use the
colours of the Immich palette (the shape is our own, not a copy of any logo).

Usage:  py -3.12 tools/make_icons.py
Needs:  pip install playwright && playwright install chromium   (development only; the PNG/ICO files are committed)
Writes: favicon.svg, favicon-32.png, apple-touch-icon.png, icon-192.png, icon-512.png (installed app), favicon.ico
"""
import base64
import math
import os
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "immich_quick_rate", "static")

RED, PINK, YELLOW, BLUE, GREEN = "#FA2921", "#ED79B5", "#FFB400", "#1E83F7", "#18C249"
ORDER = [RED, YELLOW, GREEN, BLUE, PINK]       # clockwise from the top tip, same order as in the Immich logo
TILE = "#0A0A0A"


def _pt(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def _fmt(p):
    return "%.2f,%.2f" % p


def star_arms(cx=16.0, cy=16.8, outer=15.2, inner=7.6, shrink=0.91, stroke=1.3):
    """Five polygons (centre, valley, tip, valley), each shrunk a little towards its centre so that hairline gaps remain."""
    tips = [_pt(cx, cy, outer, -90 + 72 * k) for k in range(5)]
    valleys = [_pt(cx, cy, inner, -90 + 36 + 72 * k) for k in range(5)]
    out = []
    for k in range(5):
        pts = [(cx, cy), valleys[k - 1], tips[k], valleys[k]]
        gx, gy = sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4
        pts = [(gx + (p[0] - gx) * shrink, gy + (p[1] - gy) * shrink) for p in pts]
        out.append('<polygon points="%s" fill="%s" stroke="%s" stroke-width="%s" stroke-linejoin="round"/>'
                   % (" ".join(_fmt(p) for p in pts), ORDER[k], ORDER[k], stroke))
    return "".join(out)


def favicon_svg():
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">' + star_arms() + "</svg>\n"


def touch_svg():
    """Full-bleed dark square (iOS rounds the corners itself) with the star at about 70 %."""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="%s"/>'
            '<g transform="translate(16 16.6) scale(0.72) translate(-16 -16.6)">%s</g></svg>\n' % (TILE, star_arms()))


def ico(frames):
    """ICO file with embedded PNG frames: [(size, png bytes)]."""
    head = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries, blobs = b"", b""
    for size, png in frames:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    return head + entries + blobs


def main():
    from playwright.sync_api import sync_playwright

    def write(name, data, mode="w"):
        with open(os.path.join(STATIC, name), mode + ("b" if isinstance(data, bytes) else ""),
                  **({} if isinstance(data, bytes) else {"encoding": "utf-8", "newline": "\n"})) as f:
            f.write(data)

    svg, touch = favicon_svg(), touch_svg()
    write("favicon.svg", svg)
    with sync_playwright() as p:
        b = p.chromium.launch()

        def raster(markup, size, transparent):
            pg = b.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
            uri = "data:image/svg+xml;base64," + base64.b64encode(markup.encode()).decode()
            pg.set_content('<html><body style="margin:0;background:transparent"><img src="%s" width="%d" height="%d" '
                           'style="display:block"></body></html>' % (uri, size, size))
            png = pg.screenshot(omit_background=transparent)
            pg.close()
            return png

        write("favicon-32.png", raster(svg, 32, True))
        write("apple-touch-icon.png", raster(touch, 180, False))
        for size in (192, 512):          # installed app (manifest); the star stays inside the safe zone of a maskable icon
            write("icon-%d.png" % size, raster(touch, size, False))
        write("favicon.ico", ico([(s, raster(svg, s, True)) for s in (16, 32, 48)]))
        b.close()
    print("icons written to", STATIC)


if __name__ == "__main__":
    main()
