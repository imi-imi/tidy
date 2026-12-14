"""TEMPORARY: times a simulated drag of the window edge. Usage: python drag_probe.py <repo>"""
import json, os, sys, tempfile, time, faulthandler
faulthandler.dump_traceback_later(600, exit=True)
repo = sys.argv[1]
tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp; os.environ["HOME"] = tmp
for d in (os.path.join(tmp, "tidy"), os.path.join(tmp, ".config", "tidy")):
    os.makedirs(d, exist_ok=True)
    json.dump({"workflow": "general", "check_updates": False, "layout": "columns"}, open(os.path.join(d, "settings.json"), "w"))
sys.path.insert(0, repo)
import tidy
files = tempfile.mkdtemp()
paths = []
for i in range(300):
    p = os.path.join(files, f"asset_{i:03d}_final.png"); open(p, "w").close(); paths.append(p)
app = tidy.App()
app.minsize(1, 1)
app.geometry("1000x700+0+0"); app.update()

def settle(w, h):
    app.geometry(f"{w}x{h}")
    end = time.perf_counter() + 2
    while app.winfo_width() != w or app.winfo_height() != h:
        if time.perf_counter() > end:
            break
        app.update()
    app.update()

def page_fits():
    body = getattr(app, "body", None)
    if body is not None and (body.winfo_width(), body.winfo_height()) != (app.winfo_width(), app.winfo_height()):
        return False
    pg = app.shown_page() if hasattr(app, "shown_page") else None
    if pg is None:
        return True
    return pg.winfo_width() == app.stack.winfo_width() and pg.winfo_height() == app.stack.winfo_height()

def drag(label, steps=40):
    times = []
    for k in range(steps):
        w = 700 + (k % 20) * 15 if (k // 20) % 2 == 0 else 1000 - (k % 20) * 15
        h = 520 + (k % 20) * 9 if (k // 20) % 2 == 0 else 700 - (k % 20) * 9
        t = time.perf_counter(); settle(w, h); busy = time.perf_counter() - t
        time.sleep(0.008)  # Windows sends a new size about every 8 ms while you drag
        t = time.perf_counter(); app.update(); busy += time.perf_counter() - t
        times.append(busy * 1000)
    settle(980 - len(label), 690)  # end each drag at a new size
    t = time.perf_counter()
    while not page_fits() and time.perf_counter() - t < 3:
        app.update(); time.sleep(0.002)
    app.update()
    catch = (time.perf_counter() - t) * 1000
    mean = sum(times) / len(times)
    times.sort()
    print(f"{label:36s} per drag step: mean {mean:6.1f}  median {times[len(times)//2]:6.1f}  p90 {times[int(len(times)*.9)]:6.1f}  max {times[-1]:6.1f} ms | page catches up {catch:5.0f} ms after you stop", flush=True)

for frame in (0, 33, 50):
    if hasattr(tidy, "RESIZE_FRAME_MS"):
        tidy.RESIZE_FRAME_MS = frame
    app.show_home(); app.update()
    drag(f"[{frame}ms] Home")
    app.show_tab(0); app.set_layout("columns"); app.files_tab.load(paths, False); app.update()
    drag(f"[{frame}ms] Rename Columns")
    app.set_layout("stacked"); app.update()
    drag(f"[{frame}ms] Rename Stacked")
    if not hasattr(tidy, "RESIZE_FRAME_MS"):
        break
if hasattr(tidy, "RESIZE_FRAME_MS"):
    tidy.RESIZE_FRAME_MS = 0
    for t in app.tabs:
        t.fit_columns = lambda: None
    app.set_layout("columns"); app.update()
    drag("[0ms, no fit_columns] Rename Columns")
app.destroy()
