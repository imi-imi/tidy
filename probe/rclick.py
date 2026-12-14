"""Right-clicks a row in each theme and screenshots the menu (Windows/Mac runner)."""
import base64, os, subprocess, sys, time, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tidy
from PIL import Image, ImageGrab

out = sys.argv[1]
src = tempfile.mkdtemp()
for n in ("Barrel_01.fbx", "Barrel_01_BaseColor.png", "Barrel_01_Normal.png", "Crate_02.fbx",
          "Crate_02_BaseColor.png", "Crate_02_Roughness.png", "Lamp_03.fbx", "Lamp_03_Emissive.png"):
    open(os.path.join(src, n), "w").write(n)
app = tidy.App()
t = app.files_tab


def shot(name):
    app.update()
    time.sleep(0.8)
    p = os.path.join(out, f"{name}.png")
    if tidy.IS_MAC:
        subprocess.run(["screencapture", "-x", p])
        im = Image.open(p)
    else:
        im = ImageGrab.grab()
    s = im.width / app.winfo_screenwidth()
    x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
    im = im.crop((int(x * s), int(y * s), int((x + w) * s), int((y + h) * s)))
    im.save(p)
    print(f"IMG {sys.platform}-{name} {base64.b64encode(open(p, 'rb').read()).decode()}", flush=True)


views = ["light", "grey", "dark"]


def run(i=0):
    if i >= len(views):
        app.destroy()
        return
    app.set_view(views[i])
    app.update()
    tree = t.tree
    ids = tree.get_children()
    tree.selection_set(ids[2:4])
    tree.see(ids[3])
    app.update()
    x, y, w, h = tree.bbox(ids[3])

    class E:
        pass
    e = E()
    e.x, e.y = x + 120, y + h // 2
    e.x_root, e.y_root = tree.winfo_rootx() + e.x, tree.winfo_rooty() + e.y
    t.list_menu(e)

    def done():
        shot(f"rclick-{views[i]}")
        for m in tree.winfo_children():
            if isinstance(m, tidy.PopupMenu) and m.winfo_exists():
                m.close()
        app.after(2500, run, i + 1)
    app.after(1500, done)


app.show_tab(0)
t.load([os.path.join(src, n) for n in sorted(os.listdir(src))], False)
app.after(3000, run)
app.mainloop()
