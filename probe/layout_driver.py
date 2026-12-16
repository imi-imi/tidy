"""Runs tidy with 3000 files loaded, logs how long each Stacked/Columns switch keeps tidy busy,
and writes the switch buttons' screen positions."""
import json, os, sys, time
sys.path.insert(0, os.getcwd())
import tidy
if os.environ.get("HOLD") == "lock":
    import ctypes
    def _send(self, on):
        ctypes.windll.user32.LockWindowUpdate(0 if on else self.hwnd)
    tidy.hold_drawing._send = _send

out = sys.argv[1]
app = tidy.App()
log = open(os.path.join(out, "layout.log"), "w")
orig = app.set_layout


def timed(layout):
    t0 = time.perf_counter()
    orig(layout)
    t1 = time.perf_counter()
    app.update_idletasks()
    t2 = time.perf_counter()
    app.after(1, lambda: print(f"SWITCH {layout}: code {1000*(t1-t0):.0f} ms, layout {1000*(t2-t1):.0f} ms, "
                               f"until idle {1000*(time.perf_counter()-t0):.0f} ms", flush=True))


app.set_layout = timed
for k, b in app.layout_btns.items():
    b.configure(command=lambda k=k: app.set_layout(k))


def setup():
    d = os.path.join(out, "big")
    os.makedirs(d, exist_ok=True)
    for i in range(3000):
        open(os.path.join(d, f"IMG_{i:04d}.jpg"), "a").close()
    app.show_tab(0)
    app.on_drop([d])
    app.files_tab.rules.vars[next(iter(app.files_tab.rules.vars))].set("T_")
    app.after(1500, coords)


def coords():
    c = lambda w: [w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2]
    d = {k: c(b) for k, b in app.layout_btns.items()}
    d["win"] = [app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()]
    json.dump(d, open(os.path.join(out, "coords.json"), "w"))


app.after(1500, setup)
app.mainloop()
