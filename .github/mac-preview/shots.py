"""Temporary: open tidy on a GitHub Mac runner and take screenshots (removed before merge)."""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, os.getcwd())
out = sys.argv[1]
os.makedirs(out, exist_ok=True)
home = tempfile.mkdtemp()
os.environ["HOME"] = home
import tidy

demo = os.path.join(home, "Desktop", "crate_assets")
os.makedirs(demo)
for n in ("crate_wood_BaseColor.png", "crate_wood_Normal.png", "crate_wood_Roughness.png",
          "crate_wood.fbx", "barrel_metal_BaseColor.png", "barrel_metal.fbx", "barrel_metal_Normal.png"):
    open(os.path.join(demo, n), "w").close()

def shot(name):
    subprocess.run(["screencapture", "-x", os.path.join(out, name + ".png")])
    print("shot", name, flush=True)

def run(view, first=False):
    path = tidy.settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if first:
        if os.path.exists(path):
            os.remove(path)
    else:
        json.dump({"workflow": "3d", "view": view, "check_updates": False}, open(path, "w"))
    app = tidy.App()
    app.geometry("1000x760+40+40")
    steps = []
    if first:
        steps += [(2500, lambda: shot("1-first-launch-workflow-picker"))]
    else:
        steps += [(1200, lambda: app.files_tab.load([os.path.join(demo, f) for f in sorted(os.listdir(demo))], False)),
                  (1500, lambda: app.files_tab.rules.vars["pre"].set("SM_")),
                  (2800, lambda: shot(f"2-main-{view}")),
                  (3200, app.show_theme_menu),
                  (4200, lambda: shot(f"3-theme-menu-{view}")),
                  (4500, lambda: [w.destroy() for w in app.winfo_children() if isinstance(w, tidy.tk.Toplevel)]),
                  (5000, lambda: tidy.AboutDialog(app)),
                  (6200, lambda: shot(f"4-about-{view}"))]
    for t, f in steps:
        app.after(t, f)
    app.after(steps[-1][0] + 600, app.destroy)
    app.mainloop()

run("light", first=True)
run("light")
run("dark")
print("settings saved at", tidy.settings_path(), os.path.exists(tidy.settings_path()))
print("drop on:", tidy.enable_drop_mac(tidy.tk.Tk(), print))
print("update check:", tidy.fetch_latest())
