"""Opens the update prompt and a menu in each theme and screenshots them (Mac runner)."""
import base64, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tidy
from PIL import Image

out, tag = sys.argv[1], sys.argv[2]
app = tidy.App()
steps = []
for view in ("light", "grey", "dark"):
    steps += [("theme", view), ("prompt", view), ("menu", view)]


def shot(name):
    app.update()
    time.sleep(0.8)
    p = os.path.join(out, f"{tag}-{name}.png")
    subprocess.run(["screencapture", "-x", p])
    im = Image.open(p)
    s = im.width / app.winfo_screenwidth()
    x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
    im.crop((int(x * s), int(y * s), int((x + w) * s), int((y + h) * s))).save(p)
    print(f"IMG {tag}-{name} {base64.b64encode(open(p, 'rb').read()).decode()}", flush=True)


def run(i=0):
    if i >= len(steps):
        app.destroy()
        return
    kind, view = steps[i]
    if kind == "theme":
        app.set_view(view)
    elif kind == "prompt":
        d = tidy.UpdateDialog(app, "1.5.0", "https://github.com/imi-imi/tidy/releases", {})
        app.after(1200, lambda: (shot(f"prompt-{view}"), d.close()))
    else:
        app.show_theme_menu()
        def done():
            shot(f"menu-{view}")
            for w in list(app.winfo_children()) + list(app.theme_btn.winfo_toplevel().winfo_children()):
                if isinstance(w, tidy.PopupMenu) and w.winfo_exists():
                    w.close()
            app.event_generate("<Escape>")
        app.after(1200, done)
    app.after(2500, run, i + 1)


app.after(3000, run)
app.mainloop()
