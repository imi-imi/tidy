"""Temporary: time tab switches on a real Windows desktop (GitHub runner)."""
import os, sys, time, statistics
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tidy
import faulthandler
faulthandler.dump_traceback_later(60, exit=True)
P = lambda *a: print(*a, flush=True)

def run(label, patch=None, composited=True):
    if not composited:
        tidy.draw_offscreen = lambda root: None
    if patch:
        patch()
    P("start", label)
    app = tidy.App()
    P("built")
    app.geometry("1000x880+0+0")
    app.update()
    P("first update done")
    times = []
    for n in range(24):
        i = (n + 1) % 3
        t = time.perf_counter()
        app.show_tab(i)
        app.update()
        times.append((time.perf_counter() - t) * 1000)
    print(f"{label:38s} median {statistics.median(times):6.1f} ms   max {max(times):6.1f} ms   all {[round(x) for x in times[:9]]}")
    app.destroy()

which = sys.argv[1]
if which == "base":
    run("current (composited)")
elif which == "nocomp":
    run("without composited", composited=False)
elif which == "noimg":
    def patch():
        # plain theme: no rounded image elements at all
        orig = tidy.setup_theme
        def st(root):
            orig(root)
            s = tidy.ttk.Style(root)
            for name in ("Card.TFrame",):
                s.layout(name, [("Frame.border", {"sticky": "nsew"})])
        tidy.setup_theme = st
    run("cards without image", patch)
elif which == "notree":
    def patch():
        tidy.style_tree = lambda tree: None
    run("trees unstyled", patch)
