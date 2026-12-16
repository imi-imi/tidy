"""Clicks Stacked / Columns for real and films the window right after each click (about 60 frames a second)
to see whether the new layout appears at once or piece by piece."""
import base64, io, json, os, subprocess, sys, time
import mss
from PIL import Image

out = sys.argv[1]
d = json.load(open(os.path.join(out, "coords.json")))
x, y, w, h = d["win"]
IS_MAC = sys.platform == "darwin"


def click(px, py):
    if IS_MAC:
        subprocess.run(["cliclick", f"c:{px},{py}"])
    else:
        import ctypes
        u = ctypes.windll.user32
        u.SetCursorPos(px, py)
        u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0)


with mss.mss() as sct:
    scale = sct.monitors[1]["width"] / (sct.monitors[1]["width"])  # logical coordinates
    region = {"left": x, "top": y, "width": w, "height": h}
    click(*d["columns"]); time.sleep(1.5)  # first click on a Mac only brings the window forward
    for n, which in enumerate(["stacked", "columns", "stacked", "columns"]):
        frames = []
        click(*d[which])
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.2:
            img = sct.grab(region)
            frames.append((time.perf_counter() - t0, Image.frombytes("RGB", img.size, img.rgb)))
        # keep only frames that differ from the one before
        kept, last = [], None
        for t, im in frames:
            small = im.resize((160, 100))
            if last is None or sum(abs(a - b) for a, b in zip(small.tobytes(), last.tobytes())) > 3000:
                kept.append((t, im))
            last = small
        print(f"CLICK {which}: {len(frames)} frames in 1.2 s, {len(kept)} different, at "
              + ", ".join(f"{1000*t:.0f}ms" for t, _ in kept), flush=True)
        if True:
            thumbs = [im.resize((480, int(480 * im.height / im.width))) for _, im in kept[:8]]
            sheet = Image.new("RGB", (480 * min(4, len(thumbs)), thumbs[0].height * ((len(thumbs) + 3) // 4)), "white")
            for i, t in enumerate(thumbs):
                sheet.paste(t, ((i % 4) * 480, (i // 4) * t.height))
            b = io.BytesIO(); sheet.save(b, "PNG")
            print(f"IMG {which}{n} " + base64.b64encode(b.getvalue()).decode(), flush=True)
        time.sleep(1.5)
