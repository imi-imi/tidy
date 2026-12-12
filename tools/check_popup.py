"""Temporary: check rounded popup corners on a real Windows desktop."""
import os, sys, json, base64, io, faulthandler
faulthandler.dump_traceback_later(60, exit=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
cfg = os.path.join(os.environ["APPDATA"], "tidy"); os.makedirs(cfg, exist_ok=True)
json.dump({"workflow": "general", "view": "dark"}, open(os.path.join(cfg, "settings.json"), "w"))
import tidy
from PIL import ImageGrab
app = tidy.App(); app.geometry("1000x700+0+0"); app.update()
def go():
    app.show_theme_menu(); app.update()
    pm = [w for w in app.theme_btn.winfo_children() if isinstance(w, tidy.PopupMenu)][0]
    def grab():
        app.update()
        x, y, w, h = pm.winfo_rootx(), pm.winfo_rooty(), pm.winfo_width(), pm.winfo_height()
        im = ImageGrab.grab((x - 10, y - 10, x + w + 10, y + h + 10)).convert("RGB")
        key = tuple(int(tidy.key_color(tidy.C["bg"])[i:i + 2], 16) for i in (1, 3, 5))
        corner = [im.getpixel((10 + dx, 10 + dy)) for dx in range(3) for dy in range(3)]
        print("key", key, "corner pixels", corner, "key pixels in corner:", sum(p == key for p in corner), flush=True)
        buf = io.BytesIO(); im.save(buf, "PNG"); print("PNG:" + base64.b64encode(buf.getvalue()).decode(), flush=True)
        app.destroy()
    app.after(500, grab)
app.after(500, go); app.mainloop()
