"""Times window resizing in tidy, waiting until each new size is fully drawn.
Usage: python resize_probe2.py <path-to-tidy-repo> [scenario]"""
import json, os, sys, tempfile, time, faulthandler
faulthandler.dump_traceback_later(600, exit=True)
repo = sys.argv[1]
tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
os.environ["HOME"] = tmp
for d in (os.path.join(tmp, "tidy"), os.path.join(tmp, ".config", "tidy")):
    os.makedirs(d, exist_ok=True)
    json.dump({"workflow": "general", "check_updates": False, "layout": "columns"}, open(os.path.join(d, "settings.json"), "w"))
sys.path.insert(0, repo)
import tkinter as tk
from tkinter import ttk
import tidy

def settle(app, w, h):
    app.geometry(f"{w}x{h}")
    end = time.perf_counter() + 2
    while True:
        if time.perf_counter() > end:
            print("  did not reach", w, h, "got", app.winfo_width(), app.winfo_height(), flush=True)
            break
        app.update()
        if app.winfo_width() == w and app.winfo_height() == h:
            break
    app.update()

def sweep(app, label, steps=40):
    times = []
    for k in range(steps):
        w = 700 + (k % 20) * 15 if (k // 20) % 2 == 0 else 1000 - (k % 20) * 15
        h = 520 + (k % 20) * 9 if (k // 20) % 2 == 0 else 700 - (k % 20) * 9
        t = time.perf_counter()
        settle(app, w, h)
        times.append((time.perf_counter() - t) * 1000)
    times.sort()
    print(f"{label:34s} median {times[len(times)//2]:6.1f}  p90 {times[int(len(times)*.9)]:6.1f}  total {sum(times):7.0f} ms", flush=True)

# 0. an empty Tk window, for comparison
root = tk.Tk(); print("screen", root.winfo_screenwidth(), root.winfo_screenheight()); root.geometry("1000x700+0+0"); root.update()
sweep(root, "Empty window")
root.destroy()
# 0b. a window with 120 plain ttk buttons
root = tk.Tk(); root.geometry("1000x700+0+0")
f = ttk.Frame(root); f.pack(fill="both", expand=True)
for i in range(120):
    ttk.Button(f, text=f"b{i}").grid(row=i // 10, column=i % 10, sticky="nsew")
for c in range(10): f.columnconfigure(c, weight=1)
root.update(); sweep(root, "120 plain buttons")
root.destroy()

files = tempfile.mkdtemp()
paths = []
for i in range(300):
    p = os.path.join(files, f"asset_{i:03d}_final.png"); open(p, "w").close(); paths.append(p)
app = tidy.App()
app.minsize(1, 1)
app.geometry("1000x700+0+0"); app.update()
def count(w): return 1 + sum(count(c) for c in w.winfo_children())
print("widgets:", count(app), flush=True)
sweep(app, "tidy Home")
app.show_tab(0); app.files_tab.load(paths, False); app.update()
sweep(app, "tidy Rename Files, Columns")
app.set_layout("stacked"); app.update()
sweep(app, "tidy Rename Files, Stacked")
app.set_layout("columns"); app.update()
app.stack.pack_forget(); app.update()
sweep(app, "tidy header+bottom only")
app.destroy()
