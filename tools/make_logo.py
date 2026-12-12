"""Draws the tidy logo (a lowercase t with a sparkle) in dark and light versions.

Run:  python tools/make_logo.py   (needs: pip install cairocffi)
Writes assets/logo_dark.png, assets/logo_light.png and assets/tidy.ico.
"""
import io, math, os
import cairocffi as cairo

MODES = {
    "dark":  {"bg": ("#1d2029", "#12141a"), "edge": None,      "t": ("#7cb4ff", "#3b7bff"), "spark": "#ffd25a"},
    "light": {"bg": ("#ffffff", "#eef2f9"), "edge": "#dde3ee", "t": ("#3b82f6", "#1d4ed8"), "spark": "#f5a524"},
}


def hexc(h, a=1.0):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (a,)


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def star(cr, cx, cy, R, pinch=0.16):
    k = R * pinch
    cr.move_to(cx, cy - R)
    cr.curve_to(cx + k, cy - k, cx + k, cy - k, cx + R, cy)
    cr.curve_to(cx + k, cy + k, cx + k, cy + k, cx, cy + R)
    cr.curve_to(cx - k, cy + k, cx - k, cy + k, cx - R, cy)
    cr.curve_to(cx - k, cy - k, cx - k, cy - k, cx, cy - R)
    cr.close_path()
    cr.fill()


def draw(cr, m, tile=True, size=512):
    if tile:
        rrect(cr, 0, 0, 512, 512, 114)
        g = cairo.LinearGradient(0, 0, 0, 512)
        g.add_color_stop_rgba(0, *hexc(m["bg"][0]))
        g.add_color_stop_rgba(1, *hexc(m["bg"][1]))
        cr.set_source(g)
        cr.fill_preserve()
        if m["edge"]:
            cr.set_source_rgba(*hexc(m["edge"]))
            cr.set_line_width(6)
            cr.stroke()
        else:
            cr.new_path()
    # lowercase t: rounded top, shorter crossbar, foot that curves right
    g = cairo.LinearGradient(0, 80, 0, 430)
    g.add_color_stop_rgba(0, *hexc(m["t"][0]))
    g.add_color_stop_rgba(1, *hexc(m["t"][1]))
    cr.set_source(g)
    cr.set_line_width(62)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.move_to(240, 112)
    cr.line_to(240, 318)
    cr.curve_to(240, 383, 267, 409, 320, 408)
    cr.line_to(332, 407)
    cr.stroke()
    rrect(cr, 150, 172, 214, 58, 29); cr.fill()     # crossbar
    cr.set_source_rgba(*hexc(m["spark"]))
    star(cr, 168, 176, 50)                          # shine on the crossbar
    # the small star: shrunk as-is it blurs into a speck, so small icons get a plumper one
    if size > 64:
        star(cr, 214, 244, 17)
    elif size > 20:
        star(cr, 214, 244, 30, pinch=0.26)
    # 20px and below: too small to read, so it's left out


def png(mode, size, tile=True):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    cr.scale(size / 512, size / 512)
    draw(cr, MODES[mode], tile, size)
    buf = io.BytesIO()
    surf.write_to_png(buf)
    return buf.getvalue()


def write_ico(path, mode, sizes=(16, 24, 32, 48, 64, 128, 256)):
    """Windows .ico holding PNG images at several sizes."""
    import struct
    imgs = [png(mode, s) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(imgs))
    offset = 6 + 16 * len(imgs)
    entries, data = b"", b""
    for s, im in zip(sizes, imgs):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(im), offset + len(data))
        data += im
    with open(path, "wb") as f:
        f.write(head + entries + data)


if __name__ == "__main__":
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
    os.makedirs(root, exist_ok=True)
    for mode in MODES:
        with open(os.path.join(root, f"logo_{mode}.png"), "wb") as f:
            f.write(png(mode, 512))
    write_ico(os.path.join(root, "tidy.ico"), "dark")
    print("wrote assets/logo_dark.png, assets/logo_light.png, assets/tidy.ico")
