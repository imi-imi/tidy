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
        t = time.perf_counter(); settle(w, h); times.append((time.perf_counter() - t) * 1000)
        time.sleep(0.016)  # a mouse move about every frame
        app.update()
    settle(980 - len(label), 690)  # end each drag at a new size
    t = time.perf_counter()
    while not page_fits() and time.perf_counter() - t < 3:
        app.update(); time.sleep(0.002)
    app.update()
    catch = (time.perf_counter() - t) * 1000
    times.sort()
    print(f"{label:28s} per drag step: median {times[len(times)//2]:6.1f}  p90 {times[int(len(times)*.9)]:6.1f} ms | page catches up {catch:5.0f} ms after you stop", flush=True)

drag("Home")
app.show_tab(0); app.files_tab.load(paths, False); app.update()
drag("Rename Files, Columns")
app.set_layout("stacked"); app.update()
drag("Rename Files, Stacked")
app.show_tab(3); app.update()
drag("Duplicates, Stacked")
if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.GetClassLongPtrW.restype = ctypes.c_size_t
    u.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_size_t]
    GCL_STYLE = -26
    names = ctypes.create_unicode_buffer(256)
    for label, hwnd in (("wrapper", int(app.wm_frame(), 16)), ("toplevel", app.winfo_id()), ("child", app.stack.winfo_id())):
        u.GetClassNameW(hwnd, names, 256)
        print(label, names.value, hex(u.GetClassLongPtrW(hwnd, GCL_STYLE)), flush=True)
    for hwnd in (int(app.wm_frame(), 16), app.winfo_id(), app.stack.winfo_id()):
        st = u.GetClassLongPtrW(hwnd, GCL_STYLE)
        u.SetClassLongPtrW(hwnd, GCL_STYLE, st & ~0x3)  # drop CS_VREDRAW | CS_HREDRAW
    drag("NO-REDRAW Duplicates")
    app.show_tab(0); app.update()
    drag("NO-REDRAW Rename Stacked")
    app.set_layout("columns"); app.update()
    drag("NO-REDRAW Rename Columns")
app.destroy()
