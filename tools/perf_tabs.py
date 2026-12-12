"""Temporary: time tab switches on a real Windows desktop (GitHub runner)."""
import os, sys, time, statistics, faulthandler
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tidy
faulthandler.dump_traceback_later(60, exit=True)
tidy.draw_offscreen = lambda root: None  # composited hangs update() here

def run(label, patch=None, switch=None):
    if patch:
        patch()
    app = tidy.App()
    app.geometry("1000x880+0+0")
    app.update()
    if switch:
        switch(app)
    times = []
    for n in range(24):
        i = (n + 1) % 3
        t = time.perf_counter()
        app.show_tab(i)
        app.update()
        times.append((time.perf_counter() - t) * 1000)
    n_widgets = len(app.winfo_children())
    def count(w):
        return 1 + sum(count(c) for c in w.winfo_children())
    print(f"{label:34s} median {statistics.median(times):6.1f} ms  max {max(times):6.1f}  widgets/page {[count(t) for t in app.tabs]}", flush=True)
    app.destroy()

def unmap_switch(app):
    def show_tab(i):
        for j, t in enumerate(app.tabs):
            if j != i:
                t.grid_remove()
        app.tabs[i].grid()
        app.current = i
        for j, b in enumerate(app.tab_btns):
            b.state(["selected"] if j == i else ["!selected"])
    app.show_tab = show_tab

def patch_theme(fn):
    orig = tidy.setup_theme
    def st(root):
        orig(root)
        fn(tidy.ttk.Style(root))
    tidy.setup_theme = st

def plain(s):
    # throw away every rounded-image layout: back to stock clam drawing
    for name in ("TButton", "Card.TButton", "Accent.TButton", "CardAccent.TButton", "Ghost.TButton",
                 "Tab.TButton", "Seg.TButton"):
        s.layout(name, s.layout("Toolbutton"))
    s.layout("Card.TFrame", [("Frame.border", {"sticky": "nsew"})])
    s.layout("TEntry", [("Entry.field", {"sticky": "nsew", "children": [("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
    s.layout("Pill.TLabel", [("Label.border", {"sticky": "nsew", "children": [("Label.padding", {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})]})])
    for w in ("TCheckbutton", "TRadiobutton", "Bar.TCheckbutton"):
        base = "Checkbutton" if "Check" in w else "Radiobutton"
        s.layout(w, [(base + ".padding", {"sticky": "nsew", "children": [(base + ".indicator", {"side": "left", "sticky": ""}), (base + ".label", {"side": "left", "sticky": "nsew"})]})])

which = sys.argv[1]
if which == "base":
    run("base (raise)")
elif which == "unmap":
    run("hide other pages", switch=unmap_switch)
elif which == "nocard":
    run("cards without image", lambda: patch_theme(lambda s: s.layout("Card.TFrame", [("Frame.border", {"sticky": "nsew"})])))
elif which == "plain":
    run("no rounded images at all", lambda: patch_theme(plain))
elif which == "notree":
    run("trees unstyled", lambda: setattr(tidy, "style_tree", lambda tree: None))
