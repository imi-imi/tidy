import sys, os, json, shutil, tempfile, faulthandler
faulthandler.dump_traceback_later(120, exit=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
home = tempfile.mkdtemp()
os.environ["HOME"] = os.environ["APPDATA"] = home
import tidy
sp = tidy.settings_path()

def run(name, action, settle=1500):
    app = tidy.App()
    out = {}
    def go():
        for t in app.winfo_children():
            if t.winfo_class() == "Toplevel":
                t.destroy()
        app.update()
        out["opened"] = (app.geometry(), app.state(), app.is_maximized(), app.winfo_rootx(), app.winfo_rooty())
        out["areas"] = tidy.screen_areas(app)
        action(app)
    app.after(settle, go)
    app.mainloop()
    saved = json.load(open(sp)).get("window")
    print(f"{name}: opened={out['opened']} areas={out['areas']} saved={saved}", flush=True)
    return out, saved

def later(app, f, ms=800):
    app.after(ms, f)

def resize(app):
    app.geometry("980x700+60+20"); app.update()
    later(app, app.on_close)

def maximize(app):
    app.state("zoomed"); app.update()
    later(app, lambda: (print("  while maximized:", app.geometry(), app.state(), app.is_maximized()), app.on_close()))

def unmax(app):
    app.state("normal"); app.update()
    later(app, lambda: (print("  after un-maximize:", app.geometry()), app.on_close()))

run("first", lambda a: later(a, a.on_close))
run("resize", resize)
run("reopen", lambda a: later(a, a.on_close))
run("maximize", maximize)
run("reopen-max", unmax)
s = json.load(open(sp)); s["window"].update(x=6000, y=3000, maximized=False); json.dump(s, open(sp, "w"))
run("offscreen", lambda a: later(a, a.on_close))
print("PROBE DONE")
