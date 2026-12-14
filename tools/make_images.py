"""Regenerates the images embedded in tidy.py: the rounded UI pieces and the logo, for dark and light mode.

Run from the repo folder:   python tools/make_images.py
Needs:  pip install pillow cairocffi

It reads the colors from PALETTES in tidy.py, so change colors there, then run this.
It rewrites the block between the ">>> generated" and "<<< generated" lines in tidy.py.
"""
import ast
import base64
import io
import os
import re
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
TIDY = os.path.join(HERE, "..", "tidy.py")
sys.path.insert(0, HERE)
import make_logo  # noqa: E402

S = 4  # draw 4x bigger, then shrink, for smooth edges

# The pieces are drawn much bigger than they are ever needed, on purpose.
# Tk stretches a piece by repeating its middle, one small copy at a time, and on Windows each copy
# is slow. With a big piece the middle fits in one or two copies, so pages draw in a few milliseconds
# instead of ~200 ms when you switch tabs. tidy.py still asks for the small size (BASE_SIZE there).
CARD_W, CARD_H = 1600, 1000   # panels
WIDE_W, WIDE_H = 480, 64      # buttons, text boxes, tabs, pills
POPUP_W, POPUP_H = 600, 600   # dropdown menus


def read_palettes():
    src = open(TIDY, encoding="utf-8").read()
    m = re.search(r"^PALETTES = (\{.*?^\})", src, re.S | re.M)
    return ast.literal_eval(m.group(1))


