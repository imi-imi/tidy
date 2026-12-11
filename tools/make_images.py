# Builds the rounded UI pieces as small PNGs and prints them as a Python dict.
import base64, io
from PIL import Image, ImageDraw

S = 4  # supersample
C = {"bg": "#17181c", "card": "#212329", "field": "#2b2e36", "hover": "#353945", "border": "#3a3e4a",
     "accent": "#8b7cf6", "accent2": "#a294ff", "accent_dim": "#5b4fc4"}

def rgba(h, a=255):
    h = h.lstrip("#"); return tuple(int(h[i:i+2], 16) for i in (0, 2, 4)) + (a,)

def finish(im, w, h):
    return im.resize((w, h), Image.LANCZOS)

def rrect(w, h, r, fill, ring=None, ring_w=1.5):
    im = Image.new("RGBA", (w*S, h*S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if fill:
        d.rounded_rectangle([0, 0, w*S-1, h*S-1], r*S, fill=rgba(fill))
    if ring:
        d.rounded_rectangle([0, 0, w*S-1, h*S-1], r*S, outline=rgba(ring), width=int(ring_w*S))
    return finish(im, w, h)

def check(on, fill, ring):
    w, h, b = 24, 18, 16
    im = Image.new("RGBA", (w*S, h*S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y0 = (h - b) // 2 * S
    box = [0, y0, b*S-1, y0 + b*S-1]
    d.rounded_rectangle(box, 4*S, fill=rgba(fill), outline=rgba(ring) if ring else None, width=S if ring else 0)
    if on:
        pts = [(4*S, y0+8.5*S), (7*S, y0+11.5*S), (12*S, y0+5*S)]
        d.line(pts, fill=(255, 255, 255, 255), width=int(2*S), joint="curve")
    return finish(im, w, h)

def radio(on, fill, ring):
    w, h, b = 24, 18, 16
    im = Image.new("RGBA", (w*S, h*S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y0 = (h - b) // 2 * S
    d.ellipse([0, y0, b*S-1, y0+b*S-1], fill=rgba(fill), outline=rgba(ring) if ring else None, width=S if ring else 0)
    if on:
        c, rr = b*S/2, 3.2*S
        d.ellipse([c-rr, y0+c-rr, c+rr, y0+c+rr], fill=(255, 255, 255, 255))
    return finish(im, w, h)

def on(im, bg):
    """Blend onto a known background so the image is solid (much faster for Tk to draw)."""
    base = Image.new("RGBA", im.size, rgba(bg))
    return Image.alpha_composite(base, im).convert("RGB")

shapes = {
    "btn_n": rrect(24, 24, 8, C["field"]), "btn_h": rrect(24, 24, 8, C["hover"]), "btn_p": rrect(24, 24, 8, C["border"]),
    "acc_n": rrect(24, 24, 8, C["accent"]), "acc_h": rrect(24, 24, 8, C["accent2"]), "acc_p": rrect(24, 24, 8, C["accent_dim"]),
}
imgs = {"card": on(rrect(40, 40, 12, C["card"]), C["bg"])}
for k, im in shapes.items():
    imgs[k + "_bg"] = on(im, C["bg"])      # sitting on the window
    imgs[k + "_cd"] = on(im, C["card"])    # sitting on a panel
imgs.update({
    "ghost_n": on(rrect(24, 24, 8, None), C["card"]), "ghost_h": on(rrect(24, 24, 8, C["hover"]), C["card"]),
    "entry_n": on(rrect(24, 24, 7, C["field"]), C["card"]),
    "entry_f": on(rrect(24, 24, 7, C["field"], ring=C["accent"]), C["card"]),
    "pill": on(rrect(24, 24, 11, C["field"]), C["bg"]),
    "tab_n": on(rrect(24, 24, 9, None), C["bg"]), "tab_h": on(rrect(24, 24, 9, C["field"]), C["bg"]),
    "tab_s": on(rrect(24, 24, 9, C["accent"]), C["bg"]),
})
for bgname in ("card", "bg"):
    sfx = "" if bgname == "card" else "_bg"
    imgs["chk_off" + sfx] = on(check(False, C["field"], C["border"]), C[bgname])
    imgs["chk_hov" + sfx] = on(check(False, C["hover"], C["border"]), C[bgname])
    imgs["chk_on" + sfx] = on(check(True, C["accent"], None), C[bgname])
    imgs["rad_off" + sfx] = on(radio(False, C["field"], C["border"]), C[bgname])
    imgs["rad_hov" + sfx] = on(radio(False, C["hover"], C["border"]), C[bgname])
    imgs["rad_on" + sfx] = on(radio(True, C["accent"], None), C[bgname])

print("IMG = {")
for k, im in imgs.items():
    buf = io.BytesIO(); im.save(buf, "PNG", optimize=True)
    print(f'    "{k}": "{base64.b64encode(buf.getvalue()).decode()}",')
print("}")
