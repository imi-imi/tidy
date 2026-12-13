"""Runs tidy with a heartbeat log and writes button positions, so a script can click through it."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.environ.get("NO_DND"):
    sys.modules["tkinterdnd2"] = None
import tidy

out = sys.argv[1]
app = tidy.App()
log = open(os.path.join(out, "beat.log"), "w")


def beat():
    try:
        g = app.grab_current()
    except Exception as e:
        g = f"err {e}"
    tops = [str(w) for w in app.winfo_children() if isinstance(w, __import__("tkinter").Toplevel)]
    log.write(f"{time.time():.2f} tab={app.current} home={app.home_showing} grab={g} tops={tops} focus={app.focus_get()}\n")
    log.flush()
    app.after(250, beat)


def centre(w):
    return [w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2]


def coords():
    d = {"home": centre(app.home_btn), "theme": centre(app.theme_btn), "text": centre(app.text_btn),
         "workflow": centre(app.workflow_btn), "preset": centre(app.files_tab.rules.preset_btn) if hasattr(app.files_tab.rules, "preset_btn") else None,
         "status": centre(app.status), "win": [app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()]}
    for i, b in enumerate(app.tab_btns):
        d[f"tab{i}"] = centre(b)
    for k, b in app.layout_btns.items():
        d[k] = centre(b)
    with open(os.path.join(out, "coords.json"), "w") as f:
        json.dump(d, f)
    print("coords", d, flush=True)


app.after(250, beat)
app.after(3000, coords)
if os.environ.get("FAKE_UPDATE"):
    app.after(4000, lambda: app.show_update("9.9.9", "https://github.com/imi-imi/tidy/releases", {}))
app.mainloop()