def rgba(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def rrect(w, h, r, fill, ring=None, ring_w=1.5):
    im = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if fill:
        d.rounded_rectangle([0, 0, w * S - 1, h * S - 1], r * S, fill=rgba(fill))
    if ring:
        d.rounded_rectangle([0, 0, w * S - 1, h * S - 1], r * S, outline=rgba(ring), width=int(ring_w * S))
    return im.resize((w, h), Image.LANCZOS)


def check(on, fill, ring):
    w, h, b = 24, 18, 16
    im = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y0 = (h - b) // 2 * S
    d.rounded_rectangle([0, y0, b * S - 1, y0 + b * S - 1], 4 * S, fill=rgba(fill),
                        outline=rgba(ring) if ring else None, width=S if ring else 0)
    if on:
        pts = [(4 * S, y0 + 8.5 * S), (7 * S, y0 + 11.5 * S), (12 * S, y0 + 5 * S)]
        d.line(pts, fill=(255, 255, 255, 255), width=int(2 * S), joint="curve")
    return im.resize((w, h), Image.LANCZOS)


def radio(on, fill, ring):
    w, h, b = 24, 18, 16
    im = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y0 = (h - b) // 2 * S
    d.ellipse([0, y0, b * S - 1, y0 + b * S - 1], fill=rgba(fill),
              outline=rgba(ring) if ring else None, width=S if ring else 0)
    if on:
        c, rr = b * S / 2, 3.2 * S
        d.ellipse([c - rr, y0 + c - rr, c + rr, y0 + c + rr], fill=(255, 255, 255, 255))
    return im.resize((w, h), Image.LANCZOS)


def theme_icon(kind, color, size=16):
    """System / Light / Dark icons for the theme menu. Transparent, so they sit on any background."""
    import math
    n = size * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c, col, w = n / 2, rgba(color), int(1.6 * S)
    if kind == "light":   # sun: dot + 8 rays
        r = n * 0.2
        d.ellipse([c - r, c - r, c + r, c + r], fill=col)
        for i in range(8):
            a = i * math.pi / 4
            x0, y0 = c + math.cos(a) * n * 0.33, c + math.sin(a) * n * 0.33
            x1, y1 = c + math.cos(a) * n * 0.46, c + math.sin(a) * n * 0.46
            d.line([(x0, y0), (x1, y1)], fill=col, width=w)
    elif kind == "dark":  # moon: a circle with a bite taken out
        r = n * 0.38
        d.ellipse([c - r, c - r, c + r, c + r], fill=col)
        bite = Image.new("L", (n, n), 0)
        ImageDraw.Draw(bite).ellipse([c - r + n * 0.26, c - r - n * 0.14, c + r + n * 0.26, c + r - n * 0.14], fill=255)
        im.putalpha(Image.composite(Image.new("L", (n, n), 0), im.getchannel("A"), bite))
    elif kind == "grey":  # grey: a ring around a soft dot (in between light and dark)
        r = n * 0.38
        d.ellipse([c - r, c - r, c + r, c + r], outline=col, width=w)
        r2 = n * 0.2
        d.ellipse([c - r2, c - r2, c + r2, c + r2], fill=col[:3] + (150,))
    else:                 # system: ring with the left half filled (follows the computer)
        r = n * 0.38
        d.ellipse([c - r, c - r, c + r, c + r], outline=col, width=w)
        d.pieslice([c - r, c - r, c + r, c + r], 90, 270, fill=col)
    return im.resize((size, size), Image.LANCZOS)


def tick(color, size=16):
    """A smooth check mark (drawn big, then shrunk), transparent so it sits on any row color."""
    n = size * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    pts = [(n * 0.18, n * 0.52), (n * 0.41, n * 0.74), (n * 0.82, n * 0.28)]
    ImageDraw.Draw(im).line(pts, fill=rgba(color), width=int(2.2 * S), joint="curve")
    return im.resize((size, size), Image.LANCZOS)


def menu_check(on, P, size=18):
    """A clear checkbox for menus: thick outlined box when off, blue box with a white tick when on."""
    n, b = size * S, 16 * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    o = (n - b) / 2
    if on:
        d.rounded_rectangle([o, o, o + b - 1, o + b - 1], 4 * S, fill=rgba(P["accent"]))
        pts = [(o + 3.6 * S, o + 8.4 * S), (o + 6.8 * S, o + 11.4 * S), (o + 12.4 * S, o + 4.8 * S)]
        d.line(pts, fill=(255, 255, 255, 255), width=int(2.2 * S), joint="curve")
    else:
        d.rounded_rectangle([o, o, o + b - 1, o + b - 1], 4 * S, outline=rgba(P["muted"]), width=int(2 * S))
    return im.resize((size, size), Image.LANCZOS)


def knob(P, dot, size=24):
    """The Text size slider's handle: a round button with a blue dot (bigger while hovered or dragged)."""
    n = size * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    face = "#ffffff" if P["card"] == "#ffffff" else P["hover"]
    d.ellipse([S, S, n - S - 1, n - S - 1], fill=rgba(face), outline=rgba(P["border"]), width=S)
    c, r = n / 2, dot * S
    d.ellipse([c - r, c - r, c + r, c + r], fill=rgba(P["accent"]))
    return im.resize((size, size), Image.LANCZOS)


def on(im, bg):
    """Blend onto the color behind it so the image is solid (much faster for Tk to draw)."""
    base = Image.new("RGBA", im.size, rgba(bg))
    return Image.alpha_composite(base, im).convert("RGB")


def key_color(h):
    """Almost the window color: popups make this exact color see-through on Windows, so their
    corners are round. Where that isn't supported it still looks like the window behind."""
    r, g, b = (int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % (r, g, b + 1 if b < 255 else b - 1)


def keyed(im, bg):
    """Like on(), but the fully empty corner pixels get the see-through key color."""
    solid = on(im, bg)
    key = Image.new("RGB", im.size, rgba(key_color(bg))[:3])
    mask = im.getchannel("A").point(lambda a: 255 if a == 0 else 0)
    return Image.composite(key, solid, mask)


def mix(a, b, t):
    ca, cb = rgba(a), rgba(b)
    return "#%02x%02x%02x" % tuple(round(ca[i] + (cb[i] - ca[i]) * t) for i in range(3))


def scroll_thumb(color, bg, w=12, h=400):
    """A pill-shaped scrollbar handle, a little narrower than its track."""
    im = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([3 * S, 2 * S, (w - 3) * S - 1, (h - 2) * S - 1], 3 * S, fill=rgba(color))
    return on(im.resize((w, h), Image.LANCZOS), bg)


def pieces(P):
    ring = P["entry_ring"] or None
    W, H = WIDE_W, WIDE_H
    out = {"card": on(rrect(CARD_W, CARD_H, 12, P["card"]), P["bg"])}
    shapes = {
        "btn_n": rrect(W, H, 8, P["field"], ring), "btn_h": rrect(W, H, 8, P["hover"], ring),
        "btn_p": rrect(W, H, 8, P["border"]),
        "acc_n": rrect(W, H, 8, P["accent"]), "acc_h": rrect(W, H, 8, P["accent2"]),
        "acc_p": rrect(W, H, 8, P["accent_dim"]),
    }
    for k, im in shapes.items():
        out[k + "_bg"] = on(im, P["bg"])     # button sitting on the window
        out[k + "_cd"] = on(im, P["card"])   # button sitting on a panel
    out.update({
        "ghost_n": on(rrect(W, H, 8, None), P["card"]),
        "ghost_h": on(rrect(W, H, 8, P["hover"]), P["card"]),
        "entry_n": on(rrect(W, H, 7, P["field"], ring), P["card"]),
        "entry_f": on(rrect(W, H, 7, P["field"], P["accent"]), P["card"]),
        "pill": on(rrect(W, H, 11, P["pill"], ring), P["bg"]),
        "tab_n": on(rrect(W, H, 9, None), P["bg"]),
        "tab_h": on(rrect(W, H, 9, P["tab_hover"]), P["bg"]),
        "tab_s": on(rrect(W, H, 9, P["accent"]), P["bg"]),
    })
    for where, sfx in (("card", ""), ("bg", "_bg")):
        out["chk_off" + sfx] = on(check(False, P["field"], P["border"]), P[where])
        out["chk_hov" + sfx] = on(check(False, P["hover"], P["border"]), P[where])
        out["chk_on" + sfx] = on(check(True, P["accent"], None), P[where])
        out["rad_off" + sfx] = on(radio(False, P["field"], P["border"]), P[where])
        out["rad_hov" + sfx] = on(radio(False, P["hover"], P["border"]), P[where])
        out["rad_on" + sfx] = on(radio(True, P["accent"], None), P[where])
    popup = rrect(POPUP_W, POPUP_H, 10, P["card"], P["border"], 1.0)
    out["popup"] = keyed(popup, P["bg"])
    out["popup_mac"] = popup  # a Mac shows real see-through corners, so it gets the round shape with no key color
    out["sb_thumb"] = scroll_thumb(P["border"], P["card"])
    out["sb_thumb_h"] = scroll_thumb(mix(P["border"], P["muted"], 0.45), P["card"])
    out["tick"] = tick(P["accent2"])
    out["menu_chk_on"] = menu_check(True, P)
    out["menu_chk_off"] = menu_check(False, P)
    out["knob"] = on(knob(P, 5.5), P["card"])
    out["knob_h"] = on(knob(P, 7), P["card"])
    for kind in ("system", "light", "grey", "dark"):
        out["ico_" + kind] = theme_icon(kind, P["text"])
    return out


def b64(im):
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def main():
    palettes = read_palettes()
    lines = ["# >>> generated by tools/make_images.py (rounded UI pieces and logos) - do not edit by hand", "IMG = {"]
    for mode, P in palettes.items():
        lines.append(f'    "{mode}": {{')
        for k, im in pieces(P).items():
            lines.append(f'        "{k}": "{b64(im)}",')
        lines.append("    },")
    lines.append("}")
    # logos: header (40px) and window/taskbar icons
    lines.append("LOGO = {")
    for mode in ("dark", "light"):  # other palettes (grey) reuse the dark logo
        lines.append(f'    "{mode}": {{')
        for size in (16, 32, 40, 64, 256):
            data = base64.b64encode(make_logo.png(mode, size)).decode()
            lines.append(f'        "{size}": "{data}",')
        lines.append("    },")
    lines.append("}")
    lines.append("# <<< generated")
    block = "\n".join(lines)

    src = open(TIDY, encoding="utf-8").read()
    src = re.sub(r"# >>> generated by tools/make_images\.py.*?# <<< generated", lambda _m: block, src, flags=re.S)
    open(TIDY, "w", encoding="utf-8").write(src)
    print(f"updated images in tidy.py ({len(block) // 1024} KB)")


if __name__ == "__main__":
    main()
