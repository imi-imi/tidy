"""Runs tidy with a heartbeat log and writes where every labelled widget is, so a script can click it."""
import json, os, sys, time
import tkinter as tk
sys.path.insert(0, os.getcwd())
import tidy

out = sys.argv[1]
app = tidy.App()
log = open(os.path.join(out, "beat.log"), "w")
last = [time.time()]
worst = [0.0]


def label(w):
    try:
        t = w.cget("text")
    except Exception:
        return None
    return str(t).strip() or None


def walk(w, top, d):
    try:
        if not w.winfo_ismapped():
            return
    except tk.TclError:
        return
    t = label(w)
    if t:
        d.setdefault(t.split("\n")[0][:30], [w.winfo_rootx() + w.winfo_width() // 2,
                                              w.winfo_rooty() + w.winfo_height() // 2, top])
    for c in w.winfo_children():
        walk(c, top, d)


def beat():
    cmd = os.path.join(out, "cmd.py")
    if os.path.exists(cmd):
        code = open(cmd).read()
        os.remove(cmd)
        t0 = time.time()
        try:
            exec(code, {"app": app, "tidy": tidy, "os": os})
        except Exception as e:
            log.write(f"CMD ERROR {e!r}\n")
        log.write(f"CMD took {time.time() - t0:.2f}s\n")
        last[0] = time.time()
    now = time.time()
    gap = now - last[0]
    worst[0] = max(worst[0], now - last[0])
    last[0] = now
    tops = [w for w in app.winfo_children() if isinstance(w, tk.Toplevel)]
    d0 = {"WIN": [app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()]}
    try:
        g = app.grab_current()
    except Exception as e:
        g = f"err {e}"
    try:
        f = app.focus_get()
    except Exception as e:
        f = "err"
    d = d0
    walk(app, ".", d)
    for t in tops:
        walk(t, str(t), d)
        d["TOP" + str(t)] = [t.winfo_rootx(), t.winfo_rooty(), t.winfo_width(), t.winfo_height(), t.winfo_viewable()]
    with open(os.path.join(out, "coords.tmp"), "w") as fh:
        json.dump(d, fh)
    os.replace(os.path.join(out, "coords.tmp"), os.path.join(out, "coords.json"))
    try:
        order = app.tk.call("wm", "stackorder", ".")
    except Exception:
        order = "?"
    log.write(f"{now:.2f} gap={gap:.2f} order={order} viewable={[t.winfo_viewable() for t in tops]} status={app.status.cget("text")[:30]!r} tab={app.current} home={app.home_showing} grab={g} tops={[str(t) for t in tops]} "
              f"focus={f} worstgap={worst[0]:.2f}\n")
    log.flush()
    app.after(200, beat)


_drop = app.on_drop
app.on_drop = lambda paths: (print("DROP", paths, flush=True), _drop(paths))
app.bind_all("<KeyPress>", lambda e: log.write(f"KEY {e.keysym} on {e.widget}\n"), add="+")
app.bind_all("<ButtonPress>", lambda e: log.write(f"CLICK on {e.widget}\n"), add="+")
app.after(200, beat)
app.mainloop()
