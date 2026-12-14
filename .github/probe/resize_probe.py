"""Times live window resizing in tidy. Usage: python resize_probe.py <path-to-tidy-repo>"""
import json, os, sys, tempfile, time, faulthandler
faulthandler.dump_traceback_later(600, exit=True)
repo = sys.argv[1]
tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
os.environ["HOME"] = tmp
os.makedirs(os.path.join(tmp, "tidy"), exist_ok=True)
for d in (os.path.join(tmp, "tidy"), os.path.join(tmp, ".config", "tidy"), os.path.join(tmp, "Library", "Application Support", "tidy")):
    os.makedirs(d, exist_ok=True)
    json.dump({"workflow": "general", "check_updates": False, "layout": "columns"}, open(os.path.join(d, "settings.json"), "w"))
sys.path.insert(0, repo)
import tidy
# fill a tab with files so the list has rows
files = tempfile.mkdtemp()
paths = []
for i in range(300):
    p = os.path.join(files, f"asset_{i:03d}_final.png"); open(p, "w").close(); paths.append(p)
app = tidy.App()
app.update()
app.geometry("1120x900+0+0"); app.update()

def sweep(label, steps=60):
    times = []
    for k in range(steps):
        w = 1000 + (k % 30) * 12 if (k // 30) % 2 == 0 else 1360 - (k % 30) * 12
        h = 760 + (k % 30) * 6 if (k // 30) % 2 == 0 else 940 - (k % 30) * 6
        t = time.perf_counter()
        app.geometry(f"{w}x{h}")
        app.update()
        times.append((time.perf_counter() - t) * 1000)
    times.sort()
    print(f"{label:28s} median {times[len(times)//2]:7.1f} ms   p90 {times[int(len(times)*.9)]:7.1f} ms   max {times[-1]:7.1f} ms", flush=True)

sweep("Home")
app.show_tab(0); app.files_tab.load(paths, False); app.update()
sweep("Rename Files, Columns")
app.set_layout("stacked"); app.update()
sweep("Rename Files, Stacked")
app.show_tab(2); app.update()
sweep("Create Folders, Stacked")
app.set_layout("columns"); app.update()
sweep("Create Folders, Columns")
# switching to a page that was hidden while the window changed size
sw = []
for i in (0, 1, 3, 2, 0, 1):
    app.geometry(f"{1100 + i*40}x{850 + i*10}"); app.update()
    t = time.perf_counter(); app.show_tab(i); app.update(); sw.append((time.perf_counter() - t) * 1000)
    page = app.tabs[i]
    assert (page.winfo_width(), page.winfo_height()) == (app.stack.winfo_width(), app.stack.winfo_height()), (i, page.winfo_width(), app.stack.winfo_width())
t = time.perf_counter(); app.show_home(); app.update(); sw.append((time.perf_counter() - t) * 1000)
print("Tab switch after a resize    " + "  ".join(f"{x:.0f}" for x in sw) + " ms", flush=True)
app.destroy()
