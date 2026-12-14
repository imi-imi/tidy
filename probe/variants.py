"""Tries ways of drawing a rounded borderless popup on a Mac, side by side."""
import base64, os, subprocess, sys, time, tkinter as tk
from tkinter import ttk
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tidy

out = sys.argv[1]
root = tk.Tk()
root.geometry("1000x600+0+40")
root.configure(bg="#c03030")
print("tk", root.tk.call("info", "patchlevel"), flush=True)
img = tk.PhotoImage(master=root, data=tidy.IMG["light"]["popup_mac"])
s = ttk.Style(root); s.theme_use("clam")
s.element_create("R.popup", "image", img, border=11, sticky="nsew", width=24, height=24)
s.layout("P.TFrame", [("R.popup", {"sticky": "nsew"})])
s.configure("P.TFrame", background="systemTransparent")
s.layout("Q.TFrame", [("R.popup", {"sticky": "nsew"})])
s.configure("Q.TFrame", background="#c03030")


def win(x, label):
    t = tk.Toplevel(root); t.overrideredirect(True); t.transient(root)
    t.wm_attributes("-transparent", True); t.configure(bg="systemTransparent")
    t.geometry(f"200x160+{x}+200")
    return t


def rr(c, w, h, r, **kw):
    pts = [r, 0, w - r, 0, w, 0, w, r, w, h - r, w, h, w - r, h, r, h, 0, h, 0, h - r, 0, r, 0, 0]
    return c.create_polygon(pts, smooth=True, **kw)


def build():
    a = win(20, "A"); f = ttk.Frame(a, style="P.TFrame", padding=7); f.pack(fill="both", expand=True)
    tk.Label(f, text="A ttk transp", bg="white").pack(fill="both", expand=True)
    b = win(240, "B"); f = ttk.Frame(b, style="Q.TFrame", padding=7); f.pack(fill="both", expand=True)
    tk.Label(f, text="B ttk red bg", bg="white").pack(fill="both", expand=True)
    c = win(460, "C"); cv = tk.Canvas(c, bg="systemTransparent", highlightthickness=0, bd=0); cv.pack(fill="both", expand=True)
    cv.create_image(0, 0, image=img, anchor="nw"); cv.create_text(100, 80, text="C canvas image")
    d = win(680, "D"); cv = tk.Canvas(d, bg="systemTransparent", highlightthickness=0, bd=0); cv.pack(fill="both", expand=True)
    rr(cv, 199, 159, 22, fill="white", outline="#d5dce8"); cv.create_text(100, 80, text="D canvas polygon")
    e = win(20, "E"); e.geometry("200x160+20+400"); l = tk.Label(e, image=img, bg="systemTransparent", bd=0); l.place(x=0, y=0)
    tk.Label(e, text="E label image", bg="white").place(x=40, y=70)
    g = win(240, "G"); g.geometry("200x160+240+400"); fr = tk.Frame(g, bg="systemTransparent"); fr.pack(fill="both", expand=True)
    ttk.Frame(fr, style="P.TFrame", padding=7).pack(fill="both", expand=True)
    root.after(2500, shot)


def shot():
    root.update(); time.sleep(0.8)
    p = os.path.join(out, "variants.png")
    subprocess.run(["screencapture", "-x", p])
    from PIL import Image
    im = Image.open(p); sc = im.width / root.winfo_screenwidth()
    im.crop((0, int(150 * sc), int(1000 * sc), int(620 * sc))).save(p)
    print(f"IMG variants {base64.b64encode(open(p, 'rb').read()).decode()}", flush=True)
    root.destroy()


root.after(1500, build)
root.mainloop()
