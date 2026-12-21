"""
tidy
----
Four tools: Rename Files, Rename Folders, Create Folders (group files by name similarity)
and Find Duplicates (copies with the same contents go to the Recycle Bin / Trash or a folder).

Run:  python tidy.py
Needs only Python 3.8+ (tkinter is included with the standard Windows/Mac installer).
"""

import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
import tkinter.font as tkfont
from tkinter import ttk, filedialog

APP_VERSION = "1.7.0"   # keep in step with the VERSION file
TAGLINE = "Made for creatives. Handy for everyone."
REPO_URL = "https://github.com/imi-imi/tidy"
PROFILE_URL = "https://github.com/imi-imi"
RELEASES_API = "https://api.github.com/repos/imi-imi/tidy/releases/latest"
IS_MAC = sys.platform == "darwin"
# a right-click: Button-3, plus Button-2 and Control-click on a Mac (Tk 8.6 calls the Mac right button 2)
RIGHT_CLICK = ("<Button-3>", "<Button-2>", "<Control-Button-1>") if IS_MAC else ("<Button-3>",)

# Text size: all text goes through pt() or fs(). BASE_TEXT makes every piece of text bigger at once.
# Text you read (lists, boxes, labels, hints) goes through fs(), so the Aa slider also makes it bigger or
# smaller. Buttons, tabs, header and menus use pt(): they grow with BASE_TEXT but not with Aa.
# The Aa slider counts in percent of the recommended size for the screen (100%), in even 10% steps.
TEXT_STEPS = (80, 90, 100, 110, 120, 130, 140, 150)
DEFAULT_TEXT_PERCENT = 100
OLD_TEXT_SIZES = {"small": 90, "default": 100, "large": 120, "larger": 130}  # the Aa menu before the slider
TEXT = {"factor": 1.0, "screen": 1.0}  # screen: Windows' recommended scale / the scale in use (see below)
BASE_TEXT = 1.2  # every font size is multiplied by this (1.0 = the old, smaller text)


def text_percent(value):
    """The saved Text size as one of TEXT_STEPS (also reads the old Small/Default/Large/Larger names)."""
    if isinstance(value, str):
        value = OLD_TEXT_SIZES.get(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return DEFAULT_TEXT_PERCENT
    return min(TEXT_STEPS, key=lambda p: abs(p - value))


def set_text_percent(percent):
    TEXT["factor"] = TEXT["screen"] * percent / 100


def pt(points):
    """A font size for fixed text (buttons, tabs, titles), scaled by BASE_TEXT only."""
    return max(7, round(points * BASE_TEXT))


def fs(points):
    """A font size for text you read, scaled by BASE_TEXT and the Text size slider.
    Given in pixels (a negative size in Tk), so each 10% step grows every piece of text by the same
    share; whole points are a third coarser and made some steps look like no change at all."""
    return -max(9, round(points * BASE_TEXT * TEXT["factor"] * 96 / 72))


def windows_scale_ratio():
    """Windows' recommended display scale divided by the scale in use, for the primary screen (1.0 if
    they're the same, which is the usual case, or if it can't be read).
    tidy lets Windows enlarge its whole window to the scale in use, so its text already follows that.
    If someone runs another scale than Windows recommends for the screen (say 100% on a laptop where it
    recommends 150%), the default text follows Windows' recommendation instead."""
    if os.name != "nt":
        return 1.0
    out = {}

    def read():  # in its own thread, so making it DPI-aware leaves tidy's windows alone
        import ctypes
        import struct
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.MonitorFromPoint.restype = ctypes.c_void_p
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.SetThreadDpiAwarenessContext(-4)  # per-monitor aware: Windows tells the real DPI
        mon = user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)  # 1 = the primary screen
        dx, dy = wintypes.UINT(), wintypes.UINT()
        if ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(mon), 0, ctypes.byref(dx), ctypes.byref(dy)):
            return
        # Windows' scale list; "Recommended" is stored as a number of steps away from the one in use
        scales = (100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500)
        cur = min(range(len(scales)), key=lambda i: abs(scales[i] - dx.value * 100 / 96))
        n_paths, n_modes = wintypes.UINT(), wintypes.UINT()
        if user32.GetDisplayConfigBufferSizes(2, ctypes.byref(n_paths), ctypes.byref(n_modes)):  # 2 = active only
            return
        paths = ctypes.create_string_buffer(72 * n_paths.value)  # DISPLAYCONFIG_PATH_INFO
        modes = ctypes.create_string_buffer(64 * n_modes.value)  # DISPLAYCONFIG_MODE_INFO
        if user32.QueryDisplayConfig(2, ctypes.byref(n_paths), paths, ctypes.byref(n_modes), modes, None):
            return
        for i in range(n_paths.value):
            low, high, source_id, mode_i = struct.unpack_from("<IiII", paths, 72 * i)
            if mode_i < n_modes.value:  # the primary screen's picture starts at the top-left corner (0, 0)
                kind, = struct.unpack_from("<I", modes, 64 * mode_i)
                x, y = struct.unpack_from("<ii", modes, 64 * mode_i + 28)
                if kind != 1 or (x, y) != (0, 0):  # 1 = a source mode
                    continue
            # DISPLAYCONFIG_SOURCE_DPI_SCALE_GET (type -3): min, current and max scale, as steps from Recommended
            req = ctypes.create_string_buffer(struct.pack("<iIIiIiii", -3, 32, low, high, source_id, 0, 0, 0), 32)
            if user32.DisplayConfigGetDeviceInfo(req):
                return
            _mn, rel, _mx = struct.unpack_from("<iii", req, 20)
            rec = max(0, min(len(scales) - 1, cur - rel))
            out["ratio"] = scales[rec] / scales[cur]
            return

    def safe():
        try:
            read()
        except Exception:
            pass

    t = threading.Thread(target=safe, daemon=True)
    t.start()
    t.join(2)
    return min(2.5, max(0.5, out.get("ratio", 1.0)))


def version_tuple(v):
    """'v1.3.1' -> (1, 3, 1)"""
    return tuple(int(n) for n in re.findall(r"\d+", v or "")[:3])


def ssl_context():
    """The Mac app carries its own list of trusted certificates (the system's isn't reachable)."""
    try:
        import ssl
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def fetch_latest(timeout=5):
    """Ask GitHub for the newest release: (version, page url, files), or None if offline or anything goes wrong.
    files maps each file name (tidy.exe, tidy.dmg) to (download url, sha256 or None, size)."""
    try:
        import urllib.request
        req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                            "User-Agent": "tidy-update-check"})
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
            data = json.load(r)
        files = {}
        for a in data.get("assets") or []:
            digest = a.get("digest") or ""
            files[a["name"]] = (a["browser_download_url"],
                                digest[7:].lower() if digest.startswith("sha256:") else None, a.get("size"))
        return data["tag_name"].lstrip("v"), data.get("html_url") or REPO_URL + "/releases/latest", files
    except Exception:
        return None


# ---- one-click update: download the new version, check it, swap it in for this copy, restart
UPDATE_PREFIX = REPO_URL + "/releases/download/"


def install_target():
    """What a one-click update replaces: this tidy.exe on Windows, this tidy.app on a Mac.
    None (so tidy offers a normal download instead) when running from source, from the dmg itself,
    or from a folder tidy isn't allowed to change (like Program Files)."""
    if not getattr(sys, "frozen", False):
        return None
    exe = os.path.abspath(sys.executable)
    if os.name == "nt":
        target = exe
    elif IS_MAC:
        i = exe.find(".app/Contents/")
        if i < 0:
            return None
        target = exe[:i + 4]
        if target.startswith("/Volumes/") or "AppTranslocation" in target:
            return None  # still inside the dmg, or a Mac "quarantined" copy: it has to be moved to Applications first
    else:
        return None
    return target if folder_writable(os.path.dirname(target)) else None


def folder_writable(folder):
    """Can tidy put files in this folder? (Actually tries, since os.access isn't reliable on Windows.)"""
    probe = os.path.join(folder, f".tidy-write-test-{os.getpid()}")
    try:
        with open(probe, "w"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def download_update(url, dest, sha256=None, size=None, progress=None, timeout=30):
    """Download url to dest, then check it's complete and is exactly the file GitHub lists for the release.
    Raises an error (and removes the partial file) if anything is off."""
    import hashlib
    import urllib.request
    if not url.startswith(UPDATE_PREFIX):
        raise ValueError("not a tidy release download")
    h, got = hashlib.sha256(), 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "tidy-updater"})
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r, open(dest, "wb") as f:
            total = size or int(r.headers.get("Content-Length") or 0)
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress and total:
                    progress(min(1.0, got / total))
        if size and got != size:
            raise IOError("the download was cut off")
        if sha256 and h.hexdigest() != sha256:
            raise IOError("the download doesn't match the release")
    except BaseException:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    return dest


def old_copy_path(target):
    """Where the previous version is parked during an update (removed on the next launch)."""
    folder, name = os.path.split(target)
    return os.path.join(folder, (".tidy-old.app" if target.endswith(".app") else "tidy-old.exe"))


def swap_in(target, new):
    """Put the new version where this copy is. A running program can't be overwritten, but it can be renamed,
    so this copy steps aside first. If the new one can't be put in place, this copy goes back."""
    old = old_copy_path(target)
    remove_path(old)
    os.replace(target, old)
    try:
        os.replace(new, target)
    except OSError:
        os.replace(old, target)
        raise


def remove_path(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.lexists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def app_from_dmg(dmg, dest):
    """Copy tidy.app out of a downloaded dmg to dest (next to the app it replaces)."""
    import tempfile
    mount = tempfile.mkdtemp(prefix="tidy-update-")
    subprocess.run(["hdiutil", "attach", dmg, "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount],
                   check=True, capture_output=True, timeout=120)
    try:
        src = os.path.join(mount, "tidy.app")
        if not os.path.isdir(src):
            raise IOError("tidy.app is missing from the download")
        remove_path(dest)
        subprocess.run(["ditto", src, dest], check=True, capture_output=True, timeout=300)
    finally:
        subprocess.run(["hdiutil", "detach", mount, "-force"], capture_output=True, timeout=60)
        try:
            os.rmdir(mount)
        except OSError:
            pass
    subprocess.run(["xattr", "-dr", "com.apple.quarantine", dest], capture_output=True)
    return dest


def install_update(target, url, sha256=None, size=None, progress=None):
    """Download and put a new version in place of target (tidy.exe or tidy.app). Doesn't restart."""
    folder = os.path.dirname(target)
    if target.endswith(".app"):
        import tempfile
        dmg = os.path.join(tempfile.gettempdir(), f"tidy-update-{os.getpid()}.dmg")
        download_update(url, dmg, sha256, size, progress)
        staged = os.path.join(folder, ".tidy-update.app")
        try:
            app_from_dmg(dmg, staged)
            swap_in(target, staged)
        finally:
            remove_path(dmg)
            remove_path(staged)
    else:
        staged = os.path.join(folder, "tidy-update.exe")
        download_update(url, staged, sha256, size, progress)
        try:
            swap_in(target, staged)
        finally:
            remove_path(staged)


def can_update_in_place(target, asset):
    """Update now is offered only when tidy can swap itself (target) AND GitHub lists a checksum for the
    download (asset = (url, sha256, size)), so the new file can be checked before it replaces this one.
    Otherwise it's the plain Download button."""
    return bool(target and asset and asset[1])


def restart_into(target):
    """Open the freshly installed tidy (this copy then closes)."""
    if target.endswith(".app"):
        subprocess.Popen(["open", "-n", target])
    else:
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")  # start fresh, not as a child of this copy
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([target], env=env, creationflags=flags, close_fds=True, cwd=os.path.dirname(target))


def clean_up_old_copy():
    """Remove the previous version left beside this one by an update."""
    target = install_target() if getattr(sys, "frozen", False) else None
    if target:
        remove_path(old_copy_path(target))


def update_file():
    """The file a new version comes in, for this computer: tidy.exe on Windows, tidy.dmg on a Mac."""
    return "tidy.dmg" if IS_MAC else "tidy.exe" if os.name == "nt" else None


def download_url(version, page_url):
    """The direct download for this computer, or the release page if there's no file for it."""
    name = update_file()
    return f"{REPO_URL}/releases/download/v{version}/{name}" if name else page_url


def newer_release(latest, current=APP_VERSION):
    """latest (from fetch_latest) if it's newer than this copy of tidy, else None."""
    if latest and version_tuple(latest[0]) > version_tuple(current):
        return latest
    return None

ABOUT_TEXT = (
    "This tool helps you bulk rename, create folders, and keep your folders clean.",
)

SPLIT_RE = re.compile(r"[_\-\.\s]+")
VERSION_RE = re.compile(r"^(v?\d+|[a-z])$", re.IGNORECASE)  # 01, v02, 3, a


# ---------------------------------------------------------------- grouping logic
def tokenize(name, strip_prefixes):
    stem = os.path.splitext(name)[0]
    for p in strip_prefixes:
        if p and stem.lower().startswith(p.lower()):
            stem = stem[len(p):]
            break
    return [t for t in SPLIT_RE.split(stem) if t]


def common_prefix_len(a, b):
    n = 0
    for x, y in zip(a, b):
        if x.lower() != y.lower():
            break
        n += 1
    return n


def group_similar(paths, min_tokens=1, strip_prefixes=(), ignore_case=True):
    """Group files that share at least `min_tokens` leading name parts.
    Folder name = the shared leading parts (trailing version numbers dropped)."""
    items = []
    for p in paths:
        toks = tokenize(os.path.basename(p), strip_prefixes)
        items.append((p, toks))
    items.sort(key=lambda it: [t.lower() for t in it[1]])

    groups = []  # list of [token_prefix, [paths]]
    for path, toks in items:
        if groups:
            prefix, members = groups[-1]
            shared = common_prefix_len(prefix, toks)
            if shared >= min_tokens:
                groups[-1][0] = prefix[:shared]
                members.append(path)
                continue
        groups.append([list(toks), [path]])

    result = {}
    for prefix, members in groups:
        toks = list(prefix)
        # a lone file keeps its full name minus trailing version bits, but never fewer parts than
        # "Shared name parts" asks for (so 2026-03-14 stays 2026_03_14 instead of 2026)
        while len(toks) > max(1, min_tokens) and VERSION_RE.match(toks[-1]):
            toks.pop()
        name = "_".join(toks) or "Misc"
        key = name.lower() if ignore_case else name
        # merge if two runs produce the same folder name
        existing = next((k for k in result if (k.lower() if ignore_case else k) == key), None)
        result.setdefault(existing or name, []).extend(members)
    return result


def group_by_prefix_list(paths, prefixes):
    """Files starting with one of the user's prefixes go into that folder."""
    result, leftovers = {}, []
    prefixes = sorted([p for p in prefixes if p], key=len, reverse=True)
    for p in paths:
        base = os.path.basename(p).lower()
        hit = next((pre for pre in prefixes if base.startswith(pre.lower())), None)
        if hit:
            result.setdefault(hit.rstrip("_- ."), []).append(p)
        else:
            leftovers.append(p)
    return result, leftovers




# Create Folders can also sort by date or by kind of file
DATE_FOLDERS = (("month", "Month", "2026-03"), ("day", "Day", "2026-03-14"), ("year", "Year", "2026"))
NO_DATE = "No date"
FILE_KINDS = (  # (folder name, the endings that go in it). Anything else goes in "Other".
    ("Images", "jpg jpeg png gif bmp tif tiff webp heic heif svg psd psb ai tga exr hdr dds ico "
               "cr2 cr3 nef arw dng raf orf rw2 raw"),
    ("Video", "mp4 mov avi mkv wmv webm m4v mpg mpeg mts m2ts flv 3gp mxf"),
    ("Audio", "wav mp3 flac aac ogg m4a aif aiff wma opus mid midi"),
    ("Documents", "pdf doc docx txt rtf odt xls xlsx csv ods ppt pptx odp pages numbers key md epub"),
    ("3D", "fbx obj blend gltf glb stl dae 3ds ma mb max c4d usd usda usdc usdz abc ply ztl zpr spp sbs sbsar "
           "mat uasset"),
    ("Archives", "zip rar 7z tar gz bz2 xz zst tgz iso dmg"),
)
OTHER_KIND = "Other"
_KIND_OF = {"." + e: name for name, exts in FILE_KINDS for e in exts.split()}


def group_by_date(paths, by="month", source="taken"):
    """Files grouped by their date: a folder per month (2026-03), day (2026-03-14) or year (2026).
    The date is the one {date} uses: date taken for photos that have one, else date modified.
    Returns ({folder name: [paths]}, [files with no readable date, e.g. ones that are gone])."""
    length = {"year": 4, "month": 7, "day": 10}.get(by, 7)
    result, left = {}, []
    for p in paths:
        date = date_for(p, source) if os.path.exists(p) else None
        if date:
            result.setdefault(date[:length], []).append(p)
        else:
            left.append(p)
    return result, left


def file_kind(path):
    """The folder a file goes in when sorting by type: Images, Video, Audio, Documents, 3D, Archives or Other."""
    return _KIND_OF.get(os.path.splitext(path)[1].lower(), OTHER_KIND)


def group_by_type(paths):
    """Files grouped by what kind of file they are (see FILE_KINDS)."""
    result = {}
    for p in paths:
        result.setdefault(file_kind(p), []).append(p)
    return result


# ---------------------------------------------------------------- workflows
# A Workflow is a set of starting suggestions for one kind of work. You pick one the first time tidy opens
# and can switch any time with the Workflow button. Nothing is locked: it only fills in starting values
# and decides which presets the Presets menu shows.
#
# To add a Workflow, add an entry to this list. That's all.
#   id       saved in settings.json. Never change it once released.
#   group    the heading it's listed under: "Everyday" or "Creative"
#   blurb    one short line shown in the "Choose your Workflow" window
#   folders  Create Folders starting values: group_by ("similar" or "prefix"), parts (shared name parts),
#            ignore (prefixes to ignore), prefixes (for "Prefixes I choose")
#   starter  one built-in preset, based on the most widely used naming in that field (or None).
#            Same shape as a saved preset. {date} = the file's date.
WORKFLOW_GROUPS = ("Everyday", "Creative")
WORKFLOWS = [
    {"id": "general", "name": "General", "group": "Everyday",
     "blurb": "Blank. Set your own rules",
     "folders": {"group_by": "similar", "parts": 1, "ignore": "", "prefixes": ""},
     "starter": None},
    {"id": "3d", "name": "3D Art", "group": "Creative",
     "blurb": "Mesh, texture and material prefixes",
     "folders": {"group_by": "similar", "parts": 1, "ignore": "SM_, SK_, T_, M_, MI_", "prefixes": ""},
     "starter": {"name": "Type prefixes (SM_, T_, M_)",
                 "rules": {"types": "SM_ .fbx .obj .blend .ma .mb .max, T_ .png .tga .exr .tif, M_ .mat .sbsar"}}},
    {"id": "photo", "name": "Photography", "group": "Creative",
     "blurb": "Date-first names, a folder per day",
     "folders": {"group_by": "similar", "parts": 3, "ignore": "", "prefixes": ""},
     "starter": {"name": "Date first (2026-03-14_0042)",
                 "rules": {"pre": "{date}_", "find": "IMG_", "repl": ""}}},
    {"id": "audio", "name": "Audio & SFX", "group": "Creative",
     "blurb": "UCS style names, a folder per category",
     "folders": {"group_by": "similar", "parts": 1, "ignore": "", "prefixes": ""},
     "starter": {"name": "UCS style (add CreatorID_SourceID)",
                 "rules": {"suf": "_CreatorID_SourceID"}}},
    {"id": "vfx", "name": "Video & VFX", "group": "Creative",
     "blurb": "Shot names and versions, a folder per shot",
     # show_scene_shot = 3 parts, e.g. AGM_067_0010_comp_v001 goes into AGM_067_0010
     "folders": {"group_by": "similar", "parts": 3, "ignore": "", "prefixes": ""},
     "starter": {"name": "Version suffix (_v001)",
                 "rules": {"suf": "_v001"}}},
]
DEFAULT_WORKFLOW = "general"


def starter_rules(wid):
    """The rename rules of the Workflow's starter preset, with every box listed (empty if it has none)."""
    starter = get_workflow(wid).get("starter") or {}
    return {k: starter.get("rules", {}).get(k, "") for k in RULE_KEYS}


def last_setup(settings):
    """(rules, preset name or None) saved when tidy last closed, or None if the boxes were empty."""
    rules = settings.get("last_rules") or {}
    rules = {k: rules.get(k, "") for k in RULE_KEYS}
    if not any(rules.values()):
        return None
    return rules, settings.get("last_preset")


def get_workflow(wid):
    """The Workflow with this id, or General if it's unknown (e.g. one that was removed)."""
    return next((w for w in WORKFLOWS if w["id"] == wid), WORKFLOWS[0])


# ---------------------------------------------------------------- rename logic
RULE_KEYS = ("pre", "suf", "find", "repl", "types", "all", "num", "order")
# "Rename all": every name becomes the typed base name plus a number, like BirthdayParty_001.
# How the number looks ("" = the first one); the label shows it after the base name.
NUMBER_STYLES = ("_001", "_01", "-001", " 001")
# Which file gets 1, 2, 3...  ("" = the first one)
FIND_HEADING = "Find & replace"
NUMBER_ORDERS = (("name", "Name order (A to Z)"), ("taken", "Oldest first (date taken)"))
DATE_TOKEN = "{date}"  # typed into a box, becomes the file's date, like 2026-03-14
TIME_TOKEN = "{time}"  # ...the file's time of day, like 18-05-09 (for photos taken on the same day)
FOLDER_TOKEN = "{folder}"  # ...the name of the folder the file is in


def uses_date(r):
    """True if a rename box has {date} or {time} in it, so the file's own date is needed."""
    return any(DATE_TOKEN in (v or "") or TIME_TOKEN in (v or "") for v in (r or {}).values())


def parse_type_prefixes(text):
    """'SM_ .fbx .obj, T_ .png' -> {'.fbx': 'SM_', '.obj': 'SM_', '.png': 'T_'}.
    Each comma-separated group is a prefix followed by the file types it goes on."""
    out = {}
    for group in (text or "").split(","):
        parts = group.split()
        if len(parts) < 2:
            continue
        for ext in parts[1:]:
            ext = ext.lower() if ext.startswith(".") else "." + ext.lower()
            out.setdefault(ext, parts[0])
    return out


# Prefix by type's dropdown (3D Art): each prefix and the file types you can tick for it
TYPE_PREFIX_CHOICES = (
    ("SM_", "Meshes", (".fbx", ".obj", ".blend", ".ma", ".mb", ".max", ".gltf", ".glb", ".usd", ".abc")),
    ("T_", "Textures", (".png", ".tga", ".exr", ".tif", ".jpg", ".psd")),
    ("M_", "Materials", (".mat", ".sbsar")),
)


def join_type_prefixes(mapping):
    """{'.fbx': 'SM_', '.png': 'T_'} -> 'SM_ .fbx, T_ .png' (the text kept in presets), prefixes in menu order."""
    order = [p for p, _w, _e in TYPE_PREFIX_CHOICES]
    groups = {}
    for ext, p in mapping.items():
        groups.setdefault(p, []).append(ext)
    known = {e: i for _p, _w, exts in TYPE_PREFIX_CHOICES for i, e in enumerate(exts)}
    out = []
    for p in sorted(groups, key=lambda p: (order.index(p) if p in order else len(order), p)):
        exts = sorted(groups[p], key=lambda e: (known.get(e, 99), e))
        out.append(p + " " + " ".join(exts))
    return ", ".join(out)


def file_date(path):
    """The file's last-modified date as 2026-03-14 (cameras and recorders set it when the file is made)."""
    try:
        return time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(path)))
    except (OSError, TypeError, ValueError):
        return None


# Where {date} comes from. Saved in settings as date_from.
DATE_SOURCES = (("taken", "Date taken"), ("modified", "Date modified"), ("created", "Date created"), ("today", "Today"))
DEFAULT_DATE_SOURCE = "taken"
DATE_HINT = "No camera date? Uses date modified"
EXIF_DATE_RE = re.compile(rb"((?:19|20)\d\d):(0[1-9]|1[0-2]):(0[1-9]|[12]\d|3[01])( [0-2]\d:[0-5]\d:[0-5]\d)")
_taken_cache = {}


def _tiff_date(f, base):
    """Date and time taken from a TIFF/Exif block that starts at `base` in the open file f,
    as 2026-03-14 18:05:09 (or None).
    Looks for DateTimeOriginal (then DateTimeDigitized) in the Exif folder of tags and the first folder."""
    def read(off, n):
        f.seek(base + off)
        b = f.read(n)
        if len(b) < n:
            raise ValueError("short read")
        return b
    order = {b"II": "<", b"MM": ">"}.get(read(0, 2))
    if not order or struct.unpack(order + "H", read(2, 2))[0] != 42:
        return None

    def tags(ifd_off):
        count = struct.unpack(order + "H", read(ifd_off, 2))[0]
        if count > 1000:
            raise ValueError("not a tag list")
        out = {}
        for i in range(count):
            tag, typ, n, val = struct.unpack(order + "HHI4s", read(ifd_off + 2 + i * 12, 12))
            out[tag] = (typ, n, val)
        return out

    def text(entry):
        typ, n, val = entry
        if typ != 2 or not 19 <= n <= 64:
            return None
        m = EXIF_DATE_RE.match(read(struct.unpack(order + "I", val)[0], n))
        return f"{m.group(1).decode()}-{m.group(2).decode()}-{m.group(3).decode()}{m.group(4).decode()}" if m else None

    ifd0 = tags(struct.unpack(order + "I", read(4, 4))[0])
    folders = [ifd0]
    if 0x8769 in ifd0:  # pointer to the Exif folder
        folders.insert(0, tags(struct.unpack(order + "I", ifd0[0x8769][2])[0]))
    for folder in folders:
        for tag in (0x9003, 0x9004):  # DateTimeOriginal, DateTimeDigitized
            if tag in folder:
                d = text(folder[tag])
                if d:
                    return d
    # older cameras and some phones only write DateTime (when the camera saved the photo)
    return text(ifd0[0x0132]) if 0x0132 in ifd0 else None


def _read_date_taken(path):
    with open(path, "rb") as f:
        head = f.read(4)
        if head[:2] == b"\xff\xd8":  # JPEG: walk the blocks at the start until the Exif one
            f.seek(2)
            while True:
                marker = f.read(4)
                if len(marker) < 4 or marker[0] != 0xFF or marker[1] in (0xDA, 0xD9):
                    return None
                size = struct.unpack(">H", marker[2:])[0]
                start = f.tell()
                if marker[1] == 0xE1 and f.read(6) == b"Exif\x00\x00":
                    return _tiff_date(f, start + 6)
                f.seek(start + size - 2)
        if head in (b"II*\x00", b"MM\x00*"):  # TIFF and the raw files built on it (CR2, NEF, ARW, DNG...)
            d = _tiff_date(f, 0)
            if d:
                return d
        # anything else (HEIC, CR3, PNG, WebP...): look for an Exif block near the start of the file
        f.seek(0)
        buf = f.read(1 << 20)
    # CMT = Canon CR3's Exif boxes, eXIf = PNG's Exif chunk, EXIF = WebP's (its size comes first)
    for mark in (b"Exif\x00\x00", b"CMT2", b"CMT1", b"eXIf", b"EXIF"):
        i = buf.find(mark)
        while i != -1:
            for at in (i + len(mark), i + len(mark) + 4):
                if buf[at:at + 4] in (b"II*\x00", b"MM\x00*"):
                    try:
                        d = _tiff_date(io.BytesIO(buf), at)
                    except (ValueError, struct.error):
                        d = None
                    if d:
                        return d
            i = buf.find(mark, i + 1)
    return None


def date_taken(path):
    """The day the photo was taken, from its Exif data, as 2026-03-14. None if the file doesn't say."""
    t = time_taken(path)
    return t[:10] if t else None


def time_taken(path):
    """When the photo was taken, from its Exif data, as 2026-03-14 18:05:09. None if the file doesn't say.
    Remembered per file, so the preview doesn't read every photo again on each keypress."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in _taken_cache:
        try:
            _taken_cache[key] = _read_date_taken(path)
        except (OSError, ValueError, struct.error, IndexError):
            _taken_cache[key] = None
    return _taken_cache[key]


def date_for(path, source=DEFAULT_DATE_SOURCE):
    """The date {date} becomes for this file: Date taken (date modified if the file has none),
    Date modified, Date created, or None for Today."""
    if source == "today" or not path:
        return None  # apply_rename then uses today
    if source == "taken" and os.path.isfile(path):
        return date_taken(path) or file_date(path)
    if source == "created":
        return file_created(path) or file_date(path)
    return file_date(path)


def time_for(path, source=DEFAULT_DATE_SOURCE):
    """The time of day {time} becomes for this file, as 18-05-09 (dashes, since names can't have colons).
    From the same place as {date}: the moment the photo was taken (date modified if the file doesn't say),
    date modified, date created, or None for now."""
    if source == "today" or not path:
        return None
    if source == "taken" and os.path.isfile(path):
        taken = time_taken(path)
        if taken:
            return taken[11:19].replace(":", "-")
    try:
        st = os.stat(path)
        t = st.st_mtime
        if source == "created":
            t = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else st.st_mtime)
        return time.strftime("%H-%M-%S", time.localtime(t))
    except (OSError, TypeError, ValueError):
        return None


def file_created(path):
    """When the file was created on this computer, as 2026-03-14. Copying or downloading a file resets it.
    Windows and Mac keep it; Linux doesn't, so there it's the date modified."""
    try:
        st = os.stat(path)
        t = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else st.st_mtime)
        return time.strftime("%Y-%m-%d", time.localtime(t))
    except (OSError, TypeError, ValueError):
        return None


def missing_date_taken(paths, r, date_from):
    """How many of these files have no date taken, so {date} uses their date modified instead."""
    if date_from != "taken" or not uses_date(r):
        return 0
    return sum(1 for p in paths if os.path.isfile(p) and not date_taken(p))


def number_text(n, total, style=""):
    """The number Rename all adds: 7 of 120 with "_001" is _007. More digits if there are more files."""
    style = style if style in NUMBER_STYLES else NUMBER_STYLES[0]
    sep = style.rstrip("0123456789")
    width = max(len(style) - len(sep), len(str(total)))
    return f"{sep}{n:0{width}d}"


def _natural(name):
    """Sort key that puts IMG_2 before IMG_10."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", name.lower())]


def number_order(paths, r):
    """The paths in the order Rename all numbers them: by name (IMG_2 before IMG_10),
    or oldest first by date taken (date modified for files without one)."""
    if r.get("order") == "taken":
        def when(p):
            t = time_taken(p) if os.path.isfile(p) else None
            if not t:
                try:
                    t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(p)))
                except (OSError, ValueError):
                    t = "9999"
            return (t, _natural(os.path.basename(p)))
        return sorted(paths, key=when)
    return sorted(paths, key=lambda p: (_natural(os.path.basename(p)), p.lower()))


def renames_all(r):
    return bool((r or {}).get("all", "").strip())


def apply_rename(stem, r, date=None, ext="", n=None, total=1, folder="", clock=None):
    """r = dict(pre, suf, find, repl, types, all, num, order).
    Rename all (a base name in "all") replaces the whole name with it plus number n (Find/replace is
    then not used); otherwise Find/replace runs first. Then the prefix for the file type, then add
    prefix/suffix. {date} becomes `date` (today if none is given), {time} becomes `clock` (now if none
    is given) and {folder} becomes `folder`, the name of the folder the item is in."""
    date = date or time.strftime("%Y-%m-%d")
    clock = clock or time.strftime("%H-%M-%S")

    def fill(text):
        return (text or "").replace(DATE_TOKEN, date).replace(TIME_TOKEN, clock).replace(FOLDER_TOKEN, folder or "")

    if renames_all(r):
        stem = fill(r["all"].strip()) + (number_text(n, total, r.get("num", "")) if n else "")
    elif r.get("find"):
        stem = re.sub(re.escape(r["find"]), lambda _m: fill(r.get("repl", "")), stem, flags=re.IGNORECASE)
    type_pre = parse_type_prefixes(r.get("types", "")).get(ext.lower()) if ext else None
    if type_pre and not stem.lower().startswith(type_pre.lower()):
        stem = type_pre + stem
    pre, suf = fill(r.get("pre", "")), fill(r.get("suf", ""))
    if pre and not stem.startswith(pre):
        stem = pre + stem
    if suf and not stem.endswith(suf):
        stem = stem + suf
    return stem


# Characters Windows doesn't allow in names, plus invisible control characters
BAD_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Names Windows keeps for itself (with or without an extension)
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}


def safe_name(name, fallback):
    """Swap characters Windows doesn't allow for _, and fix names Windows won't accept."""
    name = BAD_CHARS_RE.sub("_", name).strip(" .")
    if name.split(".")[0].strip().upper() in RESERVED:
        name = "_" + name
    return name or fallback


# Image sequences: Barrel.0001.exr, shot_plate.1001.exr. A frame number has 3 digits or more, so the ".5" in
# "report 2.5.pdf" and the ".03" in "at 17.12.03.jpeg" are left alone as part of the name.
FRAME_RE = re.compile(r"^(.+?)(\.\d{3,})$")
DOUBLE_EXTS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")  # endings that count as one extension
MAX_NAME = 255  # the longest name Windows and Macs allow for one file or folder


def split_ext(filename):
    """os.path.splitext, but backup.tar.gz splits into backup + .tar.gz (so a suffix doesn't land in the middle)."""
    low = filename.lower()
    for double in DOUBLE_EXTS:
        if low.endswith(double) and len(filename) > len(double):
            return filename[:-len(double)], filename[-len(double):]
    return os.path.splitext(filename)


def too_long(name):
    """True if a file or folder name is longer than the computer allows (Windows counts characters,
    Macs count bytes, so accents and emoji weigh more there)."""
    return (len(name) if os.name == "nt" else len(name.encode("utf-8", "surrogatepass"))) > MAX_NAME


def rename_file(filename, r, path=None, date_from=DEFAULT_DATE_SOURCE, n=None, total=1, keep_frame=True):
    """path (optional) is where the file is now, so {date} can use the file's own date
    (date_from: "taken", "modified", "created" or "today", see DATE_SOURCES).
    n of total: this file's number for Rename all (keep_frame False: it's not part of an image sequence).
    A frame number before the extension stays at the end: plate.1001.exr + _v001 = plate_v001.1001.exr"""
    stem, ext = split_ext(filename)
    m = FRAME_RE.match(stem) if keep_frame else None
    base, frame = (m.group(1), m.group(2)) if m else (stem, "")
    dated = bool(path) and uses_date(r)
    date, clock = (date_for(path, date_from), time_for(path, date_from)) if dated else (None, None)
    folder = os.path.basename(os.path.dirname(os.path.abspath(path))) if path else ""
    new = (apply_rename(base, r, date, ext, n, total, folder, clock) or base) + frame
    if new == stem:
        return filename
    return safe_name(new + ext, filename)


def numbering(paths, r):
    """For Rename all: (paths in numbering order, {path: (n, total, keep_frame)}). Only items that exist
    get a number. The frames of one image sequence (plate.1001.exr, plate.1002.exr) share one number and
    keep their frame numbers; a lone file whose name just ends in numbers (like "scan.2024.jpeg") doesn't."""
    if not renames_all(r):
        return list(paths), {}
    ordered = number_order(paths, r)
    keys, key_of, size = {}, {}, {}
    for p in ordered:
        if not os.path.exists(p):
            continue
        k = p
        if os.path.isfile(p):
            stem, ext = split_ext(os.path.basename(p))
            m = FRAME_RE.match(stem)
            if m:
                k = (os.path.normcase(os.path.dirname(p)), m.group(1).lower(), ext.lower())
        key_of[p] = k
        size[k] = size.get(k, 0) + 1
        keys.setdefault(k, len(keys) + 1)
    return ordered, {p: (keys[k], len(keys), size[k] > 1) for p, k in key_of.items()}


def safe_folder_name(name):
    return safe_name(name, "Folder")


def unique_path(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{stem} ({i}){ext}"):
        i += 1
    return f"{stem} ({i}){ext}"


def is_case_only_rename(src, dst):
    """True if dst is src with only upper/lower case changed AND names the same item, so renaming is safe.
    On a disk that tells capitals apart (Linux, some Mac and external drives) barrel.fbx and Barrel.fbx can be
    two different files; then this is False and the new name counts as taken, like any other clash."""
    if src.lower() != dst.lower():
        return False
    if src == dst or not os.path.lexists(dst):
        return True
    try:
        return os.path.samefile(src, dst)
    except OSError:
        return False


def rename_case_only(src, dst):
    """Rename when only upper/lower case changes (Barrel -> barrel). Windows needs a hop through a
    temporary name for that; if the second step fails, the item gets its old name back.
    Never replaces a different file that already has the new name (on a disk that tells capitals apart)."""
    if not is_case_only_rename(src, dst):
        raise FileExistsError(f"something called {os.path.basename(dst)} is there already")
    tmp = unique_path(src + ".tmp_rename")
    os.rename(src, tmp)
    try:
        os.rename(tmp, dst)
    except OSError:
        os.rename(tmp, src)
        raise


def move_back(dst, src, stop=None):
    """Undo one move/rename: put dst back at src. Never moves it INTO a folder that now has the old name,
    and never replaces something that now has the old name. stop: see move_file (a move to another drive
    can be cancelled partway, and then the item stays where it is)."""
    if os.path.lexists(src):
        raise FileExistsError(f"something called {os.path.basename(src)} is there now")
    move_file(dst, src, stop)


def same_contents(a, b, stop=None):
    """True if files a and b hold exactly the same bytes."""
    return os.path.getsize(a) == os.path.getsize(b) and _digest(a, stop=stop) == _digest(b, stop=stop)


def remove_copy(original, copy, stop=None):
    """Undo one copy: the copy goes to the Recycle Bin / Trash, so it can be got back if it was changed since.
    Where there's no Recycle Bin (USB sticks, network drives), a file is deleted only if it still matches the
    original byte for byte, so nothing is lost. Otherwise it stays, and OSError says why."""
    if not os.path.lexists(copy):
        return  # already gone
    try:
        move_to_trash(copy)
        return
    except OSError:
        pass
    if os.path.isfile(copy) and os.path.isfile(original) and same_contents(original, copy, stop):
        os.remove(copy)
        return
    raise OSError(f"couldn't move it to the {TRASH_NAME}, and it may have been changed since, so tidy left it")


def undo_steps(log, stop=None, progress=None):
    """Put back what run_plan did (log holds its (src, dst, was_copy) items), newest first. Runs in the
    background: stop() is checked between items (and inside big ones), so Cancel never leaves one half done.
    Returns (restored, left, errors, stopped):
      restored  (now, back) pairs of what moved back, so the lists can follow them
      left      the log items that weren't reached (Cancel), in their first order, so Undo can finish later
      errors    "name: why" for items that couldn't be put back"""
    restored, errors = [], []
    todo = list(reversed(log))
    for i, (src, dst, was_copy) in enumerate(todo):
        if stop and stop():
            return restored, list(reversed(todo[i:])), errors, True
        if progress:
            progress(i, len(todo))
        try:
            if was_copy:
                remove_copy(src, dst, stop)
            else:
                if src.lower() == dst.lower():
                    rename_case_only(dst, src)
                else:
                    move_back(dst, src, stop)
                restored.append((dst, src))
            folder = os.path.dirname(dst)
            if folder != os.path.dirname(src) and os.path.isdir(folder) and not os.listdir(folder):
                os.rmdir(folder)
        except Cancelled:
            return restored, list(reversed(todo[i:])), errors, True
        except Exception as e:
            errors.append(f"{os.path.basename(dst)}: {e}")
    if progress:
        progress(len(todo), len(todo))
    return restored, [], errors, False


# ---- long jobs: a warning before big ones, and a Cancel that only ever stops between files
BIG_JOB_FILES = 1000              # warn before a job with this many files or more...
BIG_JOB_BYTES = 2 * 1024 ** 3     # ...or this much data (2 GB)
COPY_CHUNK = 8 * 1024 * 1024      # big copies go in 8 MB steps, so Cancel works in the middle of a huge file


class Cancelled(Exception):
    """Cancel was pressed. Whatever was in progress was put back, so nothing is left half done."""


def gigabytes(n):
    gb = n / 1024 ** 3
    return f"{gb:.1f} GB" if gb >= 1 else f"{gb:.2f} GB"


def job_size(paths):
    """(how many, total bytes) for a list of files. Folders count as one each and aren't opened up."""
    total = 0
    for p in paths:
        try:
            if os.path.isfile(p):
                total += os.path.getsize(p)
        except OSError:
            pass
    return len(paths), total


def is_big_job(count, size):
    return count >= BIG_JOB_FILES or size >= BIG_JOB_BYTES


def job_stats(count, size, word="files"):
    """The big numbers on a big-job prompt: how many, and how many gigabytes."""
    stats = [(f"{count:,}", word)]
    if size:
        stats.append((gigabytes(size), "in total"))
    return stats


def big_job_prompt(app, title, count, size, word, go_text, extra=""):
    note = ("This may take a while. You can press Cancel at the bottom any time: tidy stops between files, "
            "so nothing is left half done.")
    return ask_prompt(app, "⚠  Big job", title, job_stats(count, size, word), (extra + "\n\n" if extra else "") + note,
                      (("Not now", False), (go_text, True)), cancel_value=False)


def copy_file(src, dst, stop=None):
    """shutil.copy2 that can be cancelled partway through a big file. If stop() turns True, the unfinished copy
    is deleted and Cancelled is raised, so there's never a half-written file. dst must not exist yet."""
    if not stop or os.path.getsize(src) <= COPY_CHUNK:
        shutil.copy2(src, dst)
        return
    out = open(dst, "xb")  # "x": never write over something already there
    try:
        with out, open(src, "rb") as f:
            while True:
                if stop():
                    raise Cancelled
                chunk = f.read(COPY_CHUNK)
                if not chunk:
                    break
                out.write(chunk)
        shutil.copystat(src, dst)
    except BaseException:
        try:
            os.remove(dst)
        except OSError:
            pass
        raise


def move_file(src, dst, stop=None):
    """shutil.move, but a move to another drive (a copy, then removing the original) can be cancelled too.
    Either the file ends up at dst, or it stays where it was: never both, never half."""
    if os.path.isdir(src) or not stop:
        shutil.move(src, dst)
        return
    try:
        os.rename(src, dst)  # same drive: instant
        return
    except OSError:
        if os.path.lexists(dst) or not os.path.exists(src):
            raise
    copy_file(src, dst, stop)
    try:
        os.remove(src)
    except OSError:
        os.remove(dst)  # couldn't remove the original (open in another app?): keep just the original
        raise


def path_key(p):
    """How a path is compared with another: Windows and Macs don't tell capitals apart, so neither does this."""
    k = os.path.normcase(os.path.normpath(p))
    return k.lower() if IS_MAC else k


class Hop(tuple):
    """A log item for a short stop at a temporary name (see plan_steps). Undo treats it like any other step;
    it just isn't counted as one of the user's items."""


def real_steps(log):
    """How many of the user's items a log holds (temporary-name hops left out)."""
    return sum(not isinstance(step, Hop) for step in log)


def plan_steps(plan):
    """The order to do a list of (src, dst) renames/moves in, so names that are about to be given up are free
    in time. Renaming shot_001 to shot_002 while shot_002 becomes shot_003 does shot_002 first. When items trade
    names in a circle (a becomes b, b becomes a), one of them steps aside to a temporary name first.
    Returns [(is_hop, index into plan)]: a hop moves that item to its temporary name; the item's own step comes
    later. Items keep their order wherever that's possible."""
    first = {}
    for i, (src, dst) in enumerate(plan):
        if path_key(src) != path_key(dst):
            first.setdefault(path_key(src), i)
    steps, state, hopped = [], [0] * len(plan), set()  # state: 0 not looked at, 1 waiting for a name, 2 done
    for start in range(len(plan)):
        stack = [start] if not state[start] else []
        while stack:
            i = stack[-1]
            if not state[i]:
                state[i] = 1
                holder = first.get(path_key(plan[i][1]))  # the item that has the name this one wants
                if holder is not None and holder != i:
                    if not state[holder]:
                        stack.append(holder)  # it goes first
                        continue
                    if state[holder] == 1 and holder not in hopped:  # a circle: it steps aside
                        hopped.add(holder)
                        steps.append((True, holder))
            stack.pop()
            state[i] = 2
            steps.append((False, i))
    return steps


def run_plan(plan, copying=False, stop=None, progress=None):
    """Do (src, dst) moves/renames/copies one at a time, in the order plan_steps gives (so renames that hand
    names to each other work). stop() is checked between files (and inside big copies), so a cancelled run
    never leaves a file half done, and never while an item waits under a temporary name.
    progress(done, total) is called as it goes.
    Returns (log, errors, stopped); log holds (src, dst, was_copy) for what really happened, for Undo."""
    log, errors, stopped = [], [], False
    steps = [(False, i) for i in range(len(plan))] if copying else plan_steps(plan)
    parked, done = {}, 0  # parked: items waiting under a temporary name {index: (temporary path, its log item)}
    for hop, i in steps:
        src, dst = plan[i]
        halt = None if parked else stop
        if halt and halt():
            stopped = True
            break
        if progress:
            progress(done, len(plan))
        now = src
        try:
            if hop:
                tmp = unique_path(src + ".tmp_rename")
                os.rename(src, tmp)
                parked[i] = (tmp, Hop((src, tmp, False)))
                log.append(parked[i][1])
                continue
            done += 1
            if i in parked:
                now = parked[i][0]
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if now == src and is_case_only_rename(src, dst):
                if copying or src == dst:
                    continue
                rename_case_only(src, dst)
            else:
                dst = unique_path(dst)
                if copying:
                    if os.path.isdir(src):
                        shutil.copytree(src, dst)
                    else:
                        copy_file(src, dst, halt)
                else:
                    move_file(now, dst, halt)
            parked.pop(i, None)
            log.append((now, dst, copying))
        except Cancelled:
            stopped = True
            break
        except Exception as e:
            errors.append(f"{os.path.basename(src)}: {e}")
            if i in parked:  # it couldn't get its new name: give it the old one back if that's still free
                tmp, hop_item = parked.pop(i)
                try:
                    if os.path.lexists(src):
                        raise FileExistsError(src)
                    os.rename(tmp, src)
                    log.remove(hop_item)
                except OSError:
                    errors[-1] += f" (it is now called {os.path.basename(tmp)})"
    if progress:
        progress(done if not stopped else real_steps(log), len(plan))
    return log, errors, stopped


def find_clashes(plan, copying=False):
    """Work out where each (src, dst) will really end up, the same way App.execute does.
    A name that is already taken (on disk, or by an earlier item in the plan) gets " (1)" added. A name
    that another item in the plan is giving up is free (see plan_steps).
    Returns {src: final_dst} for only the items whose name clashes."""
    key = path_key
    # run_plan frees a name before another item takes it, so every name that's being given up counts as free
    gone = set() if copying else {key(src) for src, dst in plan if key(src) != key(dst)}
    added, clashes = set(), {}
    order = range(len(plan)) if copying else [i for hop, i in plan_steps(plan) if not hop]

    def taken(p):
        k = key(p)
        return k in added or (k not in gone and os.path.exists(p))

    for src, dst in (plan[i] for i in order):
        if is_case_only_rename(src, dst):  # same item, only the case changes: never a clash
            final = dst
        else:
            final = dst
            if taken(final):
                stem, ext = os.path.splitext(dst)
                i = 1
                while taken(f"{stem} ({i}){ext}"):
                    i += 1
                final = f"{stem} ({i}){ext}"
                clashes[src] = final
        if not copying:
            gone.add(key(src))
        gone.discard(key(final))
        added.add(key(final))
    return clashes


def mark_clashes(buf, prefix, clashes):
    """Show the real new name of clashing rows in the preview, colored as a warning."""
    for n, (par, iid, opts) in enumerate(buf.rows):
        src = iid[len(prefix):] if iid.startswith(prefix) else None
        if src in clashes:
            values = list(opts.get("values", ("",)))
            values[0] = os.path.basename(clashes[src]) + "   (name taken)"
            tags = tuple(t for t in opts.get("tags", ()) if t != "changed") + ("clash",)
            buf.rows[n] = (par, iid, dict(opts, values=tuple(values), tags=tags))


def clash_note(n):
    if not n:
        return ""
    return (f"\n\n{n} {'name is' if n == 1 else 'names are'} already taken. "
            f"{'It' if n == 1 else 'They'} will get a number added, like \"Barrel (1).fbx\" "
            "(shown in yellow in the preview).")


def remap_path(p, pairs):
    """Follow renames/moves in order, including items inside a renamed folder."""
    for src, dst in pairs:
        if p == src:
            p = dst
        elif p.startswith(src + os.sep):
            p = dst + p[len(src):]
    return p


LAYOUTS = ("columns", "stacked")  # Columns: rules on the left, list on the right. Stacked: the long layout.
DEFAULT_LAYOUT = "columns"


def folder_summary(paths):
    """Where these items live, for the folder bar: (text to show, folder to open) or (None, None) if empty."""
    dirs = sorted({os.path.dirname(p) for p in paths})
    if not dirs:
        return None, None
    if len(dirs) == 1:
        return dirs[0], dirs[0]
    try:
        common = os.path.commonpath(dirs)
    except ValueError:  # different drives, like C: and D:
        common = ""
    if common:
        return f"{len(dirs)} folders inside  {common}", common
    return f"{len(dirs)} folders on different drives", None


def open_folder(path):
    """Show a folder in File Explorer (or Finder / the file manager). Given a file, opens it in its usual app."""
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])


open_file = open_folder
SHOW_IN = "Show in Finder" if sys.platform == "darwin" else "Show in File Explorer" if os.name == "nt" \
    else "Show in folder"


def show_in_folder(path):
    """Open the folder that holds this file, with the file picked out (on Windows and Mac)."""
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) or "."])


# ---------------------------------------------------------------- duplicates
# A copy's name often ends in " (1)", " - Copy", "_copy", "copy 2" or "Kopie": the file without that is the original.
COPY_MARK = re.compile(r"(\s*\(\d+\)|[\s_-]+(-\s*)?(copy|kopie|copie)(\s*\(?\d+\)?)?)$", re.I)
HEAD = 64 * 1024  # bytes read first: most files that differ already differ here


def looks_like_copy(path):
    return bool(COPY_MARK.search(os.path.splitext(os.path.basename(path))[0]))


def keeper_order(path):
    """Sort key for which copy to keep: a name without "copy" or "(1)" first, then the oldest, then the shortest name."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = float("inf")
    return (looks_like_copy(path), mtime, len(os.path.basename(path)), path.lower())


def _digest(path, limit=None, stop=None):
    h = hashlib.blake2b(digest_size=20)
    left = limit
    with open(path, "rb") as f:
        while left is None or left > 0:
            if stop and stop():  # also checked inside one big file, so Stop scan answers right away
                raise Cancelled
            chunk = f.read(1 << 20 if left is None else min(1 << 20, left))
            if not chunk:
                break
            h.update(chunk)
            if left is not None:
                left -= len(chunk)
    return h.hexdigest()


MATCH_BY = (  # (key, label) for what files must share to count as copies. Contents is the only exact one.
    ("contents", "Same contents"),
    ("name", "Same name"),
    ("size", "Same size"),
    ("taken", "Same date taken"),
)
DEFAULT_MATCH = ("contents",)


def clean_match(by):
    """The match choices in a fixed order, with unknown ones dropped. Never empty: Same contents if nothing's left."""
    by = [k for k, _label in MATCH_BY if k in (by or ())]
    return tuple(by) or DEFAULT_MATCH


def name_key(path):
    """A file's name without " (1)", " - Copy" and the like, ignoring upper/lower case.
    So "IMG_0042 (1).JPG" and "img_0042.jpg" count as the same name. The extension still has to match,
    so a photo's RAW and JPEG versions are never treated as copies of each other."""
    stem, ext = os.path.splitext(os.path.basename(path))
    return COPY_MARK.sub("", stem).strip().lower() + ext.lower()


def find_duplicates(paths, progress=None, stop=None, by=DEFAULT_MATCH):
    """Files that count as copies of each other. Returns [(key, [paths])] with the copy to keep first in each group.
    By default (Same contents) only files with exactly the same contents match, whatever their names. Cheap checks
    go first: only files of the same size are read, and only the first 64 KB until that matches too. Empty files
    are left out (they all match each other but aren't real copies).
    by: what else must match: "name", "size", "taken" (date taken). Without "contents" no file is read through.
    progress(done, total) is called now and then; stop() returning True ends the scan early (returns [])."""
    by = clean_match(by)
    todo = match_groups(paths, by)
    if "contents" in by:
        return read_duplicates(todo, progress, stop)
    if stop and stop():
        return []
    return sorted_groups([(_key_text(key), sorted(g, key=keeper_order)) for key, g in todo])


def match_groups(paths, by=DEFAULT_MATCH):
    """The cheap first pass: [(key, [paths])] for files that share everything in "by" that can be told without
    reading the whole file (size, name, date taken). With Same contents, only these files need reading, so this is
    what the "big scan" warning counts. Each key is a tuple that starts with the size when contents or size matter."""
    by = clean_match(by)
    groups, seen = {}, set()
    for p in paths:
        try:
            st = os.stat(p)
        except OSError:
            continue
        if not os.path.isfile(p) or st.st_size == 0:
            continue
        ident = (st.st_dev, st.st_ino) if st.st_ino else os.path.normcase(os.path.realpath(p))
        if ident in seen:  # the same file loaded twice (or a hard link): not a copy
            continue
        seen.add(ident)
        key = []
        if "contents" in by or "size" in by:
            key.append(st.st_size)
        if "name" in by:
            key.append(name_key(p))
        if "taken" in by:
            taken = time_taken(p)
            if not taken:  # no date taken in the file: nothing to match on, so it's left out
                continue
            key.append(taken)
        groups.setdefault(tuple(key), []).append(p)
    return [(key, group) for key, group in groups.items() if len(group) > 1]


def same_size_groups(paths):
    """The cheap first pass for Same contents: [(size, [paths])] for sizes that more than one file has."""
    return [(key[0], g) for key, g in match_groups(paths, DEFAULT_MATCH)]


def _size_of(key):
    return key[0] if isinstance(key, tuple) else key


def _key_text(key):
    return "|".join(str(k) for k in key) if isinstance(key, tuple) else str(key)


def sorted_groups(out):
    out.sort(key=lambda kg: (os.path.basename(kg[1][0]).lower(), kg[0]))
    return out


def scan_size(todo):
    """(files, bytes) the scan may have to read: every file that shares its size with another."""
    return sum(len(g) for _k, g in todo), sum(_size_of(k) * len(g) for k, g in todo)


def read_duplicates(todo, progress=None, stop=None):
    """Read the files in each group from match_groups (or same_size_groups) and keep only exact copies."""
    total, done = sum(len(g) for _k, g in todo), 0
    out = []
    try:
        for key, group in todo:
            size = _size_of(key)
            by_head = {}
            for p in group:
                if stop and stop():
                    return []
                try:
                    by_head.setdefault(_digest(p, HEAD), []).append(p)
                except OSError:
                    pass
                done += 1
                if progress:
                    progress(done, total)
            for same in (g for g in by_head.values() if len(g) > 1):
                if size <= HEAD:  # the first 64 KB was the whole file
                    by_full = {"": same}
                else:
                    by_full = {}
                    for p in same:
                        try:
                            by_full.setdefault(_digest(p, stop=stop), []).append(p)
                        except OSError:
                            pass
                for digest, g in by_full.items():
                    if len(g) > 1:
                        out.append((f"{_key_text(key)}:{digest or _digest(g[0])}", sorted(g, key=keeper_order)))
    except Cancelled:
        return []
    if stop and stop():
        return []
    return sorted_groups(out)


def human_size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


TRASH_NAME = "Trash" if IS_MAC else "Recycle Bin"


def move_to_trash(path):
    """Send a file to the Recycle Bin (Windows) or the Trash (Mac), where it can be put back from.
    Raises OSError if that isn't possible, and never deletes the file for good."""
    path = os.path.abspath(path)
    if not os.path.lexists(path):
        raise FileNotFoundError(path)
    if os.name == "nt":
        _trash_windows(path)
    elif IS_MAC:
        _trash_mac(path)
    else:
        if not shutil.which("gio") or subprocess.run(["gio", "trash", path], capture_output=True).returncode:
            raise OSError("Couldn't move it to the Trash")
    if os.path.lexists(path):
        raise OSError(f"Couldn't move it to the {TRASH_NAME}")


def _trash_windows(path):
    import ctypes
    from ctypes import wintypes
    # Only fixed drives have a Recycle Bin. On USB sticks and network drives Windows would delete the
    # file for good instead, so tidy refuses there.
    root = os.path.splitdrive(path)[0] + "\\"
    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) != 3:  # 3 = DRIVE_FIXED
        raise OSError("This drive has no Recycle Bin. Use \"Move into a Duplicates folder\" instead")

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p),
                    ("pTo", ctypes.c_wchar_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]

    # FO_DELETE, with FOF_ALLOWUNDO (to the Recycle Bin) | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op = SHFILEOPSTRUCTW(None, 3, path + "\0", None, 0x40 | 0x10 | 0x04 | 0x400, False, None, None)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) or op.fAnyOperationsAborted:
        raise OSError("Windows couldn't move it to the Recycle Bin (is it open in another app?)")


def _trash_mac(path):
    """NSFileManager trashItemAtURL, the same call Finder uses. Needs no permission prompt."""
    import ctypes
    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Foundation.framework/Foundation")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send_addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value

    def send(restype, obj, sel, *args):
        argtypes = [ctypes.c_void_p] * (2 + len(args))
        if args and isinstance(args[0], bytes):
            argtypes[2] = ctypes.c_char_p
        fn = ctypes.CFUNCTYPE(restype, *argtypes)(send_addr)
        target = objc.objc_getClass(obj) if isinstance(obj, bytes) else obj
        return fn(target, objc.sel_registerName(sel), *args)

    pool = send(ctypes.c_void_p, b"NSAutoreleasePool", b"new")
    try:
        s = send(ctypes.c_void_p, b"NSString", b"stringWithUTF8String:", path.encode("utf-8"))
        url = send(ctypes.c_void_p, b"NSURL", b"fileURLWithPath:", s)
        fm = send(ctypes.c_void_p, b"NSFileManager", b"defaultManager")
        if not send(ctypes.c_bool, fm, b"trashItemAtURL:resultingItemURL:error:", url, None, None):
            raise OSError("macOS couldn't move it to the Trash")
    finally:
        send(None, pool, b"drain")


FILE_TYPES = [
    ("All files", "*"),
    ("Images", "*.png *.jpg *.jpeg *.tga *.tif *.tiff *.exr *.hdr *.bmp *.gif *.psd *.webp *.dds "
               "*.PNG *.JPG *.JPEG *.TGA *.TIF *.TIFF *.EXR *.HDR *.BMP *.GIF *.PSD *.WEBP *.DDS"),
    ("3D files", "*.fbx *.obj *.blend *.gltf *.glb *.uasset *.spp *.sbsar *.ztl *.ma *.mb *.usd *.usda *.usdz "
                 "*.FBX *.OBJ *.BLEND *.GLTF *.GLB *.UASSET"),
]
PRESET_FILE_TYPES = [("tidy presets", "*.json"), ("All files", "*")]


def file_types():
    """The file type filters for the Select Files window.
    On Mac, Tk lets you pick only files that match one of the filters (it lumps them together and
    ignores "All files"), so PDFs, Word and Excel files showed greyed out. So Mac gets no filter at all,
    and every file can be picked. Windows keeps the list, with "All files" picked first."""
    return [] if IS_MAC else FILE_TYPES


def ask_files(title="Select files"):
    """Show the Select Files window and return the picked paths (empty if nothing was picked)."""
    types = file_types()
    kw = {"filetypes": types} if types else {}
    return list(filedialog.askopenfilenames(title=title, **kw) or [])
JUNK = {"desktop.ini", "thumbs.db", ".ds_store"}


# ---------------------------------------------------------------- theme
# Two color schemes. The theme button (top right) picks one, or follows the Windows/Mac setting.
PALETTES = {
    "dark": {
        "bg": "#13151b", "card": "#1c1f27", "field": "#272b35", "hover": "#313644", "border": "#3a404e",
        "text": "#eceff4", "muted": "#8b93a3",
        "accent": "#3b82f6", "accent2": "#60a5fa", "accent_dim": "#2563eb", "on_accent": "#ffffff",
        "yellow": "#fcd34d", "green": "#4ade80", "red": "#ff6b7a",
        "stripe": "#20232c", "sel": "#2563eb", "pill": "#272b35", "entry_ring": "", "tab_hover": "#272b35",
    },
    "light": {
        "bg": "#eef1f6", "card": "#ffffff", "field": "#f2f5fa", "hover": "#e6ebf3", "border": "#d5dce8",
        "text": "#1a2030", "muted": "#667085",
        "accent": "#2563eb", "accent2": "#3b82f6", "accent_dim": "#1d4ed8", "on_accent": "#ffffff",
        "yellow": "#d97706", "green": "#15803d", "red": "#dc2626",
        "stripe": "#f7f9fc", "sel": "#2563eb", "pill": "#ffffff", "entry_ring": "#d5dce8", "tab_hover": "#e2e7f0",
    },
    "grey": {  # "Deep Slate" in the menu (key stays "grey" so saved settings keep working)
        "bg": "#1e2633", "card": "#283244", "field": "#334057", "hover": "#3d4b63", "border": "#475672",
        "text": "#eef2f8", "muted": "#a3b1c6",
        "accent": "#3b82f6", "accent2": "#7cb4fb", "accent_dim": "#2563eb", "on_accent": "#ffffff",
        "yellow": "#fcd34d", "green": "#5ee08f", "red": "#ff8a96",
        "stripe": "#232c3b", "sel": "#2563eb", "pill": "#334057", "entry_ring": "", "tab_hover": "#334057",
    },
}
C = dict(PALETTES["dark"])  # the colors in use right now

# >>> generated by tools/make_images.py (rounded UI pieces and logos) - do not edit by hand
IMG = {
    "dark": {
        "card": "iVBORw0KGgoAAAANSUhEUgAABkAAAAPoCAIAAAAJGaXUAAAdRElEQVR42u3du3LlxhVAUXQDJEdS6HLk//9EPUgC3Q5GJVuyQo+0g7WiW3gkJ9x1+mL845//Ov7HmOM8X855znkeYxzHPgAAAADg/28ce6/1POt5ns+9/iRDXX98Y4zr5fW8rnOeex/72MdWrwAAAAD4RvYxxzlfrvHyrJfnvu/Pj/37HvW7gHWe58vbl/O81lprLfMDAAAA4Jvbex9772OM+fr25byuz/dfnuf57f787dd5XW/f/TDHXPdt6woAAACAv9re677nmG/f/XBe/9m7+jVgzXm9ffl+r/U1dhkXAAAAAH+DMfbee623L9/P+WvDmsdxjDFe395sXQEAAABQsffr29sY4/gasK6X1/O8tj+9AgAAAKBhr3We1/XyehzHHGNe57n3cnIQAAAAgIox9l7XeY4x53ld87y284MAAAAAlOy953md1zXnnOoVAAAAAEF77znnHEPAAgAAAKBo7z3GnHNOswAAAACgSb0CAAAAoE7AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBNwAIAAAAgTcACAAAAIE3AAgAAACBtrrVMAQAAAICmtdbce40xzAIAAACAmjHG3muuJWABAAAAUDTGWGvN577Xc2tYAAAAAKSMMdZzP/c9917384wxj73NBQAAAICEvceY9/PsveZxHPfnx/PcY/oiIQAAAAAJY87nue/Pj+M45nEce++P9/fDKUIAAAAAIsb4eH/fex9fA9ZxHGvd77/8NOYcYzhLCAAAAMDfY+8xxpjz/Zef1rq/XvvPscHnvt9//nHtNa/LNhYAAAAAf7Ux5nWtvd5//vG5798uX//9zPM86+efrpfX87rOee597GNbyAIAAADgGxpjHGOM41nPx/vH/fmxf9+jrj88v/f+/Hi/74/zfDnnOed5jHEcGhYAAAAA38I41n7W/azneT73+pMM9W/HqQsL920rywAAAABJRU5ErkJggg==",
        "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACC0lEQVR42u3WO3OjMBiGUUkIjMGO9zJb7f//f5s4+AICbZFJtto2cXFOxaDuK555489fv8O7Jrf7/dh1u9Q0AYDPsq3rPN+v12kty78mD+PT29d+OD6dfnS7PqboWACfKTVN1/V9P9QayjK/B/pwCiEcjt+eTt+3bd22zaUAvmBEb1uMYRgOIcR5voUYU6h1GI+H42lZ5hBCjOYzwBd4y++yzIfjaRiPodaUcx7GQymLNAM8QqZLWYbxkHNOfT+mlEOt7gLwEGpNKff9mNpuV+sWzGeAh1nRtW5tt0tNztV8BnisDV2bnJNDADwmgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABBNoJAAQaAIEGEGgABBpAoAEQaAD+G+i1lBijQwA8jhjjWkpa5nuMKdTqIgAPodYY0zLf0+02bVsJRjTAw+znbSu325RKKZfpNee2GtEAX7+ea87tZXotpaQQ42U6v56f27Z7e3MggC9JcwihbbvX8/NlOocYm2E4hhDm+bauW9f1TdM4E8AnizGm1NQazi9/LtPL28/88Xy9nOf5tt+PXbdLMg3widZS5vl+vU5rWT5+/gU5V56LcLQWbAAAAABJRU5ErkJggg==",
        "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAB/ElEQVR42u3ZOW4bQRBA0eplZqjlCAYc+v53syXN0l0ObCtzSjF4LyKaWQUfhZry7fuP+KfW1te1115qCQDuJWde87qOY87x+dg/fy3Ltm23UmvmzEzzArib2urWb2tf9/3jPPe/j1EiIrbt6fnlNSPHuNQZ4N4bdOYYV0Y+v7xu21NERIkaGcu63Z6ez+uMiFIcNwC+wJ/8ntd5e3pe1i0yam113bbrOoUZ4OszHXFd57pttdXa21pLC2cNgAeRWUvrba2ttcwZLhsAj7JFl8zZWqu1NV8FAR5sh87aWjUIgMck0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQBsBgEADINAAAg2AQAMINAACDcB/Az3HKKUYBMDjKKXMMeoYo5QamSYC8BAyS6ljjHqNY+YISzTAw+zPM8c1jjrHPPa998UKDfD123NE78ux73PMGiXOY/94f1v6EhHp1gHwJWnOjIilLx/vb+exR4keGRGx7+9zzm271dYyp0wD3FMppdaWc779+nme+59dun/+fZ77GFdf1157qU7SAPczx7zmcR3HnOPz8TeM2awI9wrwZAAAAABJRU5ErkJggg==",
        "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACOklEQVR42u3YO2/jRhiG0fl40Z2yvPYaiPP/f1uwxkZ2pJgSSZGTQsl2aWUV51TEgNVbPBhMPH3/Pf2nns2322+zxaquZwmAWxmGvj+3h8N+6Ltfh+Vqvb1+bR+/v7y8LlZNUZQpZXsB3ExV1YvlerPZ5oju3P4b6PXmIaX07fn16fm3cRqnabQUwM3laRpTRNM8RhSn9hgR5XLVPOyenp5f+/4UERFhJ4Dbu+Z3HIfNZjeNw/ncFvVsvt29DEMXURgI4KszXQxDt9291LN50TSPVVXl7NEZ4C7knKuqaprHYr5cT9PoYQPgbi7RaZrG+XJd1PUs55ySQgPcS6JzznU98+4McKcEGkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaBMACDQAAg0g0AAINIBAAyDQAPxvoIehj4iUsi0A7kOOiGHoi+70WRRl1meAO8lzTkVRdqfP4nh8v1wuEWEUgHsQEZfL5Xh8L4a+O3y81fU858kuAF99fZ7qen74eBv6rlxvHs7nNqLYbHbTNOac3aYBviLNOSJms8X7/u1j/xYR5XLVpJRO7XGcxuViWVb19U9jAdxMRFGWVcrjn/sfH/sf18Nytd5ev7pz27bHlHOKKMvSXgA3Mwxd+/dfP3/+cfo8/Dr8B/bGqMdXv26WAAAAAElFTkSuQmCC",
        "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACJklEQVR42u3YMY/iOACGYTuxYSEDaEdTnnTl/f8/trsDBBbs2FeMdq66lqF4nipyUn3Fq8jxr7//CX+klDfTLqfVmHIA4FGWWkq9X+dTreW/Jn8+bV8OL9N+GFNrrfdmL4CHSXm9Wm8236bzfLyc3z8Ox8P3txDCbv96OLwtbWltsRTAw/XWlhDjNO1DCPfbNcYw9B620363fy33awghxmgngMf7yG+5X3f71+207z0MY8rTdCjlFuJgIICv7vRQym2aDmPKw2b7MqbUezcLwDPovY8pbbYvQ87r1hYXGwDP8g8dQ2tLzushpdx7D0GhAZ4l0b33lLJ7Z4AnJdAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0gECbAECgARBoAIEGQKABBBoAgQbgfwNda4kxhtBtAfAceoyx1jKUchuGseszwJPkuYdhGEu5DdfLeak1xmgUgGcQY1xqvV7Ow1LLPL/nvA692QXgq/+fW87reX5fahliDJf5eDr+yKtNCKG77AD4kjL3HkLIq83p+OMyH2MM4/7wFkK4365LW9ar9Zjyx5fGAniYGIdxTKG34+nnfPr1cZg+X1/O7/ffl820y2n1J9MAPEItt1Lv1/lUa/k8/BczqKlSx7rBzwAAAABJRU5ErkJggg==",
        "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACTUlEQVR42u3YQW8aRxzG4ZnZhQXWGNchdkmkKur3/1BVqzTFsdwgvHgX1jM9uM2tV8LheU6jOb6H3+Ef373/GP7TzOY3t3dtu5xMZyGUAMA5xNOx77r9t6eHoX/5/lst2uu31/pus/n469XVdarrUNQZ4HzqybRtl9erdzGGQ/f8b6Dbq1UI4f7DLz9vPuU85jxaCuDcSsl5jDHe/PQ+ptjtdzHGar5Y3q43mw+f+v4QY4wxGgrg/N7yezodVzfrcRxfDvvUNLP1/eY49CklAwH8WCml49Cv7zdNM0ur27u6npSQ7QJwCUrIdT1Z3d6ltl3m1+yyAXAhYoz5NbftMk2bWSk5BIEGuJREl5KnzczdGeBCCTSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAININAmABBoAAQaQKABEGgAgQZAoAH430Afhz7GFEKxBcBlKDGm49CnrtunKpUi0ACXkedSUpW6bp92Tw/jeIpuHQCXIYY0jqfd00Mahv5x+2XazHLOdgH4sXLO02b2uP0yDH3VXq1eDvuY4upm/fo6lpJjjDYCOLO3/DbN/GH7x+P2c4yxmi+WIYRuv8t5nC+WdT0JMQQnaYAziilVVZ1z/rr9/etfn98+q0V7/fY6dM/P+2+llCqlqprYC+BsfT4N/W73tP3zt/3u7++//wBAVK3J27MfOwAAAABJRU5ErkJggg==",
        "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACPUlEQVR42u3YO28iSRiG0arqC21kczGMZjRaacP5///Kqx3AF9zgbqjaAK2zSTHBOVGpwjd4gi/+9fev8L+2ndzPlt3dtK7bEEoA4Bri6TQcD/3+dTcMH5+/9edrvlzPF6uqqnPJJWeDAVxLadrJZHJ3/zB/ed687H5ffqv5ch1CeFx/X3/7eT6fcj6bCuDqiS45n2OMs9ljiOHQv8cYUilhtlg9rn4cj30IIcZoKIDru+T3eOwfVz9mi1UpITVtO1+uhuEjpWQggK+VUhqGj/ly1bRtun9Y1nVTiqMzwE0oJdd1c/+wTN3dNJ+zwwbAjYgx5HPu7qapadpScggKDXAriS4lN03r7gxwowQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBhBoEwAINAACDSDQAAg0gEADINAA/DHQ4zjEmEIotgC4DSXGNI5DOh76VKWizwA3kucSUpWOhz7t33an0xijWwfATYgxnU7j/m2XxmF42W3adpJztgvA18o5t+3kZbcZhyHFGF6fN9vNU9dNQwjFsQPgK1zy23XT7ebp9XkTY6hm83UI4dC/n/O566Z13YQYgkwDXFFMqarqUvJ288/z9t/LZzVbrC+vj2N/6PellJRSSrW9AK7W59M4vO9ft7+f+ve3z9//ALgjsyK4VKFUAAAAAElFTkSuQmCC",
        "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACyklEQVR42u3Yz2rcVRjH4fOe30wnaWZIhkmg2oZm0UW6yEo0kIWW7r0AC70BrZchiAhu9AKkUC/AlQtd+CdoXWbThdCU0IUxkkinnSQzv3NceA/TQZ7nEr6LDy9vjDaupxQpItXSW99e27nX39zrrt1MNQEwD5GmZ8/GR/tnB48uTp6kyKnWlGqMNm6kSKnW9XcejHY/6vQGZdbW9tJiAPNLdHMld5rZxYu/f/vq5PGXKSLV1KwM1lKt1+5+cu3dB+Wylukk1TZF2Atgfsq0TC8iumu370R3NH76Q+TcLF/tj97+8I33Pj4/+yciIjfqDDD3EzoicqplOpms3tqdnZ+/ev443ty+s/XBt/HfyyOylQBep1pSRK3l8Jv383DnfmepX0urzgALcErnWtrOUn+4cz+vbO6V2SzUGWBBEh25zGYrm3u5O9yq7dT5DLBAR3Q77Q63cqqtNQAWTm1zSm5ngAWU1RlgUQttAgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoAEQaAAEGuD/EOhiBYDFU3KKxgwACyeaPD09jKabqjsaYDHUEk13enqYXx7t506nCjTAgvS5ltzpvDzaz6cHD2fn48iNIxpgIc7n3MzOx6cHD5srMU21DG/fnU4mEZEi7APwuupcyqy3Ovjzx89f/PFdszIYvnr+e3RHq7d228tSyyxSkmmAOae51jZyp7faP/71679++Sxy0yxfHaRI46fftxeXyzfe6iwNUmpSbc0FMDfR6TW9pdJOjn/64vjnT1NEqjVGG9dTihSRaumtb6/t3Otv7nXXbqZqMYD55DlNz56Nj/bPDh5dnDxJkVOtKdV/AbMn17+eUdcaAAAAAElFTkSuQmCC",
        "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACxElEQVR42u3YTYpcZRTH4XPeezvVkeqqUIlCSEwggSQ4MoYQFHUXQjZgsgsnzkXQURYgAecOxIEfA2mJcSZB8Ksl9MhOmm5S1VX33tddVAp5niX8Bz8OJy9evh6RkRl1ODW7Nn7jg9Pn77TT16MGAOuQ0R3+M9/fPf71y+XBb5Elao2oefHyjciIWqdv3Ttz814zGg9dX/ulxQDWl+jmVGmb/uT4+S8PDh8/iMyo0Uxnr0aNs+9+dO7te/1yGFaLqH1k2gtgfYbVsFpmtpNr72U7m+99nyWbyfTs9M0Pz71zf3F4mJFZGnUGWPsJnZkl6rBazHeu3O4XJ4v9n8vW7Or01v3l0bxkG1msBPDyMl1Ktsuj+fTW/a3Z1bJz4247GtehV2eATWh0Hfp2NN65cbecvnBn6Lr01gDYkERnDl13+sKd0k4v1X7lfAbYoCO6X7XTSyVqbw2AjVP7EuF2BthARZ0BNrXQJgAQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABBBoAgQZAoAH+D4EerACweYYS2ZgBYONkU7rDvWy2orqjATZDHbLZ6g73yvzpbmnbWqtNADaiz7WWtp0/3S1HTx52J8dZGkc0wEacz6XpTo6PnjxsxqMStU6uv79azDMyMu0D8LLqPNRuNBkf/PjZiz+/aaaz1xb7j7Od7Vy53S+HOvQZIdMAa05zrUOWdjQZHzz64tlPn2YpzWR6LjLme9/1y+X2+Zvt9jiiidqbC2Btsh01o+3aL/7d/fzZ7ieRGTWayZmzERlZTvYfzf/+dhi60r5Stqf2AlhXnqN7/tfx718d/PDxiz++jixRI6L+B4lI1PTobiYxAAAAAElFTkSuQmCC",
        "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC3UlEQVR42u3ZP2/VVRzH8fM95/ZKe1sSuW1jiiFFSZFBMKEykEY34mh0MWFxJvgY3NTFkKiPgMhq1EU0ujVER6JYaTSUBUUaBsKl3D+/33HxKdjemNfrIXyGd745J/pLR1OKiKi1Pbxy6vjGxcW1873F1ZoiAfDfi1QHuzu72zfubF57dG8rItdaU6rRX3o+RUq1rr3x3tqFy91erxmndjI2GcC+yZ2ZMpNGg8H2d59tX/80RaSaSm/h2ZTqmXc+evnNS5NhbobD1LYpnM8A+6dOJs1oHKV7bP21zqHl+7d+iFzK7Nz8iQuXT7916fHuIFJEKeoMsN8iIufUtsPBcOXM+nAwevj7j+W5F9fPvvtJ87RGyilnKwEcZKZTTIZt/8S5v25+W155+/3ll16dDEdRinEADrzRtWm6vdlmUvPSyY1m1KRwOwNMSaNzM2qWTm7k+eXVtmnD4wbAtPQ5t007v7yaa9uYA2Da1LbJHjcApvSQNgLAdBJoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgTQAg0AAINMD/IdC1tQLA1KltjlzsADBtIpf8+O+dXHJt3dEAU3I6t//G+cHtzdItHjoApqfQpVse3N7Mdzevjp7s5VKSIxrgwLVtLmX0ZO/u5tVS6rit9di514eDYaRIEfYBOKg6t+2k15/9+YuP/7z5TektHHn4x0+dZ5ZXTq+Ph6k2k0hJpgH2Oc21baJ0ekcO/Xb9862vP4zcKbNzCynS/V++Hz8d9184252fS9HxZwiwn/JMd2Z2phnt3frqyq9ffpAiUq3RXzqaUkREre3hlVPHNy4urp3vLa7W5IgG2A+R6mB3Z3f7xp3Na4/ubUXkWmtK9R+nAORac09lzQAAAABJRU5ErkJggg==",
        "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC20lEQVR42u3Zz2rcVRjH4fOeXzI2E9roJGgwobEtJVXswigkRTfqVly4KOQCSm7DtaCrbnoFlW6FImhFV23QpWLbWKulhWLbUKhJM39+57jxFpwM8jyX8C4+fDknlldWU4qIqLUcXVxdPne+d2q92zteUyQA/nuR6v7uvd072/evX3n28FZErrWmVGN55UyKlGo9+eHWiQ+2Ot1uO0xlNHQygLHJU9PNdBrs79/97tLv1y6liFRTM9d7OaX6xiefnvnowqgfbX+QSpvCfAYYnzoatYNR5OmltXebFxYe3fwhcm6OzfVee3/r9Y8v/P14L1JE06gzwLhFRM6plP5ef/HsWn9v+PTuj82rqxtnNz9rD2qknHJ2JYDDzHSKUb+8dPLtR79cy0vrm53uTGmLOgMcvpxLWzrdmaX1zTx/eqMdeHQGmKAd3Q7a+dMbeXZhpbQlzGeACelzzqUtswsruZbWOQAmTS1tTmE7A0zkkHYEgMkk0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQDsBgEADINAA/4dA1+IKABOnlhy5cQeASRO5yXuP/8xNrsWOBpiQ6Vz+jfOTnRtNp0m1OgrAZBS6Np3myc6N/GD78mD/eW5yMqIBDl0pucmD/ecPti83R6ZyrWn5nff6e/1IkSLcB+Cw6lzKaHZ+5uZXF//6+ZtmrvfK0z9+ajoLi2+uDfuptm2kJNMAY05zLSWaqdnekd++/XLn6y8iN82xufkU6dGv3w8Phi+eeKszO5Niyp8hwDjl6c70zFQ7PLh99eLtq5+niFRrLK+sphQRUWs5uri6fO5879R6t3e8JiMaYBwi1f3de7t3tu9fv/Ls4a2IXGtNqf4DqFnfNCcJ+SMAAAAASUVORK5CYII=",
        "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACuUlEQVR42u3ZwWqcVRjH4ff9ziQzmczEShOyiI1EsLiqCyl0JV3qDUhuQHSrN+AVVLeKNxC8Bhd1V6hdFapkE2hBKaTQpkmcyXzfd1x4D5NBnucS/osfL+fkzZ29iIzMqH3Zuj06OBxs3y2TW1EDgGXI6M5ftKePZydH3dlxZBO1RtS8ufNeRETU0e2vxh993axv1XZe+yuLASwv0c16Dob91dnlnz/Ojn+KyIgo48mNiLr58XfTO9/0i1nfXkbtItNeAMvTL/pullk29j+LMl28/C2yKePxZOPDLyd3vl2c/5WZmUWdAZZ+QmdmE9F38zejvfv9/G376vfc/eDTrfu/RA4iuojGSgDXe0tHlKjt2cMvmuHBYTO8EbVVZ4AV0ERtm+GN4cFhU7bv1W7234M0ACsgazcr2/eawXS/dotI5zPAivS5qd1iMN1vovbWAFg5tW88bgCs6CFtA4DVJNAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0gECbAECgARBogP9FoKsVAFZPbSId0QCrJ5umffs8y1rU3hoAq3E691nW2rfPm+70UZaRhw6A1Sl0llF3+qiZnxz189eRgwhHNMC16yMH/fz1/OSojAZt1Lrx/ufd/E1mRqR5AK6rzrVv1zZ3L54+uPr71zKevNu+ehJlOtq73y9mtXYZESnTAEtU+xp95mBtc/fij58vn/0QWcp4PI2IxcuH3dXF2vYnZfhOREbtzAWwNFmGzfqkdrPzp9//8+xBREbUvLmzF5GRGbUvW7dHB4eD7btlcsuvIcCy8hzd+Yv29PHs5Kg7O45sotaI+i8sDMXi+8bGtAAAAABJRU5ErkJggg==",
        "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACsUlEQVR42u3az2rcVRjH4fc9v5lM0wzTxPiHYkJJFTQ7kW679ApyAWK24t478AJEl9EbyA0IrtRdKboRIdqAQYXSMlWTMMnM7xwX4i1MBnmeS/guPrwcTu7ceysiIzNaLeM3u92Dbuvd3Hg9WgCwDBnt4rd++rg/O67nP0eWaC2i5c69tyMiog32Dtfe+CDXJm1x1eq1xQCWl+iyloNRu/7r+pcvFqdHERkR3WTrlYgY7n+8vv9hnc/q4jJaH5n2AlieOq/9LLIb7bzXyrg++y4yu8md7cHe++v7H83Pf8/MzE6dAZZ+Qmdmiaj91Z+juw/r9d91+n0p473h/cPF5fMsg4hiJYCbU7IMFpfPh/cPy3ivdLsHZbQZbaHOAKvQ6GiLMtrsdg9Kbj1o/ezfB2kAVkC2fpZbD0q3sdv6eaTzGWBF+lxaP+82dku0ag2AldNq8bgBsKKHtA0AVpNAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AACbQIAgQZAoAH+F4FuVgBYPa1EOqIBVk+W0l+cZTeMVq0BsBqnc81u2F+clTZ9lN0tDx0Aq1Po7G616aPSnx3XqxeRgwhHNMCNq5GDevWiPzsu9fx0/uRocHu71YVGA9xsnVtdDG5vz58c1fPTbrL1ap3+0Mp4dPdhnc9a6zMiMu0EsDyttqiZg+HGa7OTLxcnn0eWbnLn5Yioz76t15eDl94pozsRGa03F8DSZDcqa+PoZ1c/fbY4+TQiI6KbbG5HZGSp08f9029a7bNbz7WJvQCWledoF78u/vhq/uMn/dOv//v93P4BF/rKYn7fGO4AAAAASUVORK5CYII=",
        "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAyklEQVR42u3UMQ0AQAjAwOd1kDDi3yE2CLmT0KGR1Q+Afb4EAAYNgEEDGDQABg1g0AAYNAAGDWDQABg0gEEDYNAAGDSAQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNAAGDWDQABg0gEEDYNAABg2AQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNIBBA2DQABg0gEEDYNAABg2AQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNIBBA2DQABg0gEEDYNAA1w1tXADil1Y2PwAAAABJRU5ErkJggg==",
        "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACJklEQVR42u3YMY/iOACGYTuxYSEDaEdTnnTl/f8/trsDBBbs2FeMdq66lqF4nipyUn3Fq8jxr7//CX+klDfTLqfVmHIA4FGWWkq9X+dTreW/Jn8+bV8OL9N+GFNrrfdmL4CHSXm9Wm8236bzfLyc3z8Ox8P3txDCbv96OLwtbWltsRTAw/XWlhDjNO1DCPfbNcYw9B620363fy33awghxmgngMf7yG+5X3f71+207z0MY8rTdCjlFuJgIICv7vRQym2aDmPKw2b7MqbUezcLwDPovY8pbbYvQ87r1hYXGwDP8g8dQ2tLzushpdx7D0GhAZ4l0b33lLJ7Z4AnJdAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0gECbAECgARBoAIEGQKABBBoAgQbgfwNda4kxhtBtAfAceoyx1jKUchuGseszwJPkuYdhGEu5DdfLeak1xmgUgGcQY1xqvV7Ow1LLPL/nvA692QXgq/+fW87reX5fahliDJf5eDr+yKtNCKG77AD4kjL3HkLIq83p+OMyH2MM4/7wFkK4365LW9ar9Zjyx5fGAniYGIdxTKG34+nnfPr1cZg+X1/O7/ffl820y2n1J9MAPEItt1Lv1/lUa/k8/BczqKlSx7rBzwAAAABJRU5ErkJggg==",
        "entry_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAByElEQVR42u3YQU4jMRCGUZftDgEhcYGRZjn3PxoSCqRju2YRcQNEevHe0r37F59aFX/+/it3EafTU29b1CgA/K5cOeZt368l8/7SS4lSsrX2dH7pva+18vsbAL+mtnrennvfrl+XOWcpUUvJ1vrL61utbYyhzgCP+YPOHGPU2l5e31rrpWSNqKfzc66Za0Y4bgA8TETca3w6P0fUum1bbz3XKuoMcIBI51q99W3bau89U50BjtToXL33GrW5OwMcSmZGbdUQAMck0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQJsAQKABEGgAgQZAoAEEGgCBBkCgAQQagB8JdK4ZEYYAOI6IyDXrGCOilkyLABxCZkQdY9Tb7TbmiKrRAMeoc61jjtvtVjPX/vUZtUVtqdEAj4xz3mu8f31mrlpKzDkuH+9rzd67ezTAQ0RE732tefl4n3OUEr2ULKXMOS+Xj9PpqbctqkYD/LY1175f9/36fXDO/3PCm92WCbW5AAAAAElFTkSuQmCC",
        "entry_f": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC5UlEQVR42u3av2qUWRzH4XNOZiYxRmcQdmDMSBRDgk2mSuxsxEYEm0UrQRH2Fizc1sKLEAQrrVYQYRGbdJpqLCViM3FgFmQGYpx/ec8W7jVMBvZ5LuFbfDi8vzc21zZjTDkXaalWaz1cXr9erl7KIcYAwCzkEGLIk8HXo/33/fazYtj/leV44eKVnIulxk79xtPSSmN08GHca4dcmAxgdmKq1FuLq1enh93eu0fD7scYU2yubS41tpt3X4w6n/q7j6f9LyEXIWRzAcyy0CGmUu1y7dqTxeZW5+W9YXcvrm3snL/zOv/sfX97PxSTWF6xE8CJyJPDkMrnbj6Pp+rfXt0und16UD5T/+fvP0IxjZUzoZjaCOBkXtGVM3l8ONj987ff/zq79SAtb9waHewdD/Zj5bQ6A5ykYhorp48H+6ODveWNW6lSbY577VwUPjsDnLwcclGMe+1KtZlCyCEfuwoCzFOkj0PIKYQYgp+eAeZKDCEmMwDMJ4EGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQTaBAACDYBAAwg0AAIN8L8LdA4hGwJgnuQQcgohhrgQQrQHwHz4L8tpPOhU6q2YkkQDzEWcU6rUW+NBJx19frO4ur1QXc/jHyGVjANwYlIpj38sVNcXV7ePPr+Jaxs75++8zj9739/eD8UklldMBHAi8uQwpPK5m8/jqfq3V7djc21zqbHdvPti1PnU33087X8JuXA2BJitGGIq1S7Xrj1ZbG51Xt4bdvfihYtXci6WGjv1G09LK43RwYdxrx1yYS2AGfY5VeqtxdWr08Nu792jYfdjjCk21zZjTDkXaalWaz1cXr9erl7KIToZAsxGDiGGPBl8Pdp/328/K4b9X1n+F2fc34Kc4wSdAAAAAElFTkSuQmCC",
        "pill": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACqklEQVR42u3aS2/bRhSA0TsPkRKl2DCSrvr/f16RxNaDlEhOF06B1N3Wthbn7EjMahYfLmYmff3jz/i3nHPfD922L6WWXFu0AOD/liIt67ws83Wcpum8ruubBfXN97D/shv2pWwi2iubCPAeWrRSaq2bvh+G5XA5n86nl98XlGH/8GtwTunh6ev+8BARbV2EGeAjMt1aW9ecy3Y31Fpv09jeBDqn/Pj0rd8O83yLiEjJrgF8kJQiYl2WrttuNt11HF/PlnNEiogvj09dv5vnW5JmgM+pdJrnW9fvvjw+vf7IEW03HLbDXp0B7qHR22G/Gw4RLedcdsNhXRZ1BriHRq/LshsOOZfc9dtaa/vP8w4APkVb11pr129z1/Ut3AoC3NEU3SK6rs9ls/HYGeC+hujWymaTS6kh0AB3VuhSalZngPtsdLYJAPdJoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKAB+MhAp2QXAO5OSnlZZo0GuLc6L8ucl9stCTTAffU5Lbdbvl6nFBGt2RGAu9Bairhep3ydxnmeU3ZbCHAf43PO8zxfpzGv63I5H3MpzRAN8PnTc8ulXM7HdV1yRLqcj+P5VOtGowE+t861bsbz6XI+RqQc0SLi5ef363TRaIDPrfN1urz8/P76owz7h4ho0a7jpdTa9dtoLVrz9g7gw9qcci61juPp+cdf6z+D8q9AR0SLmMZLW9daaykbb+8A3ltKKeecclnX+XR8Pj7/+P0Qo75ZfT69jJdT3w/dti+lllxbOPQAeIc6R1qWeVnm6zhN03ld1zcL/gYfz/t+jayBcgAAAABJRU5ErkJggg==",
        "tab_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAyklEQVR42u3UMQ0AQAjAwOctECb8+8QGIXcSOjSy+gGwz5cAwKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGMGgADBoAgwYwaAAMGsCgATBoAIMGwKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGMGgADBrAoAEwaAAMGsCgATBoAIMGwKABMGgAgwbAoAEMGgCDBjBoAAwaAIMGMGgADBrAoAEwaAAMGsCgATBoAIMGwKABMGgAgwbAoAEMGgCDBjBoAAwaAIMGMGgADBrgugHLSQDDHHJXqQAAAABJRU5ErkJggg==",
        "tab_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACVklEQVR42u3ay24bRxBA0eoHORQVmU7sZJP//zsBkSyL4pD98EI2kB8IRSDnLBu9qsVFYabTlz//joiIFDEjYrvsdnf7Wja5lADgvzd6b/1yejue19O/g1x/XZg5598+/b4sdymlOcec09QArqDUWjfbZdmv69v3b/+MMX6e7+8PEVHr5vDHX8uyG6PPOcwL4Jrew7vd7ra7u8t5HWNEpBwxUy6Hz19rqa1dfm3XAFxTiojWLrXUw+evKZeImSPi4eFQNrX3lpI0A3xcpFPqvZVNfXg4RETebpdltx+9qzPALTR69L7s9tvtkpfdfUop/BIEuBFzppSW3X2utc45wvoMcDNb9Jyj1ppLrV7UAdzYDj1LrdkgAG6TQAMINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAm0EAAINgEADCDQAAg3wPwt0by2lZBAAtyOl1FvLrbWUcsxpIgA3Yc6Ucmstr6fXOWdYogFuZn+ec66n13w+r+vpmEuZlmiAj9+eZy5lPR3P5zVHxMvLc7+0UqpGA3xsnUup/dJeXp4jIkekOfrz02PrrdbN+x1jArhynCOi1k3r7fnpcY4ekcr+/iEixhjvHzpq3eZcjArgalJKOZeIdDodvz099t7fz8v+/tP7hTnnenpr7RwpUqSUPZEGuIbR+/lyev3+fHx9mXNG/Hy18QOXI8zszoS0TwAAAABJRU5ErkJggg==",
        "tab_s": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC80lEQVR42u3bz06UVwDG4XPOx/xhgOmQEQMhGGhMNSx6BW6MrVubuHFbexNcAjdR125McKs1brwCF1QTUog0gZQQpiMzwgzfd7qwTbwBYdI8zyW8i19OzsmJ3YXlEEKMRc5lCGF27W5n/WGje6vWWQ05APB1xTDu7Z0fv+9tPzvdff1lkGN3YTnGlHM11VpY/HGz/e0PMRVVWeZyZDeAy0h0UU9Fkauy/8dvhy83LoZHn7Mcr11fyblqXv9+5adfG52li+Eg5yrGFGKyGsBlyNXn8E61Zs57B/tbv5z99TbGlHLIRau78uBJfW5pdNoPMcU0pc4Al3iE/je8o9N+fW5p5cGTotXNIaeQ89K9zcb84vhTPxU1QwFclVTUxp/6jfnFpXubIec0c+NO++b98XCgzgAT0ejhoH3z/syNO6mz/iimIuTKLgATIVcxFZ31R6m5cLsqy+jSGWAyxJiqsmwu3E61+dVcjrwKAkxMoVMuR7X51RSy7ygAkydnB2eACSXQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINIBAmwBAoAEQaID/Q6BjtALAxIkxjU/2YlEPubIGwETIVSzq45O9dHb0LhVFFmiACelzrlJRnB29S73tp7kqQ3QZDTAZYspV2dt+mgYf3vR3XtRaM1U5NgvA1arKca010995MfjwJoUYD15tnJ8c1qbbGg1wxXWebp+fHB682ggxphhiOTzef/549PGgPtsOucrVhTdDgMvzX3jrs+3Rx4P954/L4XEMsZhuzcWYLgaH/d+3pr5Za177rqg1QyxCLo0GcAniVKOoN2Mq/t55+efWz6Pebowp5yp2F5ZDCDEWOZchhNm1u531h43urVpnNWS7AXztPIdxb+/8+H1v+9np7usvg/wPHOD8869WavcAAAAASUVORK5CYII=",
        "chk_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABFklEQVR42tWUTU8CMRRF731toMNMhkhigpFkdGHY+P9/jxu/UMSQASY4fc8FLhRmJhLZeNLda0/T3vZxUkwBABARkoZ9CJiZqqITD8A5fzY674UEIMzw3WYECdi2qhZvsxjrVpHzfnxRqGm5fDcz8GCKgWSa5ePLq6f7uzaXu765JbiYz3YnMD0Ypqq6XpchJL7f36xK8nA3SEgGq3LpvWMnTtyqXIZeIiJm1iAiCBh+wdd6NlcFx0C2lo4TGXgaUQf/XcT2fI+87PZ3IgZDexY/s+cuuWZRtVmnWV7X0TqJGtMsr7YbVW38Iq4f0jwfhUEa6w9SxMk+FOfccDgS5+fPD2bN/YSTYnqaNgIgxvr15fGPje0Tt3OwZojwBXgAAAAASUVORK5CYII=",
        "chk_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABG0lEQVR42t2USU8DMQyFn+1UybQDXQQIJARH/v8/4sKiUlpKl8xIE5tDqwoxC1Rw4smXSM7n5yg2Xd/eAQDATCCGGYhw0O5oqmrolAMg4kaTc5/1yQioXyAjK+PmbT5LqWoFiXOXVzfO+aKITZQ9a5CPQpY/P9y3sXg8vmDprdfLlCpVVU210JSq9epdxA0nZwDoc+8HRyEblEVklkPxBj9EIlwWMfN9JlbTBkfEhJ+LCC3pDBzHadNxoI4vcBwI/xdEfwWy9tdm+24av5Ja0rmIGx8y1WT7clYLmFlK6kMWy62aNo/IYjH1IeT5sHto+4OQUrWcz3bceoacnE62mxWL9LwXFm6QkFDcrmbTx641AiCl6vXl6ZeL7QPdhpwXw+IiQgAAAABJRU5ErkJggg==",
        "chk_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACZUlEQVR42q1Uv2tUQRD+Znfv/bhcNCRBrojxRANa2SgmUQRNp4UYsVGxl/wD2ggGEcVGsPAPEILdiUGxMqiQpEjEUpSgHiqCFzU/3r177+3OWJyGO3OnjcMUAzv7zXz7zSwNlPZABADlAtJ+I24xInGJZPVG3CYBAGAgosP+nv0TwcCwUoGIgJrOBUTEXK9/nP2xeNfVqp2waMfew8WT98JtJRs7oH01gEyg42rlS/msqy8D2Iyld564XSiNZGsrEAa7P12cghNnbRwFvUWhIK48I6U3A5mwdNTGMWmvTRuAAFGCvA8Fz8ZpOHhEmTzb2maCSpmgEyMWaIXRIZVkIAJAZDwo0zZZQRxanvd3qwqrsYwfMHcu+OdGzXoiSoGEO1U1gNog0gAUgVZYiTG8W0+M5VZiWXzHRkMEItRBjSYUy6hnSDJohdSiv0BXTnlG4+Z09vKDy3sknSRtBmLAKFwd984fMl9XxTKunfG299L9eTv9yvUXyDn83QwARYgSjAyp4/s0oKtrUtxKB3ep+SW+9SjrycMy/mkKYBZ0+Zh9y9cfZgAmT3sXx3Lf1mWynBrdIgSRdAYiDQgLCj6m5rIb02ljpa4+SD9/lyAHbrorpNpKDMCwrSvtN6amr0BTczaxAPDitdsSkmshJWJTsG3fUfx+xoShuBTCznFPXsoLaXkh7QqEmSG/nF1qQi+uPGdba7si2k8/BYPHgr6isCalQSbvm8AzQobUhue8Qj6uVpafXhIXt51J3d0V1paegEIVdMOmnEYui1wacRZxFnEaSVZzyfL6m8fVmcsu7vyN/K+P7SfHUEY8AS8rwgAAAABJRU5ErkJggg==",
        "rad_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABtElEQVR42q1UXW/aQBCc3ftyArWxQUClqnns//9JfWgakIFAAPts320fHNGowiC1nae9PWl2bm936MvTNwAAiEhE+oCZAcQYL5k+uAF9iUTEOpdmU2sTEPWppqkP+03jPe5BpZNZHxWz5aSYC+Crc12dGl/FEIx1aVZoY6vz8Y4iIgKw+PxVG7PbrEIIzAQQgBDaqjoppfLp3Nin9c/vwOAbWUTyYq6NLdcvIqKUJmJ6ByulRaRcvxhj82IhIn3hK0TGuYfReLddMRMRAX8UFCJipt1m9ThOjXWDirLJrGubGMJQqf7XYghd69NJ0R+vECXuwfuaiG/3kph8XTubEPFVUUxMoWuH1fym6roWGKzI+E9giaK0uTe3AERrA4jEAaLaV84lg/cXmiguSXxTi8Trzd6/ltpYVurGNokIK6WNO7xu++MVotb76nTMi0WMIiL9TH/ssYjEKPl0cT4e2sYPDiQR7bbrrm1m8yURhdCJRHlHDKEjotl82bbNbru6YQMqzaYAjm97bWyaFcY6AgFgZmuT0adsNM7Op2O5+nFnOi5+BOBfbER/3IPG+3L9/HfG9gteWPiLfYfGvgAAAABJRU5ErkJggg==",
        "rad_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABp0lEQVR42q2U3W7bMAyFD2krimMpcZJiRYEOu9z7v9Iuui1tfhwrdmzV5C4MZMAQJ90wXhEU8enogCI9f/kKAAARqeqQEDMAFblUhuRGpJdMVc3Ezhdra6cXUNuej+U2di3uxW/Qav3o5oUq3mPsYwTAnMxynzsfjofd9ucdEBEBeHz6bDNXh0pEiTAU+77vuo6ZfLE2E7v58Q0YfSOr6mL1MM1cqA4AmGmgDNYwE4BQHbKZK1afVPVy+ifITKx3y1OomHhMNhOfQuX90hg7qmixWCugIgCNO0AiqsC8WA5Kr4BsNnuPEUS3vSRCjNHajIivimJmFunpAyCVnojHGhn/KVhEmJO7g6sK4kRVxhq5berUGHwAZIxp20ZVrptdllsCiBm4wVJmIuB42A+f6Qoodm0V9rnzojKGEZXc+arax9iODiQRlbu3cxOcLwCI6OVCVRVRAM4XTR0Ou82NNZDMF2sAoSoT5tx5YyYEGqYuTY2dTs3EhHL/tnm5bWIyLx6GrGlOdR2YkzRNkzTlJAH03NTb1++nUP7FGiGi2LXb15d/W2y/AKIc4TclPZmyAAAAAElFTkSuQmCC",
        "rad_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACmUlEQVR42q2UvU9UURDFz8y9773ddWFBEIEguBDAwmUxQaS0M5oYP2iMRhv/Aa01FHTa2NsYCy2MdGptiDFqNIZAhaIJCKgRUT52933cGYtNKHCxkalvTn73zJxDHV39AAAiYlUHgNiQnwWg0YaKA0BkVAVQ7Dy2qgKoqvMae+oPXwz2F03QBMCFK+G3qbWZh/Hq3NaznYSoo+sQCIDZe+x6feGSCVKSQCUBQGzZwoWVtekHP1/fARwUO2mZXOM+Im49dTdXOOOi2EUVSMxwpE6SyEUhwNn8sNc8UPr4hECg2kSmPtfUcPRaQ/FcuLZGRMYYBZciih15lg2zqiSVSqatV8UvL74kMjWh2GvszhUuxxtlZsPM5RiiGMrzUJ5FUY7BzMwm3iznile8XF7VgbgG0cETt9JtAxKHxphyjJ4Wun0huHrcO33EDnebmS/yfR2+JZHEpjOqVJ6fJGbodihOtY9IHDGTKCxjfNQvHGAncILCAR4f9S1DFEQkcZJqGyITqAhou1VsMk0qCTGXIhQ7ua+VncAwDMMJ+lq52MmlCMykopRuJBPU9gi7NOxKK8RWRTI+puZl9qtUWapcs19lal4yPkSUmLS8qi5ErRPgytIr9nwRZUIiGJuIphek+rXpBRmbiBIBE1SVPVtZfqsurGk25QdPtp9/DBBUquv3DAodDGD6i8QOaQ8iAmJiXnx0Nv79GcRQ2b7+bGDIy9T1jCSVCkC+JQDzK7r0S30L30BERJxfl119d2/z0zMi87dKNSIt4fIbv2kw09YrsRNJCBp48K2qiogQG78uuz73YmXyBoF0p6zV55oB3fjwFBSkWgdseg/IVzDIsk3ZVKDifr2//+P5TUD+EVrq6Orf6of/rJHdKbY/AxtTgEb5WN4AAAAASUVORK5CYII=",
        "chk_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABEklEQVR42u2US0sDQRCEq7onkM1u1keIAXPwAR48+P//iTcFUZAIRpPNRiGz3R6NyU4gkKMfcxyqa7prmoPhGAAAERXSCTh+Iegwd7MGOwkAQugMR+OsV4AC+KYSCLfvZf02eYlxlRLi6Pzy4urW4XU1c3dw64qDZF6UFH16uE9p6fXNnap+vE8AuJvb1nEzs2VdZVmv0+0u5p8kW56W9/uz6TSEgBYzawU11It5XpSiak1Lv4SQv01J4u4EU9UEe0GmfO8plOZf6OBC7qmoiMN2R3Ft9HR4KnJSV1VelDFG30nTxLwol18La5rWL6KknJyeZb2iiStSRGUTiqoeHQ8o+vr8aGbtfgfD8WHWyKEW2w/FMKtoXNYTJwAAAABJRU5ErkJggg==",
        "chk_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABL0lEQVR42tWUTUvDUBBF752JJumLaaUUF10IxYUb//+/6aZIEURtk36RZMaFSq1tqkU3Hmb13nC4D94M+4MhAAAiQgrgALHFAbqbmeEoEYAoOhtcDdNwIRCnwz/dE3QabLkoHh/u67pqE2ne61+PbjuhW1WVubn5Du9HCFme9/rF7Kktmo5u7pI0K8s54AD8q8ndYWabzTpJOxppWcxIHnhayPLNeqWq28fsQVJVNutV6OQiatbs9whF8GN4MMybCCfBg4lPF3mb5uRE7fx3EXd+/W8SOdpU4t9N447HvS2SLMp5nKRN03z0+F7B3ZvG4iRdLOdmzcFfqRTJu5dpmpkZSVL2iiLaCaGuq+lk3Dq0SRKK2bNGeh7HKkqlULaoKBWCsniZTsZH1gj/arG9Ah8Zq2UIJExSAAAAAElFTkSuQmCC",
        "chk_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACYElEQVR42q1UPU9UQRQ9d2b27b63GyR8CCYadIXaWBgFbAzaaKMYY6GxNzbyB0wkxmis1P+AFiYY0IRCY0EiFGisjEYM2UaK3ajAvn2892butVhE1t3FxpPTzc2Ze++ZM9S9dz9EAFDGVzoLCAR/QACIXSxpBABE9eJmGIiYoLd3eCIYGFXaFxbQjnMBKWIXhaX5yuJDG5bbaVHfwaMDl58FfUUbOaD1bQCZnK6VS6Un521UAdCspYvnHnUUT6brawCD3d8Up+DEWRuFflc/yK+uvCalm4VMYfC0jSIyXos2AAHCGEEWCp6NkvyhUyqT5zRsHlAp47ebiAVaYWRIxSmIAJAyWSLTslhBHBrW+7tVhfVIxo+Zx9eyV0ZMNRalABFQO9egdhi9tUetsBbhxKC+MZZZi+TdChsNkbZeYKeKZWymiFNohcSip0C3LnhG4/5s+r7kAo9kF5ltIQaMwu1x7+qoKa+LZdy55B3ooqeLdvaD6ymQc9gdBoAihDGGh9TZIxrQlQ3p30PHD6vFr/zgZdoZwDL+CQUwC/JZvP3Cd2dSAJMXvetjme9VmZxOjG4wgnYTIg0ICwpZTC2k92aTeqRuP0++/ZBcBtwQPYK0VjNsI6Vz9VfTXaCpBRtbAJj/5Dp8cg1DCdtYxLbuqLr8yvi+2ATCznFnINNLyfRSks8JM0O2yC4xvheuvOE0bBkRTRvL+eKZXM8+YU1Kg0yQNTnPCBlS28x4haBWLq3O3WQbtUyCzmX0xucXpALld4hNXFy1SWiTkOuMQ7E1u1n5+XFmdW7C1tp/I//rY/sFTIZDeP4UljcAAAAASUVORK5CYII=",
        "rad_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABuklEQVR42q1Uy5LaMBCcHtmWzGOXp01tspXc8v+fk0MqB1IJEB4LASyDNZODt0gqheGQ7dNIh56uVqsxHL8jIiICoKr1YNgQUZBwuamHG4guk6o6lw5GE+vaYCYiFSn9Yb2ceV/QPZhW+4GIAMqfPmSTZzCffOGLw6n0KpK4Vn+Yx4k97rd3FAEgouePn6xzm9U8hMAMIhBRCOeiOBhj+sPMunT69XMt/CoRq2qWv7cuXS5mqmpMBDBewcZEqrpczKxNs8mzqtaLrxBZl3Z7g816zgwARP8sVADM2KzmD72BdWmjouH4qTqfJISmVfWrSQjV+TQY5fXxClGr1SlLD/BtL8EovXdpB+CropgNh+rcrOYPVVWdmcDc4BG9EViCmCi+l1si0iiKhVSkwezjcW+tU5U7NKLWOV/sVeW62auf36M4YWNu/CZVZWOiOFkv502Z5NIXv17W/UEuoqpaZ/pvj1VVRPvDfPeyLn3RGEgAi/m30hejbAIghEpV9BUSQgVglE3KsljMpjdqwKStLhHttssotr3+OE4sCETEzEni2t3Hdudxt938mH65/SC49BER/U+N4K2K7TczG/rY2jqJPgAAAABJRU5ErkJggg==",
        "rad_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABmUlEQVR42q2UT2+bQBDF38yyJhiwjWMcV2mrnvr9P08PVdSmSuL/NhCEyc70gMqhMnBI5jTalX779Pbp0W16DwAAEalqszAbACKuPWmWnvHaTVV9P0gWqyAIjTEAnHNlWRy2z1VVYmioUUSE5errbJ6q4q2uRRwAZuNZS4TjfrN+/tWvySMiAF++fR9H09c8ExEiag6dc5dLxczJYuXfBL8ffjTCr4JYVRd392E0zc5HAMzcUP6ZxQCy8zGMpundZ1Vtb/8H+X6QJMsizwxzl2zDXORZMk9HftCp6Db9pICKANRjpYgoaL5YNkqvgIIwfqtrEA18ClFd18E4JuKrotgYI+JoGAQVZ4i5yyN80LBzjtkMBlcVxMapSJfZZZF51mIYpNba8jVTletm7zZPBBAz0MNSZibofrvuyiRXVXk4rMModiJdGCcSRvFhv7lUZWcgiWj78qfIT/FkBkBE2gdVVUQAxJNZkZ82L489NWCCcQzgfNoZNvFkZu2IQE1wPM/6N4Ed2eNu/fT4s99GavsIwAfUyPuL7S8Gj+JLDIhJbwAAAABJRU5ErkJggg==",
        "rad_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACpElEQVR42q2Uz2tUdxTFzz3f73sv8ybRmskEzQ8xpomroBNFaBXqTjcuRAXBhRj/BcGdC3fmT2gXpe1aaF24aKFQUaEtVCRd1BQRkmBEY9TRvJl5733vdTHgIk7c6F1/OXy+595zpFYfBQCICM0CAKFjPABA8zemAYCIM1PAsPX4rgpgZiEZnNrRuJDumnWVIQChtZat/vPy/g+d9f/fP9tKSGr1MQhE3PDRK4ONiy7p0xKmJQChp0fotNfvf//sznWzAMNWWq7av12E46d+qh04E/KizNvQgghiQcu8zDsCbpv8Kqk3mg9/li5WT6FKOlD/+srQ7NlOsykizjkDs1yKIJGnI820bLerI/vMko2l2yKuJxSTwS9rs3PF24x0JFsF1HBogocmqIZWAZKkKzay2sG5eMekWYCwB9GeE/Pp6AEt2s65VoHJYZk/l1w6Fp1s+MN73b8r+uwNYi9BQ1SpmvHt49+FhG2GYjp+RIucpBo8ce10PDPOoAiKmXFeOx17Qg0U0aJMxw6LS0wVstkq+uqQaSlklmP/bk7vZFA4whFBMb2T+3czy0GKqbnKIF1fb4/wmYblxprQm2oa48GSLj7VLkuXa/GpPljSNIaqCSW01jW0e54As+W7jGJVpaBUXL2RLyxr92sLy3r1Rl4qKFAzRj5b+ctCp6fZMrLvm4nztwDArLv+yGFmjAAWVrQIqERQVYgI+ejH4/nLRxDCdPP6Y5YSVbdPHSnbbUBiLwCWXtiTVxZ7xA6qqhrigf7nf37bXLwp4j5U6Ubki2zlXjJ8sDoyrUUIWgosiRB7M9OgKnTxQP/rxT9Wf7ssENsqa5V0G2DN/36BJOlII6pUIbGBEE/f5/sS07D293erv14204+EVmr10ff98Ik18nmK7R2mNVeeHejWkwAAAABJRU5ErkJggg==",
        "popup": "iVBORw0KGgoAAAANSUhEUgAAAlgAAAJYCAIAAAAxBA+LAAAJnklEQVR42u3bzXLTZhTH4XNeCSbBjkK+Qwpk6Ibe/9WUTRmgBRLyQRQ7ScHS24VLew3Yz7PzjFZn85u/R8q9g+cRERGZUWtE1G5nf3t79/HjjdI0ETUA4OeW4zB8+/Zwc3PVX19E5I/kRUTkjxDWiJxOu8OTl1HrfNY/3M8Xi0WmEgLwMzcwotZo23ZjczKZdpF5/vH9bNYvw/dvCDOj1npw9Hxn7/Dy4vPs5rpGLVki0wUBWAW1jnXMyOn2zt7+8fXl+ZezPzOz1miX8/Dg6Je9g+N3f/w+DIumaTOzVlMQgJUZhtlmU2u9vbm6m/Wnv/4WUb+cfcyMUmtMpt3O3tG7t2/qOLbto4hQQQBWbhPWiGjbR3Uc3719s7N3NJl2tUbJzMNnL64uPg+LRWkaCQRgtXNYmmZYLK4uPh8+e5GZZat7mhG3/XWjggCsRwubprntrzNiq3tauu3d+ayvtaZXYwBYD8tXYeazvtveLRsbT+7v56UUcxCA9RmFpZT7+/nGxpOSTRmG78tvKQBgfWbhMHzPppTlD/cAYA1bGBHFGQBYZ0IIgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEAQugEAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEAQugEAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAsIohrA4BwPqpEVHqMDbNIy0EYN0q2DSP6jCWh4e7zc3JOI6Z6SoArIPMHMdxc3Py8HBX+purybTLzFqNQgDWYwzWmpmTadffXJXb/muN2Op2hmEwCgFYhzk4DMNWt1MjbvuvpdZ6/unD7v5x07ajFgKw6hUch6Fp29394/NPH2qtJTPms/768uz01essZbH4vnzOsQBYsQRGxGLxPUs5ffX6+vJsPuszo9l80i1bmFmOTl4O4/D3/d04DkoIwOqodRiHqHVre/f45PTq4uzL2V+ZWWvk3sHz5SMROZ12hycvo9b5rH+4ny8Wi0zfVQDwMw/BiFqjbduNzclk2kXm+cf3s1m/DF/E/yGMzKg1Imq3s7+9vfv48UZpGt8XArACNRyH4du3h5ubq/76Yvkv6X+fSvwD0xNHIkr/vEoAAAAASUVORK5CYII=",
        "sb_thumb": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABIUlEQVR42u3by04CQRCF4aritkAmIwEXxsSl7/9cBBxBVCCp46JxmCFofIC/V9VdX98e4PjT84v9DHeTekUZ0REuWXiEh2Tu3raGbSWpni+nd5WZ7d+3zWbVtgZVvSib6vly8fBoUsRgVt1n5tfnR2lFOcM9prP6dDxkZmaejofprHYPSZfr3N1NpTivmMorew/v/OZ6Gr+Y3mLYPwYIBAKBQCAQCAQCgUAgEAgEAoFAIBAIBAKBQCAQCAQCgUAgEAgEAoFAIBAIBAKBQKA/kN/q+vVJfrPfRZJkfi4kM5O51MkEuruU+10zGk8iIiJG48l+10hZEonDstvMSg6yxCLfmnWZ9sKM5bxms9q+rs0sle6X63oBS3dLpZ2jmpfk4jeDhXRhHRTklgAAAABJRU5ErkJggg==",
        "sb_thumb_h": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABUklEQVR42u3bv04CQRAG8G92txA0hIKCnIgNBoOF7/8iFkhhiLmYECi55nY/i+EOiH+e4Jtq9+a3k5nrx2aPS3RhBvLq4BEuhJFIMaWYSJhZn0r9ieTiaTWdzQF8fW437299Ko7GE3+0WK6eX15BppSm9w+F5bDfeSp4jRhjVc2b5phzm3PbNMeqmscYSToyACEEmncWzAIAGkLwji10DcGKMwI0wAr7AbvpzqNchP34Bf+EkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQ0N+IvyW7j6c9RTMwmG87epbhvM6Y3JdSnJAFgCEYUUrxggGAmeWc63o7GAxjTDGmwWBY19ucs1eLo/HEax72u5LLze1dm/PHZr1Zn9cird/CNDOSKSYAbW79etU4AJJmaHN7muNiV/MbE+R7bWengWYAAAAASUVORK5CYII=",
        "tick": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABn0lEQVR42r2Tv0scQRTHv29mfxjvVMKKRTRFihBIG8Qu5iqDRbA5q2P3RMhBQMh/sLeNf0AkoBaH2TXNXRMkapFCrLSwSWMTsBEUxCtU1rvdm9uX4thw0Ug4QvxWM/Pe5837Dm+Aexcz/TPsuix6ZlNoZvHC6h3eYQ0A7CCaLW2oYydovQIAl1mIv/nLV1l6OVLFSjium3JJM+QYCX4GAIc10K0WuauIy52zgt94Ml9VZ++2mW0/+tgd++3GmaUL68vCUD0NAsCRj4fSUJtZS5u4OmtVPhWM+TyzrBESgFikyfZ6KzfyOPPdDuKSR5SgDHhEiZCtz1lLmwjP1b45qC+4zKKGDgwAIvVBxE+lJkfNjL7sBM33p49O+pz1aDlj6VNhXf2IOJxefUPXKHeS0w4p9eMRJQU/Kvb1ax+EJgaal/GhmTWeJ6pdjxvJ68AxDvJVlrVZanfb/vUGkzus7eZIFYN4XJhi68GAHG5etVXciF8GTv/en+BbervCOgA4a+GL0tf2N9tvzHXPQU8Td9f+pujOIuXO2iNK/uvn/AlppbXuXIN37AAAAABJRU5ErkJggg==",
        "menu_chk_on": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAClklEQVR42q2UO4idVRSFv33+c85//zvXO4mv+BhEsLMRElQIiKKghRAtFSwsxGBlJcEUyVWEEEjQ1sbKyoAPJL4asRnwkcYiWAXR0aAxJPO69/6Pc5bFODdzR4lNNmzYxT7rrLX2OdsAkAwzARx4V/2wQc83qJuuGjvC9xbVRawdMD132MY7z9p2cfD4pbtcOTwm8aRlLeScDdMcEDI55yRnm2Z8leu1N5ffuO13JDMke3TEvi7U34eqXOqmCRDXD8P3CtpJveLb8sFvRvzhMFNb1KPQL5eajc1aXS11zX9namS5EalWs7FZh3651Bb1CDPZwZO6iXpy3hXhbnUNmNn1uGxMRS8awSR8JKf2N8rqftdeWYugCrD/0UOX4ZUnAncuGnUCAwNV7ZW16IpSAvKcA7sgvYPVMTz3sOfw44HXDwWkWV8uSsnN3NsB0iVwtmW5L+DSuji0v+DVpwJZcOa7hK4NxADc3HQF0xZuXjDGDZQe1ifw0H0Frz0dMIPTn7V8+WOiH428Y7gzIGdQJ3jxEc97L5c8cI/jl8vijkXj1PORPX3j43Md7y937OlDzrvkz78OuPdWx76h8fYLkXe+aHlmv+eWgfH1+cToo5ZhtcV8d/iZKkH0cPzDhotXPS89Fjj2bATgp4uZtz5pqcLWZbvICMCl2gxw+kdeFeH05y0nPm0AWJ2Iox80XB2L6JnzZduVVJv5sHfYUE8m26wAbh8aZ77t+PkvsToWv14Wgx6k/C8QgU3C3mHjlo/YOrizvvIm1CApZWnQQz9cSLrwZ1YVpS5J6FoKNb7yBu7s8hFbd0gWUjlqx/VKHCyU5kuzIppctEE/WtXbqp2PZrMsLQ4WynZcr4RUjma//8askRu02P4GEuZ6oCIMBcAAAAAASUVORK5CYII=",
        "menu_chk_off": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAB7klEQVR42s2UvWsUURTFz30zb3Z2dhY2O1kFM4FgISKk9H8QrK3ETggqWghBBcm8BUEloGCiEhAsxEYLqwX/B3sRC0nhB252zMCyszPzZt61iCurbpFiC39w4RXnnOLdDwIAZiYiYgCIdna8FeeEkyS7AFr4kwSt1gp2i49Fd20tnfbS5HF/69kxW3i3iXDGVFWLmcFENB3zSwxhWQkz3pYmvXPj6sWvzEzEzLT5+PVRgeLdQtAJkx8xqkqPQAIzYQPLko1WO8B+vPfZwDm9fuXcd0FETCbfaAedMIkHPaPLVd+2l6Xvh8apLU2X9P3Qt+1lo8vVJB702kEnJJNvEBHT9vYrPzX5B7fuLo6Gxalb189/wiG4++Dl8UbTeZ+Ns4Enaift4dCTlp81x2mqm2G9H0WRABSUAs8KUAoEKDRD2R99SzUJag6HnrRdV3MJqiDI0iNpd7tdw6x+d/GfL2IGUZcfPn9jk8iJgMp1NQsAYIAAIC8045BMtBOvwJz4T4MIBx2qOZIOa5xoJ16RZZIYbLExLBu6jKJIKHWwDbNKKVAURUI2dMnGMIOtLJM0t4EkANh89OJJ0DlyaT8e9ExZ3Ww41pe87vHf41BzJNXGKY2KaknY1r2FYPFsvNd/un7twuW5Le38zsi8DttPFEpL5lKXvOcAAAAASUVORK5CYII=",
        "knob": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAADjklEQVR42q1VT4sdRRys6u6ZeTOzs+/tuktiEt1cNBCIISB404Mnv4ygH8Rr0I+Qq0dv5i6ICyIqQjSbbDa7edl987+7y8O8rCYbAoJFH4bp6aLm96tfNa/t3cDLICG9eDYkDQApKuriB+dwuAAJ1rqNap5meZJmnF4C49APfbs6ex6Cv3jqNUSLrd2NzYWzyejH4L0UAZAmzfKy3Kzm26vT5fLZ0ZuIrHW7l6/NZkXb1K1vSQEkCUAK3g+d6JxdbO/OivLo8V//lmY3FzvnLG9fvW6sq1crScaQJI0FzVQqgiRijH3fZ9msqub16nTSC8AAIAlw99IVkG1Tm/UpAwBjo36p/pnGFRTWxTdsmxrk7qUr55LtfGtHwnzxVrW5XdcrYwwA0MK3IM3u7WTvM3v5I2YLtU8wnsFmgEiO41CWm1LsuoaEm3pUzbfapjbkxKJxZRfvp3e+sNs3YS0ARMT64bD/TXjwHdIKioZsm7qab019tJuLnaqaF9Wia7vpj+Rbu3hv9vFXptqTbxEGhAFxYLpI3v1UzWE42afNAYUQZ3kRxqHvOwMgmxVhHLk2TKRx6Z0vmS40nIEGtOsVevk+uf25ra4rdFNtwzhmswKAMTRJmnnvSazlbN8y2zc11jAvu4wGYTDZhr36CXwHGhLe+yTNDI2BIYkXXSSiNzu3aA2gi14FDaLMzge0CSCAUiQBM/X4FZgEbwJfVbr2UZQErhkFY+Lyt/P5vDiIIOLyd0UPEBBpJCDKRMVx6J1zEiDR5vHoB9WPYDMovMoCKsb48HsYB0iCc24c+qhoAPRdY5NEmhS5OCyH/a9pE5gE0UMRilCAxLwcf70Xjn+kK6AowSZJ3zXrWfPelxsVpPWg2yye/Kzm0F76kLOKJqVN6VLQjr/cG3+6CzcDBMhaS+Lk+IkU7XxrJ8ZIsppv9X1HEhDdLBzvh4P7ap8qejWPwsP7w/7d8Me3cDOAAKJUblTPnz1t25oEr+3dICnh8pV3XJK1TfPPuIVOoSMTEIqedEgKKAKIMeZF4cf+8cGfJCRNMSpAR4cHkPKijFGSoACbMl0gKeAKpvOJRVKMyosS0tHhASBJL+WRFOvVaV6UZbkRgg8hAhESp03FqbrO2XKjGobu8NGD1wfbxLU6WwLIizKfFTR2CjOS1rokzfK8oOHp8uTpk4PzSFvb9OItMqXl/xD+JELwz5fH/+k6+huLewy4llHsLAAAAABJRU5ErkJggg==",
        "knob_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAADaklEQVR42q2Vy25cRRCG/7+rz23O3Dz2xHZwCGJjhSUSWEJ+AHbskZB4Cp6BDeIByDsAG3awzhIJe5FFwOFqZHwbz5lz6UuxmMTY2I6ExL9qtbr+rq7u+ppbD7dxXSRUX44NSQNANWrUmwsuZXFDqhCx/cEozYokzbicBFzXdm09vzgPwd+MusVovDLtD8dWEudd8F5VAZBMs6Ish4PRZD47Ozs9epWRiJ1ubOV5r15UtW9oCFWoXx7Sh9A0jRUznkzzXnl0+OvV1GQ4Xrt02XztDSO2ms8VxsDDz2msyca0OTTAXRgg0rZNk2XZYDCu5jPV+E9GJFUxXb8PmnpRGbHq5izWku2PZGOHxZSktufh+Af349d6+tQkZb2oi14xXb9/+PsvJFRVRitrqhiNVwfDSVXNjCTwtd3Yyd771G7tMlulSSEZs4msvmUfvo/QxpN9GutcV5ZD1dg0CxIyHK2J2NV7m23TAAI/l42dbPczSga3QAyAAhExILQA7Ou7CCEcPjG2CN4VZVnNZzFGA6AsB2JT7yPUMZ+mb3+C2CG0oAUNQIAgQQGgdZU8+tiu78BVIajYtCwHAAyALO8F52iovrZvfmD66/DtMuyGCChp7PaHoAFicC7LewCMoUnSzHsPjbSFbLyLEEGDu0SjvjUrj0z/AaLzISRpZmgMDJdlhwamYxb3NHqQuNsJGpj0WW4ielUlAXNz51dZXLe7vtIgqipIgga+0vb8jupcOx1Crc3psqdVgagmanRda60FJHazeLxHEbx8r7cpUtI4/znODmBSK+K6Nmo0ANpmIUmiUErqn32lvgEMoHf4BIj4Z1/CV6CVJGmbxYvrr6qL4DsrBpLHs6fd3hcselCFhut8iYiOvaF//p0/+AbJQATBu6q6ACCjlbUYI8nBaKVta0oeT/YQgqy/Q8kQAzQCChI2Y1r4g2+77z+HhgiU/cH56V91Xb1oEZJNU+dFkWWF6xzFhsMn8WSf+cTkEyQlJUH0cfaT23/s9h9DQ1QpekXX1sdHfy7rzUvULjECsl7UFKGrQMP+A1NuANT2NM6eq6+Q9DWi6OVQ/eO3g0sk8Sqzr4ItBAUUsUNcgk0gCSAiLHpl0yz+BTbehP811IZwiVoRSWzig7sVtbcYLVP7H+BPIgR/fnb8n76jvwFNqeEfGlDMDQAAAABJRU5ErkJggg==",
        "ico_system": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABpElEQVR42q1TPWsUURQ9983sZnfzhSKsIWVArUT9AcFaEHsR/DmCdv6MLS0EC3mDhdWWKbQIGjCwm1nn6828ffN5bJIQNbFwc8rLOZdz7z0X+AMkFUnvkrpHUuFfmEwm58JFUeyaZf04s9W+MWZ8Gec3aK19ADg+iR/ZsnkXZzYrG5Ikja1pXfPhxzx+cObmL9sAMAvTF8uqyeqOTPOSYWySMCqeLiLzJrfVYlnWzSxMnl/UnM0scZw/zG1ZZEXFMDJlYly3iPOf0+m0BwCHh9F2XriP1pVuFpn7JIWkUkEQKBFhQ74aDPsj51wDoAdAIJCdnTvbmvT39m6m37+lz5qWqRBvRYRBEKjThXE3zmwWpbYLI9OFkekS47hI8ujoKLlx6rQPACeReZ3lrpvP89sAoACAlbs7Gg0327aliMgVR+pIigjeb66vierz3nmDVaAAQPqDr9Yujed5QpJXcUWEJJ6YomRXyRcAUFpr/9a6HDdN+3lraygk24sq31eeJn0RqQ4O5huDtd7LZVl/Go83Zlprf+Uzrh6ka4nytTzT/77zL8chsOv3xAJlAAAAAElFTkSuQmCC",
        "ico_light": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAB90lEQVR42pVTu07cQBQ94/XCIoUCia+AL2BTEApaqLZLBwQpHfyAm+QLKPIJSJTpE3fbREip3axEg7Jjz3hn/Iq965Ni7Y13QyLlNPO4cx/nzrlAA5IOyR5J0Zy3oln+MYztaWtv1tWbF0GyBwBScpckp9rcNfduG6QLp71Us/RsGpkrIcQCAPIcc2Xyrw6c701GCiFqpbLjOOZeE1T8zhin1yQZxem7ho6zSS/S9rYmKbU96Va74jfVyaWU5hwARqOHXpaVw6wsjzzPcwBAKnMfanvT9QFJQdLxfd9tMz5H9jAtqnFaLJgWc+ZFNQ5Dc9Dafd93X+wJyf7EnwykMo8kKZWtpLLVcm8egyDYJumuOcnYvCf5LVTJJwD4EZnXabGgVLYKdcJQJ5TKVmmxYBRlQwAIdXJB8kMY21MX/4P+XABAXeMtgDck/qDgBkGw/TcKk8lkQLJPcofkK5JbqyZ2GxKG5iAvqnFazLlsZDV+juzhv9TnLLnZG6nMPQB4nudkZXmUZeVwNHpo1GnOpzq53NTA0qjtSU0y0va20fumkJxGZJRxer3ybQcjjrmnVHbcHZhQJxfRLPvy9MSdNtg0Mldqlp6tiWmTTvvXU23uSFJK7q6V3YHbcRQAHCHEguRy0oT4rExh9vcHP5tndROEQogaAH4Bjzvi634YO7wAAAAASUVORK5CYII=",
        "ico_grey": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAB2ElEQVR42q1TzWrUYBQ990uc//RHHSODgsxCCkLpA5TiPEK33XXlC4g7V+7EPoB9hNl03UX5pO8gUywMgjNDYsbM9PsySb4kk+uqUrUUsT3LyznceznnAH+AmQUzW9fMLWYWuAn9fv+XUGvtqjjbUXG2o7V2r+P8tQEARv5sKzbFsU5yvoROco5NcTzyZ1tXub+dDQBeMN9LTF5EcTadhtGBH6ptP1Tb0zA6iOJsmpi88IL53lXN5c/khXozTkwaLdKT8ZgbAKCUaiul2gAwHnMjWqQncWJSL9SbzEzMLEhKafd6vcL/oT81qvaL0beou75ea9g1ekWgZwDA4K9Fyh9nszR+8rQ1jE3x2X3gvJRS2gQAvh89rjftSZrlHx7dd95M59FbMJ4zMAcAAtZA+PJwrfXue6jf1yr3XieLouO6LU8AgKjwhtOsksXl0WSi2lxyF8AFARYBFoALLrk7mai2xeWR06ySqPAGANzs6z9AAECZ0ZleGF6S2O10VgISNASwysCSgSWAVRI07HRWgiWJXb0wXGZ0BgBCSmm7bstLTH5ar9j7g0HgFCkfgnAuiJqCqAnCeZHy4WAQOPWKvZ+Y/NR1W56U0r61jbcP0p1E+U7K9L91/glvgKgjMm4FCgAAAABJRU5ErkJggg==",
        "ico_dark": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABvElEQVR42p2TP2/TQBjG3/ecP7ZLg5CKAs1YCdhoGZi79QOwsvSbdONbMDChTBUzkjMgvkGEGBFUtI4TX+ycz2ff+WHARVUUEsE73t3z6Hl/eo5obQAIAB79z4zH4z/CGymPpNRHrSnvFEdR1CEi+hGnJ6aylzLTP9N0dXybaqv49sH1bPla6XoJALN5ftHeeTvFADhNVyd5YVSmKuRFrW8W5jkA3mUgJpOJYGZY4I3v90JjDIwxRbEsvjEziKjZZsBERInCyHP6C0B7zCwaNNIo9+TwcDADwK3R5gRERKjKp2EY7DdNA+ecC3z/fsfvPGvpbwUo1ngwAOp2BBPsOTNjOp16/7LCPeccMTPCwKdspc8eHex/BNBtWTRERHdXElEUdQ72+Mpa93kwCBiAA8B1bTkMeu/ncnXGzDUzO2bGOg9uOwAp1XG33/3UgMOyLC0Ri36/JzzBZKr6ranMu8cPH3yN45iGw+H1X4ukK5tZAItlgXie2dkitxa/Rxv7PUnVq5aV2Fjlqzh9URj7Ic2KzFigrAGZ60Vh7GWSqJdbq333MyVKjXJdn+a6Pk2UGq2n3VVtb8O5t0n8CwjXTnKW3DLfAAAAAElFTkSuQmCC",
    },
    "light": {
        "card": "iVBORw0KGgoAAAANSUhEUgAABkAAAAPoCAIAAAAJGaXUAAAc1klEQVR42u3dy5LTVhRAUb1sTMP/f2aqUgmNY0u6GUARHpkCe7DWSJY0OsNdR9fzH3++Tj9Ylvl6Wbd1Xdd5mecJAAAAAH6Oc4zjGPtxPJ7HeY4fX9i++73M8+22Xbd11q0AAAAA+PmWeV62+bItt+v22I/7fT/HNxnrm4B12daXtxcrVwAAAAD8evM8v7lsl219/fh87seX+8uXqzfX7f3LVb0CAAAA4Dda5vn9y/XN9b+9q88B67ItL7eLAQEAAABQ8HK7XLbP5WqZpmmZ53dvr+YCAAAAQMe7t58/FlymabrdLo5sBwAAACBlnufb7TJN07Is83VbTQQAAACAmuu2Lsu8XC+r7SsAAAAAguZ5ul7WZVutXwEAAAAQta3rsq72rwAAAACIWtd5HmMYBAAAAABZixEAAAAAUCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJAmYAEAAACQJmABAAAAkCZgAQAAAJC2nGOYAgAAAABN5xjLcQhYAAAAAEQdx1j24zAIAAAAAJr241gez8NHhAAAAAAEjTE9nsdynuOxW8ICAAAAIOexH+c5lmma7vfnsIUFAAAAQMkY435/TtO0TNN0jvHh48NQAAAAAOj48PFxjjF9CljTND338/X+NBcAAAAACl7vz+d+frrevtz957Gf53h5e1nm2YwAAAAA+C3OMV4/Pp9fHdq+ff34uR9//X3ebtt1W2cZCwAAAIBfaIzx2I/7fT+/Pa59++69T4nrvuzXy7qt67rOFrIAAAAA+HnOMY5j7MfxeB7n+T//NPgvTQOv2/JDbWQAAAAASUVORK5CYII=",
        "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACeklEQVR42u3bzW7iWBSF0XuuDcbQTvL+79hRAmXMj+3TA9TpJygKqdcaAqM9+HR1JOLz+1z+Nc/r9b5crvfrbV5zjRIFgN8pS9ao3bbddZtu07Rt/fkqfgI9Trfpuux2uyhrydVqAM8TNUu9XC591xz67eOzNjMj4vt02Q8fmcehr22ziVpLSYsBPCfPua7zspS12fZv36ev92GXmfH5fT6dr/3hY76e3g59lpKZWVw3AJ7kkdyIiFKO49R2wzR+DfuuzstyPt9u0+nt0K/5iLM6Azzx/fzIdOaa+Xbob9PpfL7Ny9KO5/vhr+HQx5puGgB/2Jp56DdracfzpU7TNcrSto1dAF5B2zZRlmm61rVEyTXCVQPgJUREyXUtUdNlA+D1ZGa1AsBrEmgAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKBNACDQAAg0gEADINAA/7NAR4QVAF5NRNRaskTNTHMAvILMLFFrydr3XZZmnhejALyCeV6yNH3f1cN+M/46jdO9unUA/Gk1Ypzu46/TYb+pbdPs99ttPxzHqUY8TtLuHQBP80huRNSI4zht+2G/37ZNE39/jRHxfbrsh4/r+TgcurZpolaVBniWyHWdl+U0Xrv92/n09T7sMrN9PJnfh904HS+3pdQ1ylxyNRjAExNds9TLbYk4vg+7x4M6Pr/PPz+Y5/V6Xy7X+/U2r7lGcZUG+L2yZI3abdtdt+k2Tdv+9/eUfwB2QO6b3c4UQgAAAABJRU5ErkJggg==",
        "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACg0lEQVR42u3azU7bahSG0W9/MXV+MKJUTHr/18bgIFpOjJOY2N5ngIp6A00jnbWG8ewdPIq2HZlZfhnfp/3b2B/G4+m85BIlCgB/UpasUTfrm27b3t227Zfm81F8Bvrl9fBjP67XbZSl5GI1gMuJmqWeTuPDXfvtfvvxW5OZEfH03Dft7frLudvUZnUTtZaSFgO4TJ5zWaZ5Lkud6+bpuf/+2GVmZObzz6E0u3nsu90mS8nMLK4bABfykdyIiFL64bhquzINj193dTxPL6+H92Pf7TZLfsRZnQEu+P/5I9OZS2a327wf+5fXw3ie4umff6e86TaxWq3MBPDXzfPcH7OJc933pyhz06gzwFVomlWUed+f6rRkySXCVQPgKkREyWVasv7+HTQAVyIzqxUArpNAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AACbQIAgQZAoAEEGgCBBvifBToirABwbSKiNjVK1Mw0B8A1yMwStalR77p1ltU0zUYBuAbTNGdZ3XXr+nC/HYa34Xiubh0Af1uNGI7nYXh7uN9GZj7/HEqzm8e+222ylMzMUtQa4DI+khsRUUo/HFdtV6bh8esulmWJiKfnvmlvx8O+27XNahW1luIqDXAZkcsyzXM/jO32bhrfvj92mRmfrwdfXg8/9uN63UZZSi4GA7hgomuWejqND3ftt/vtr2z/9v3G+D7t38b+MB5P5yWXcOcA+MOyZI26Wd902/butm2/NJ+P/gPkFPqVloNXjAAAAABJRU5ErkJggg==",
        "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACY0lEQVR42u3bzVLjOBSAUUmWfxKTDsz7PyMQICaObWkWdDNP0CFVc87KVdrdxVe3ZDs+n6bwx7qWedku83ZdrqXUGAMAf1WtIaXYtd3QN33b5Jy+j/L30/nzermWvu9zG1JqTQ3gZlLT1JhP53no0rjrfge61hpjPL1fxl9P1+U5hTW3KXa9eQHccI+upawp1n5/PL29HA9DrTU+n6aPaR7Gx/P7y9C3X/s2ADf2dat8mZfx8HQ5vz7s+7yu2/S5bOV16FtpBvi5JTqEEIa+Pb+/zvMydDlPl2U/PsS6qDPAPWQ6N6kZH6bLJU2f121bmiaZC8A9aJq0bcv0eU01hLKt0Sd1APchxli2tYaQqqsNgPtTa3WzAXCnBBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgjABBoAAQaQKABEGiA/1mgY4ymAHBvYowphpCaXGs1DoB7UGtNTY4hpP2ua5p224qhANyDbStN0+53XdoP7XT+WLfiqgPgx8UY1q1M54/90Kacm/2uHQ+Pl3mJMcg0wE+lOcZwmZfx8LjftTk3udb6sO9Pby/jr6f303Pf5ZS8OQS4qVrrtpX5uh6O/5zfXo6Hodaav1p8PAzn6VRqLCEvy1q21bwAbiY1uWlyqds8nY6HIYQQY8zfx+Ou69syL+u6bNdlKaVaowH+/u4cUopdG3MKx7HL+b/fU/4Ff/jWs5WUeWAAAAAASUVORK5CYII=",
        "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACaUlEQVR42u3azVLjRhSAUXXrp10GwThkNvP+z0YWhAAjo7JkdXcWJFReYIyrcs5S2t3FV7euFGqtzb+Wdft5XKb5fFqWUmoIDQC/VK1NjGGX0rjv725TGrrPV+Ez0M+v88u0pjTkvJW8mRrAxcS2a9tuWdbDODx823887GqtIYTHp6nfjTGcYrN1fQxDMi+AC+7RtZQthlLa/ePT9OP7WGsNtdY/X95rdzMfX9LQf+zbAFzYx1V5Wc/720PY3n8/3HTLuj2/zWk471IvzQBft0Q3TdOkoX+fXpf1PN6k8MfT27n0oZ7bNhoQwJfLudTQ9/Ec36ZTzuoMcC3aNuZ8fptOMZda8hb8UgdwHUIIJW+51FgdngGuT63VZQPgSgk0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQRgAg0AAINIBAAyDQAP+zQIcQTAHg2oQQYhtDbLtaq3EAXINaa2y7NoZ4P+7ats+5GArANci5tG1/P+7i4W4/z8ctF6cOgC8XQrPlMs/Hw92+S0P3cL+v3c18fElD3zSNawfAl6S5aZplPd+Mh9vtPQ1dKKWEEB6fpn43Tm9/paGL0ZdDgIuqtZZSlnUb7387n6Yf38daa/j8PPj8Or9Ma0pDzlvJm3kBXExsu7btlmU9jMPDt/0/O/V//99Y1u3ncZnm82lZSqnWaIBfvzs3MYZdSuO+v7tNaeg+X/0NcaPpTWTP8WUAAAAASUVORK5CYII=",
        "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACQUlEQVR42u3b227TShSAYa/p+NC0WxUiQrz/0yEUQCGNa48dDxcR9AkIkfb3XVmeu3Xxa8mH+H4cm9+WdSvrZS6XUpZaawPA3xcRXdf23UOXH9qc/tx/vzq/ldNYtpq3rVFngJuptW5bs9V8Gsv5rbwH+tri42nqdy9zWU6nn6XM5gVwS6XMp9PPuSz97uV4mq7VThHxOs7PLx8OX7/UbYuIiDAsgFu6trdu2+Hrl+eXD6/jHBF5XS9v0zJOh6020gzwbzO91frtcIimDl1O47QMu6d1XdUZ4B4ava7rsHsapyVPc0mrV4IAd2Sepu2y5K3GZVmszwD3s0QvyxIRyRd1AHeo1ppMAeA+CTSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAININBGACDQAAg0gEADINAA/7NAR4QpANybiEgpatu2tVbjALgHtda2bVPUPPRd5L6UYigAd6IfhrpG2g3tNJ5zzpZogHtYn3PO03jeDW3K+eFxaD/u9ykajQb4t3VO0Xzc7x+HNueHVGt93vWvxx/7T58jpVqrTAPcPs211khp/+nz6/HH866vtcb343g9Pr+Vednatp/neVk8kga4nbbt+r5flrlv09Njd72Z/xw/PXZdu5V1TamJCHs0wG1EREpNivW/Xdfm999TfgEuJuOP23Pr7gAAAABJRU5ErkJggg==",
        "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACT0lEQVR42u3azW7aWhiGUW/jH8BNFE44zf3fXKUoyUmEAeNth6+DqGlvoATprDVCe/gNHr2ySBFR/HIa534YD8dpOOU/3wH4e1JKq2XTreubVbtsq8/3379e3o5v+1zXzTSHOgNcTERMcwxj2u33d9+a+7v1x3v50eIfT/15sR5z3ve7nEf3AriknMd9vxtzPi/WP576j2qniHh+PRR19/T4eI5IKbkUwFdN6TKlfx8eiumw3XTVmOf/dseIQZ0BvlZK6Rzx8vycUtx0bfm6Oy5X3fs8qzPANTT6fZ6Xq+51d6z6w6lIVRSFPANcgyiK8XQaY67m9yJiMp8BrmdET9OUUir9ow7gGnd0ROkKANdJoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgXYCAIEGQKABBBoAgQb4nwU6peQKANcmpVRWi6Ku64hwDoBrEBF1XVeLorrplvlcTTk7CsBVbOeiaJfLppzLze36NBwWVWVEA1zDfF5U1Wk4bG7XVdtU/9yui7p7enw8R/gkDfCFdS5Tut9ui+nQNlUZEdtNl4d++/0hlWURYUoDXD7NRUQqy+33hzz0200XEekzxy9vx7d9rutmHMdp8kka4HLqumnbdpry3bfm/m798Zj+3Munce6H8XCchlO2owEuI6W0Wjbdur5Ztcu2+nz/CR8t7rtAELkaAAAAAElFTkSuQmCC",
        "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACs0lEQVR42u3asYpVVxTH4bX2OdwLQhicMIVaCILGZpogglYWamNjIeks1FcIhDxBnkIt7FLZ2KiFtdgNpFAQLHQgg6MDOsm9OXevPEXGS/i+R/gXPxabnfsHh1VRES3jzfv++GW8ej2925uqVwDw38uWp7fGC+fGmxfj7KnWKzIiM/Lj58OIyIz7T6dHL2LRZzUtqi9NBnCEjZ7lOJ+35e0rce/6WBURkX/ufx1a/vb78snOxnT4MVuPHhVpL4CjC3RUtKjexmPf39g++PWn2apXG4d8+Gz5ZGcjFnuZvXqqM8ARq8jqmdljsfdkZ+Phs+U4ZHu7u3rwfNUXn1Y9qqQZ4NtlunLVoy8+PXi+eru7GjZ//OWP3WPR/1JngDWQmb2G76r/Mww//Pzl76rVKrxsAKzFIR2Z8fnLNH7Yj6ilOgOsT59rWn7Yz5bhvzPA2smoVvoMsIZ3dEWzAsB6EmgAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKBNACDQAAg0wP8g0JlGAFg7mdEqFBpg7VRkO7kZbZxllDkA1uJ2jmrj7ORmtEvnx2jz9BYNsCaBbhFtfun82G5dHob+NXLMdEQDfOs6Z0WOQ/966/LQzpwY7l4d2vz40EKjAb5tnYcWbX787tXhzImhTau6c212Y/sg5ltVLVt5jwY46jRHZauqFvOtG9sHd67NplXlx8+HEZEZ959Oj17Eos9qWlRf2gvg6ALdZjnO5215+0rcuz5WRUTk/sFhVVREy3jzvj9+Ga9eT+/2puruaICjqXOe3hovnBtvXoyzp1qvyIjM+Bfl1tqDgrkLdQAAAABJRU5ErkJggg==",
        "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACtElEQVR42u3ar46VVxTG4bX293HOyWTahBaCAASChhBUUSSE4BCDKApBUocgIytqkNwCQeDqUFSAwJOgUE0IqUHMGAKtKMMwnD979So6c9I8zyW84peVnZ1VVRUV0TLe7iyfvFy9ejN/935evQKA/162PHdqcuXi5PbV4cLZsVdkRGZk7xURmfHw2cHjF8uD1bFafq0+NxnAITZ6kuN0Nizu3hi3b86qIiJysexDy/u/7T19vbnc/6u1Xj0q0l4AhxfoqGzRexs3vr91ee/Bz5urXm0c8tHz/aevN2P+IbP3nuoMcMgqsvfM7DH/8PT15qPn++OQ+efu4qcH//SevS+rpBngSE/prNbG1ur3+98O3/346x87s+xfujoDrEGiW/Y+fFN9MbQffvn0pWq1Ci8bAOugIjP+/rQYdz9W1FydAdanz7Wc737MluG/M8DayahW+gywhnd0RbMCwHoSaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoE0AINAACDTA/yDQmUYAWDuZ0SoUGmDtVGQ7cyLbOMkocwCsxe0c1cbJmRPZrl2aRps2b9EA66G1iDa9dmna7lyfDvU5csx0RAMc9fmcFTkO9fnO9Wk7f3rc3prl9PgwhEYDHG2dhyFyenx7a3b+9NiWq7q3tXHr8l5MTla11sp7NMBhpzmqtapqMTl56/Leva2N5aqy94qIzHj47ODxi+XB6lgtv1af2wvg8ALdJjlOZ8Pi7o1x++asKiIiq6oqKqJlvN1ZPnm5evVm/u79vLo7GuBw6pznTk2uXJzcvjpcODv2iozIjH8BvLTYdPo9DsgAAAAASUVORK5CYII=",
        "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAClUlEQVR42u3asWpWaRDH4Zn3HJNNxEZtBE2wFhHF9MI2YitILmIvZy8iCLZis5A+oohYS1SwWJNVQr6YeM47exWbfCzPcwlT/PgXk4c/FlVRES3j47d49aG9/5xfDntVBQD/vcy8ebXdvVWP7/Tb16NXZERm5MH3RWRkxM5evngz/qqxT3PNZ04GcH6NHlbaOFzK6emDaXurKiIq8u9/jlvmn3/F7qe1s6OfGT0qKtO9AM4v0FWRUdFWrvz2aOPkj9+jV7Wh5fO92P20Ni8WWb0i1RngnFVmRWb1ebHY/bT2fC+Glm3/oHZet+n4tE+GM8AFZ7pPMR2f7rxu+wfVXr5r1Varz+oMsBRTus/VVl++a+3tfq9pDi8bAMsS6ahpfrvfx69HLeoszGeA5RnR89nXo9ayunMALJus3ipsZ4Dl29GRzRUAlpNAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAC7QQAAg2AQAP8DwKdUa4AsGwyqlUa0QBLp7K1G1d6G1ay7GiA5djOVW1YuXGlt/ubLcch0k0AlqTQkeNwf7O1J/d69tNsgxENsAzzOduQ/fTJvd42r+X2wz5eXm1jaDTAxda5jTFeXt1+2DevZZt7PduKRxsnw/p6ZcsomQa4gOEcVdmG9fVHGyfPtmLulQffF5GRETt7+eLN+KvGPs01n7kXwPkFelhp43App6cPpu2tqoioyMMfi6qoiJbx8Vu8+tDef84vh73saIDzqXPmzavt7q16fKffvh69IiMy41/yTOmjl0F4FwAAAABJRU5ErkJggg==",
        "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAClklEQVR42u3YMWqVaRTH4XPe77s3Q2SwUSwsROMCtFAE06cZEGtBsopZxKwiCNYiTJM+gmihC/AqFhaijQwGc+/3vWdWMclleJ4lnOLHn5NVVRUV0TI+fO0v3/d3n+Lz96mqAoD/XmbeuDLevRmP7rTb11qvyIjMyN4rMjLi6GR+/rrWfezTXPPayQDOr9HDso3Dsk1PHuTh/lARUZHT3FvmX39vjleL9T+/MnpUVKZ7AZxfoKsio6Itf//tYG/z5x+LXtWGls9OpuPVop+eZvWKVGeAc1aZFZnV++np8Wrx7GQaWraP3/rRq3n6eTZPhjPABWd6nmL6eXb0av74rbcXb3tvO9VndQbYiind5952Xrzt45vVpqaMitBngK2IdNQ0v1ltxi8/Mmod5jPA9ozoef3lR7as7hwA2yart/LaANjCHR3ZXAFgOwk0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQTgAg0AAINMD/INAZ5QoA2yajWqURDbB1Klu7frnasMyyowG2YztXtWF5/XK1+3uLHIdINwHYkkJHjsP9vUV7fK+1fpZtMKIBtmE+ZxtaP3t8r7VbV9vhw2G8tDOModEAF1vnYYzx0s7hw+HW1dbmXk/3x4O9TdvdrWwZJdMAFzCcoypb29092Ns83R/nXtl7RUZGHJ3Mz1/Xuo99mmteuxfA+QV6WLZxWLbpyYM83B8qIiqyqqqiIlrGh6/95fv+7lN8/j6VHQ1wPnXOvHFlvHszHt1pt6+1XpERmfEvntXsctsqHdoAAAAASUVORK5CYII=",
        "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACtUlEQVR42u3asWoUWBTH4XPuzDiJugqKYhHRQkghtoqVha0YwcZWFpWFfYYt9i1UFp9AMOILWGpvIVgYtJBIglGcZDKTe/YpNg7L9z3Cv/hxuNzc3plURVW0Fu83Zs9f7759t/fxy7R6BQD/vWx58dz46uWluzeWVy+Meo/MyIzc+jaJiMx4vP792avd6XxUfVp9ZjKAQ2z0KNt4PJzdv7X8aO1EVUREbm7/HLT8+5/t9TdHD/a+tuwVUZX2Aji8QGdlRK82WDqzdm3y1++nDnq14SCfvtxZf3O0zb5m9l6pzgCHrCp7ZWZvs6/rb44+fbkzHGT78Gn/yYufNdua9y7NAL820/Pea7b15MXPD5/2B7+t/vluYxh9T50BFkBm9GrHet8fxMofPya9+kGEQAMsSqR3fsyGnzd7hDoDLIqKrIPZ581smf47AyzgEV2t9BlgAe/oimYFgMUk0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQJsAQKABEGiA/0GgM40AsHAyo1UpNMDCqcq2cra1wSijzAGwELdzVBuMVs62dv3KcuTYQwfAogQ6I3J8/cpyu3fz+CD2og0zHdEAv7zOFW04iL17N4+3S+ePPLxzLEenh61pNMCvrfOwtRydfnjn2KXzR9r8oB7cPrl2bdJHZ6pay5JpgMNPc8uqan10Zu3a5MHtk/ODyq1vk4jIjMfr35+92p3OR9Wn1Wf2Aji8QLdRtvF4OLt/a/nR2omqiIjc3plURVW0Fu83Zs9f7759t/fxy7S6OxrgcOqcF8+Nr15euntjefXCqPfIjMz4F7sv5oa3WTB1AAAAAElFTkSuQmCC",
        "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACs0lEQVR42u3aMWvVdxTH4XN+/3tzA7GiBhFqUXQJODi4Stwc7CgYwcU5iAQ69SV0KogU34FDBMcujsE3kEGcYpE6BNFS0XKTm/s7fRVNLuV5XsIZPnyHk1VVFVXRWrx5d/D81dfXu9/2PkyrVwDw38uWVy8u37y+8uD2qWtXJr1HZmRG9l4RkRlPtj8/e/llOhtXP6g+czKAY2z0ONtkeTzbvHt6a+NcVUREzo760PLn3/a3d5bm049D9h5Rle4FcHyBzmoR82rD8vmN9cNfHl2Y92qjIZ+++LS9s9RmHzP7vFKdAY5ZVc4rM3ubfdzeWXr64tNoyHz7x/THn/7sVb0fSTPAyU/pNmqZv//6w/Dd2qPdvSH7tKszwAIkukXvbaX3g6G+3/zyz7z6PEKgARZkR8dffx+O3u/PI0qdARZERdZ89n4/W6Z/Z4AFHNHVSp8BFnBHVzRXAFhMAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCLQTAAg0AAIN8D8IdKYjACyczGhVCg2wcKqyXbowtGGcUc4BsBDbOaoN40sXhnbrxkrkpJnRAIuhZURObt1YaQ/vnB1iGm2UaUQDnPR8zoo2GmL68M7ZtnZ5snX/TIxXR61pNMDJ1nnUWoxXt+6fWbs8aUfzenxvdWP9sI/PV7UhS6YBjj/NQ1ZV6+PzG+uHj++tHs0re6+IyIwn25+fvfwynY2rH1SfuRfA8QW6jbNNlsezzbuntzbOVUVEZFVVRVW0Fm/eHTx/9fX17re9D9PqdjTA8dQ5r15cvnl95cHtU9euTHqPzMiMfwEfvt2zndQt4AAAAABJRU5ErkJggg==",
        "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAxklEQVR42u3UQQ0AAAjEMMC/58MGIa2EPdZJCoB7RgIAgwbAoAEMGgCDBjBoAAwaAIMGMGgADBrAoAEwaAAMGsCgATBoAIMGwKABDBoAgwbAoAEMGgCDBjBoAAwaAIMGMGgADBrAoAEwaACDBsCgATBoAIMGwKABDBoAgwbAoAEMGgCDBjBoAAwawKABMGgADBrAoAEwaACDBsCgATBoAIMGwKABDBoAgwbAoAEMGgCDBjBoAAwawKABMGgADBrAoAEwaIDvFj32A310612HAAAAAElFTkSuQmCC",
        "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACPElEQVR42u3azW7jRhCF0a5Wi6L1MwMj4/j9Hy8JgkFGskBSJCuLQey8QGQhOGcltHa1+HAhKDKz/OM2r9OyjtMyTfO/3wH470RE17Vdt+k2ddvq+/vHp7dhPg9zlrZmqDPA3WTmmpGlnYf5bZg/wr2ua0T8dRlPx93vf76t6/oz504GcM9Gl1Jqrb/+cjhfxq/HXWZGZl6u037f/fbHOaUZ4FMzHaW8vpyu1+m47+J2W77/GDLKPC/qDPDpjW5tE1mev/T1Ot6eDnt1BngEETHPy9Nhfx1vbRjnukgzwAMZxmmd57ZmWabJfAZ4nBF9m6aIqJmrcwA8msy1lmI7Azzikq5uAPCYBBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgnABBoAAQa4H8R6HQFgMeTNcKIBng4EbXWKNuuy7SjAR5jOWduu65Gaf2u1dZN4+goAA+i33XrJuN2W77/GDLKPC8R4S4AnzufW9tElucvfW2tPvXt2/M+SvFDB8Dn1jlK+fa8f+pba7Vm5nHfnS/j68up1pqZMg1w/zRnZq319eV0vozHfZeZ8Z7jt2Ee57XbdsM43abJvQDuZtt1/a6bbtOu1UPffj62968PfevmdVrmGhkRdjTAfUREjYwyn/q2bR9/ff4bVg/YGjjtYjAAAAAASUVORK5CYII=",
        "entry_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACP0lEQVR42u3aMW8bRxCA0Z3lHU8URZiGAFfp8v9/UroUgRHbcnjk6XjHnRR2kCplKBXvlVtO8WGxO5GZpZRSynprL6f5PC2n8yUzo0QB4P+XJSPisH/c7/rjYeg29cd5/Aj0eJk/f3vt+23mGtki1Bngjo3OzKgR3bJcP318eHocSildKeU8Xb+OrdvU/VC2/UNUdQa4e6NbXpd1bPXr2CKu+902lvX22+9fdsPD8TBsam3/vHgAcGc14tbay2me5tdff3mOP/7863rr9kPZbvtUZ4A3FRHX63Key3az1u+nqeQ6DOoM8PYycxj6kuv301SXNUs2QwF4T51uy5o1M+1sALwrEZGZ1SAA3ieBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEE2ggABBoAgQYQaAAEGkCgARBoAP4z0BGRmQYB8H5kZkTUvosS7tEA70nUvov64bAr0c3zEhFmAvDGZY6Y56VE9+Gwq8/H/WUax2ltrVWNBng7NaK1Nk7rZRqfj/vIzPN0/XK6lbY+7bpt30WVaYB7y5bXZR2ntdTu+bDZ77Y/fwjHy/z522vfbzPXyOa5A+Cudc7MqBHdslw/fXx4ehxKKf+ucKy39nKaz9NyOl8yM4pGA9ylziUj4rB/3O/642HoNj8XN/4GMxHV3iWqftMAAAAASUVORK5CYII=",
        "entry_f": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC+ElEQVR42u3aO2vWSRTA4Zl5b2ZNEBstTJAI3jtRgmBlYWmxaGm6fAAtBO1V1kJ702mplYWFhZUgQbHzDgZJLLQJkmDyXv5ztgj7EUwC+zwf4RQ/DmcmR0SNVHJaWa3zzwdPF0ZfljdqrTnlBMCfFylKKYcnd12cac9d6O6dKJtZzk2NktOrD4Or8/3VQe/U9PDkVG0VEwPYOk1N75bK28XORLd/f6539ni3RsoRsfBpeOlunDk0vH2lHJlsl2J3Bthqtcbn5dHNR/X1186T63nmaCevrDXnb/ya3t97eK3d65a19UgpRUo5pTAwgD8s/5fclNL4WO4P6uy90eKP/os7e9oPnq1v1N23Zptet6z+jnbLuAC2x+rvmPir3JrNf/+z+8Gz9fL4Zf/09PDYgc7aujoDbKd2K62tx7EDndPTw8cv++Xbz3piqonsoAGw/SKlyOnEVPPtZy05RbuVs3dBgJ0h59Ru5ZyiRKSwPAPsqD06UkTy4RlghxJoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgjQBAoAEQaACBBkCgAf5ngc455WwOADvIZplLpDxqIsJAAHaEiDRqIlIuB/eV90utHMkaDbD9u3NKOdL7pdbBfaVcPtd7s9j5+H04PpZHjeEAbJtRk8bH8sfvwzeLncvnenllrTl/49f0/t7Da+1et6ytR0opUsopOXsAbMHKvJnclNL4WO4P6uy90eKP/os7e3JELHwaXrobZw4Nb18pRybbpbh2AGy1WuPz8ujmo/r6a+fJ9TxztJObGiWnVx8GV+f7q4Peqenhyana8vsOYAs1Nb1bKm8XOxPd/v253tnj3RopR0SNVHJaWa3zzwdPF0ZfljdqrdmrIcCWiBSllMOTuy7OtOcudPdOlM0s/wt0QQRqIx4J6wAAAABJRU5ErkJggg==",
        "pill": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAADMklEQVR42u3cwY7aOhSA4XMcm8SGdKa67/+K7dCAncRxzl2AWnXU3S0XFv8nRSgS2Xjx68g46Ldzlt/ZbrVZXuqy1LZb2zZVFQDA32Nmnfed074PqQ+hU3WfS+s/3ee5lrn5EA7hkIagZsQZAB7TaDHVrWlZ96mucejSEP4c6Nb2S6mhP46nehq6mHrH+gHAg+0iJS+X2W0WzpfrKYauu9dXb1sc+24fl+V4Goeuvo/xXvf7BQB4DJWfmxQfU5lbuF6m91PvnIqINzNV/T6VcXwb+5ZiNLk/oCLC/gYAPJ6JvI8xl0Vl/D6d/3lLZuZU9ZrXeHwbuppib0aTAeD/n6TFTFLsh67G49s1r6rqdrMfefGyvo3RTPhJEACe02gVM3kbo5f1R152Mz/PNcU0xu7ecADAEwdpkTF2ZUnzXF0uawguxZ4+A8AL9FlS7ENwuaxu3fbgOKsBAC8kOFu33amq3g7UUWkAeLZbilVMVd22bawIALyabdsc/7MBAC9IVXmdGwBeFIEGAAINACDQAECgAQAEGgAINACAQAMACDQAEGgAAIEGAAINACDQAAACDQAEGgBAoAGAQAMACDQAEGgAAIEGABBoACDQAAACDQAEGgBAoAEABBoACDQAgEADAIEGABBoACDQAAACDQAg0ABAoAEABBoACDQAgEADAAg0ABBoAMB/DLSZsQoA8GrMzHnvWQgAeDXee2dmJioiqiwIADzZLcUmambu4F3daTMAvJC668E7l+Kh1j2XRUTYjQaAJ7pFOJel1j3FgxuGkEueShMKDQAvUOiptFzyMATnVL+kfpPDeSqqwpkOAHhOnE1U5TyVTQ5fUu9UnZkd06Fcz3MLuSyqjNEA8ITRWVVyWeYWyvV8TAcz86oqIl/H+HGZTMZ1K+9j/DVrU2sAeBwVvX/Kx1TmFq6X6esYRURV9ds5377W2n4pNfRHr/U0dDH1vGUIAI+2i5S8XOa2WajL9RRD193r+yvQN3muZW4+hOCd70zNOB8NAI9gJqa6Na3bvtUahy4N4bfx+lOgRcR2q83yUpeltt3atimRBoC/XGfrvO+c9n1IfQidqvtc2n8B5DZK7UxFCcoAAAAASUVORK5CYII=",
        "tab_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAyklEQVR42u3UsQ0AMAjAsNL/b0ViYeYNhOwTMiSy+gGwz5cAwKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGMGgADBoAgwYwaAAMGsCgATBoAIMGwKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGMGgADBrAoAEwaAAMGsCgATBoAIMGwKABMGgAgwbAoAEMGgCDBjBoAAwaAIMGMGgADBrAoAEwaAAMGsCgATBoAIMGwKABMGgAgwbAoAEMGgCDBjBoAAwaAIMGMGgADBrgugHw5wNV2IZSkgAAAABJRU5ErkJggg==",
        "tab_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACWklEQVR42u3bzW7bVhCG4ZkhqaiwC1j3f4cFGjWInMr8OdOF06A3EEconmd9Vt/iBUEe5ucv3yKiuzMzIkZndxzj2LajuwOAnykzl2WaasqMyv5vkOvHiTF63fsYUdPSUeoM8AG6u6NqWo4R695jfK9zROSff71m5n6Mjul8Pl+v1/de/zgBwE9vdHdEXC6X+/2eccxTdXdFxOjYj5im+Xq9VlVVqTPAh8nM9/Zer9dpmvcjRkdEVGa+3ben56fb7WtVWQrgV6mq2+3r0/PT233LzPzj861jvt//9tQM8Ai6+3z+LWOvfR/zPFsE4HHM87zvo8YY67qaA+BxrOs6xqiO3LbV+w2AB5GZ27Z2pPvOAI/o+zU7AB6QQAMINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAm0CAIEGQKAB/geBzkwrADyazKyMXpZTd5sD4BF097KcMrqq6nQ6WQTgcZxOp6qqea59380B8Dj2fZ/nqnmqfX17ubyMMYwC8GuNMV4uL/v6Nk9V3f3pvLzeXp+ff9dogF9b5+fn319vr5/OS3dXRFTGPMVx7JfLZYwxxvDNEODDdPd7ey+Xy3Hs8xSVERH5+cu3f8vd+4jMmudl3dZtXa0G8AGW0+m0nPZ96x5zRdX328/zj35X5alidIxjyxiZ6Tka4GfLzIwxjm2qqMz3IL//ofIPYw319hQYKBkAAAAASUVORK5CYII=",
        "tab_s": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC1klEQVR42u3bvWqVWRTH4bX2e85JxiRkEsUmQqogYaazkIhXYCdWTjN4DQNiY2UjA7mIacbK1isQxcJyCJIqYBonHx6cZJLzsfcUNt6AyWF4nkv4Fz8W++XNo+FpRExr60pGxJud9up97O5P9j6NW2sBwPeUmevX+xtrvXu34s5mfhvkPBqe1hYl42BYn7+sr3ciS69Nx62ODAdwEY0ug+z6rU7ubsaTB+Xacvma5fz7+KQr+dfe9PEf7fh0vo6OM6JltpZWA7iQI7play2iDFZWrpz9/mv+tN5Na8uDzyef/4lftsfD00FMv9RWjAVwKUrW6JaWr4z+/K3/42KUkvnsxdnwfEGdAS5XbSWmX4bnC89enJXM8u7D5O1uP86P1RlgJhp9fvx2t//uw6Rb+Pnx3uFcxMijM8AsyBLZ/fDv2bi3u19bHUW1CcBMaDUiR7v7tffxsEWMIpzPALMR6MiYjj4eZonwNwrALIbah0GAGSXQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINIBAmwBAoAEQaID/RaDTCgCzJ8uNq5ndIKMZA2Amwhwtu8GNq1k21kqWQXrqAJiVyzmyDDbWSrm/1bU6jmoTgNlQo9Xx/a2u3L7Z29oYx9xKSZEGuGQla8ytbG2Mb9/sldra04fzy3Mn0S1pNMAl17lbWp47efpwvrZWWovVpdx+1K0uTrK/klFL1EzfDAEuSGYrUTNq9ldWFyfbj7rVpWwt8mh4WluUjINhff6yvt6JLL02Hbc6shrARQS6DLLrtzq5uxlPHpRry+VrlvNoeBoR09q6khHxZqe9eh+7+5O9T+PW3NEA3/t8zvXr/Y213r1bcWczvw3yf0b08nxkB68cAAAAAElFTkSuQmCC",
        "chk_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAA70lEQVR42s1UTU/DUAyzk76qIMTYTjsM/v/f2qSNAxNQaYLR1yTcJlX0g4kesN7lXezYkcOIAAAgAh6Byx8AQACkkCTGUQBoWzvW568mtxZmBnSoVLVQVmVa3Vcp6SBRa7491JvHlTUxIiiJu8Pr03qRin4u7p7flssHRnYLsDvNxV5AlJrS8aXerBf9SqePxnITAZAAwR8PBOkWlu3z3Jh5P5HIVIzd6If8i7vjCgyqyvRiOxhciGAm/EOibiX+ELaIzBO2e1zFMjRScXdbaioZOXyyInpTlar9Dphb2+7ff1Pa/XhpI2KWM8K5Dts3CNaGHRRMpsgAAAAASUVORK5CYII=",
        "chk_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAA60lEQVR42s2UzU7DMBCEZ9cOTtpApR5oDxXv/1ogIQ78NQLqJLU9HJBQpcYpkXJgDz7Y1uy3o90VkgAAkCBJ4PcGgIjIzykYDwsghPjatL4/hpBiiuDJu8CosVYrV6yvy6IwOSE5hnj/uL/drFvfETxPTEAgrnTPL29321Vhh7Xk4el9Ud+E9hDJEXKjUi7rj6bZbVbDpX0eemO+5JINMbHzrfd9jMkYPf+gl208qZJADltTSpgQ2ayTiJAHgmKm+IdCHG2fCWar6jxmTyESySPZenHlquVfRsRVZdV3g20969CSnGeNzLXYvgGJaYsAmc5o6QAAAABJRU5ErkJggg==",
        "chk_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACL0lEQVR42q2UO2hUURCG/znn3rvZV3ajJilsxNYYtJZIRJtgJwELa+OjlER8gLWNoGilwQdaiFgKPlB8IlhFg6i1ViuRbPZuvLv33jO/hQnZxb2ikGHKw3fmn39mREkBALRitBOIkCRWQ0RIyfnoCwCAhAh6hifA97peedB+8ymNWo5U1TWQMSJi8n12bJt/fL8/XLVZLKktuoPnl2rLAy5uoKOW7ldigv7hQuPe6dJgxQA9WDbdOj33tSjJDzoHdCcd4Iw4qvP4M3QbGuHy3h2BAuYPkHk6FzNeSp0QQnYlIKSEESCSKJgsvZiPm5Fa6VG6aadghiIlPIvx0aAVUwCS7YSp663eCLS3Cxb1ZT20J39npjI1UQgjGoGYTNfMqvsQQGRFvGdRb3L3SHBysrjY5NvPse+BQManAGBWbUHiEMWMYlqDVoyhqrlwuOx7OHsrfPclKeYky9I1kAAkfIuLU+UjE4VaXZ3y8rH+LcP2+pPo/uvWUNWkir+HB8AYhBHHtwcHdvUBqNV180YzNuK/+picu90cKJvUZbamo9lCpyjl5fl8fOpGCODS0fLMZHGhodPXGr6VLoTJBhEGgCrKBZl9FJ252fzdshNXw28Lms9BO0RRM4ffy3mIUyGpisGKmX0ctRICePY+rhalc2pEJOeLZzNA+3YGDz/kbbroHJTY1I+7LyMAlYKockUX4Rs4vzI+2izljSOs/MPSWgMATv9vaYXk+pyR9TpsvwAZkkYDtiW7ggAAAABJRU5ErkJggg==",
        "rad_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABRklEQVR42r2UuU4DQRBEq3ovW2B8A4KE//8oIoTA9q5tbIT36iJYAoQYNgBRyWg0raeu6YOSAEgAQKJT6wIQ2cf9y+u3irujCyqrZnsoy7JuXABiY5Yl01GWpTH6xC4jAE/5sao1n4/gIARAIAx5fkgTXs/Pe0DuTvL+oVgsZmiryExQRydJsHVHlOab4u52yrA9Snpc70fjMZtaoSDALTm87G8vxyGQncrmVLl5q3DaAkxNVetUNUHQc3GcTyeQ93wBdLmcrLevP2RUyxv1FUWCvH17q9y/jzWAXY36QCJIwBUE/Y0MkMD+fiMFCbBAB9ggS2gx+0GgRcNhahYAXc3O8+0O7PEocLXeLadnQWuDLB6k5hbxp9rDGacJB+GhM0k3y/F6VbglkozdGAgQCSMluSX5prhZXvzL0OpTX/zBGvn9YnsHT+zCHdPZ2nUAAAAASUVORK5CYII=",
        "rad_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABVElEQVR42r2US0/DMBCEZx3XbtomfYiCyon//6c4IYSANE2fdh0Ph0CFqqY5UDEXa+X1p7XXs0ISAAkAImgUIwEo9R2f7V6UbpYmyflQbpxzta8DAJNoa5PJyFqj0SX5rgh4+9w6X+d5HoInIwARpbWpqsqa5GE2vF6RxBhF5PmlyCczv9+IgERDF5EmNOmoKounx6m0w4Tk63vVH+aH3Rpoy6NNs8N29Xg/bgOpgwu7Qzi6fTsFgBzdbu/pfGgFvRebLMtiXV9/S8Y4nYw/lttW0M4dQ/DsagqBEPze+eZnXACRAGNnd0mCMUZEtoBwIykRQLpxIgJRSjUHLoEGtqe1kU4QoLVJrTn55hw0n43W67VKkg6QUstydTcdtl6tb/Wgr3s2Ba60jj07SI1cMZ0iuZjn5bIwaXZyL8kflwCASbNVWSzm+b+Ylr/+xS3GyJ8H2xeq0clUlmo+/QAAAABJRU5ErkJggg==",
        "rad_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACO0lEQVR42rWUvU9UURDFz8y9b3m764JABTE0ywbRRpGYSDR+/QEUxkpiTQWF0dbEEio6YkmwUit7PxpMDAIVGJdtUFFDAM2DfW/33TtjsVgYn1Tr1JPfvefMnCFVBaAKURgGABFEMQCU8mAGAC9gAhGOKVJV1aOm6rZffJW+r7ndHw5A70l7oWwnrgeVftN67BgWiSgI3mPmef3JGxHkxccQDwBs2OQZ8Z2r/OBWwRjg3yxyXgCamP259qnTJ7tMChx1qwKAKJmw9/xAtHCvxEyEbBYbptlnB2ufu9DcISiIRCmKEcUQJRARFM2d1a3OmaeHTBDN/hFXt93CyxTNfVEipnqiohgbDsaGA1HUEyUmUUK6t/haal+94WyWMUP3q986SBIQxQ0dOmUfT3VOjRdvXwkvnw1Wa+77vgSWoALblTTim+dyAvBf6vjtRqqSiEIE1mBusjQyGHgP7zEyGMxNlqyBCAhQid99SJOm8m/7/gDtHah6x0SHDR2tBGcGrBMYA2PgBGcG7GglOGwoCCpuvy5JU7PNRpuKe04QGSuqxQ5arqbrW84yWtIsY33LLVfTYgdBQWy7CxzmSLPM5kvDAXHIBGY4j+n5aGUzbUlb2Uyn5yPnwQwFiPMXTwdhjiRrlejjl3T8UaQKEUdE9URzAY2ULYCVmmumWghJVZkNkX3xsFjuM6JZU6v027s3AuS6mVRFCyExYWkjXdpImVAISUWZFEHPxDUu95lWgP9jRNoX2radkXYdtl+9LVsCXyWMBAAAAABJRU5ErkJggg==",
        "chk_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAA50lEQVR42s2UMU/DUAyE7+yXgIpAFSDY4P//JybUbm0gEgSUxDZTQZHeaxU1Azd6+Hy2dWbTdjjIA4gI/IkASCFOKgFw84/v0dzdwtyACUpFRZlEVhdJkxRB7tG0X0/P99bHkYZScbPZr68vVfMsvrzuHh/uGINbgFM3v+MFRKlVtd3ub9ervKN+GG3oVQnysJUMyy0AG83cXSRjSrLVgggw8q0g7o45pOISSWIJCRbSPwRNI3EGaM75caTnrPMHECzQUl0lrWrGEH4yIppUSxNw9/bZvHcLhLZpu2XeCABRubmqz3xsPzYcebfn/Y4IAAAAAElFTkSuQmCC",
        "chk_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAA70lEQVR42s2UzU7DMBCEZ9Zuk7SNSCQO8P6vxYljaSLl0Pw08S4HBELCCQFy4Dva0sysd72smxbvmMEAM/s4IUmAxLd4ABr02k+TaggaNMA+3RNOnHPinRz23nmZFVK1uukeHu/7bjDYV28DCCZpcj5XRZ46F9fi0/OlKMuxb9VsIbmQ2elUvVTl3SGe6DZOQ3cl315jFjUbun6cgqqKSNRJsBYDaIj7iapiC4RrertGCBvxD4VscXx+IBQdit8lWt9+AkbEK5D9zifZkYAtImSSpTvv5irwRZ7Vl3r9p51NWzftNmsEgDjJj/s/LrZXWkyV2Cm6PdIAAAAASUVORK5CYII=",
        "chk_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACT0lEQVR42q2Uu2tUURDGvzn3sa/sQ+PGwsZCECSmFoIhgoUpbCSdnWKijYIYEQX/A0FJp/GFFhb+AT7xhUI6iU9SiWIRWOPefeRu7r1nPgsTsyF3rTJMdw6/M983c0Z+BUsCAFiOsRyLCEliNUSElIzHjAcAJESQGq4AtYAzT+3sPMNlC6rqGsgYgZhcxtm32xw7KNWy6cWS+e/t49OdWrjVRg101bL+lhi/VM0GN097/SUBUliO7pr68LMoUY1qgfVJC1gjlmpdtlva32i1RwZdBcwGkHk5lzAKEjWEkOsSEFKaISASqzAO3n627Y46klK6iaywhyIlXAejQ34nogAkowSJTXfbCDS9Cw7qbT16IHd/qjwxlm+GNAIxPbtmyJUTAURWxLsO6i2ODPrnxwu/W3z3JfJcEGD6owBgVtuC2CKMGEZ0DDoRBirmyomi5+LS3ebs17iQkV4tXQMJQMJzcHWiODmWX6irVU6fKu3c7tx6Ej580xmomETx/3ABGINmyNG9/pHhLICFuu7oN/sHvdcf48v3WluKJrE9rekyW2gVfTl5MRdduN0EcO1kcWq8UGvouRsNz5FuhJjeIMIAUEUxLzOPwot3Wn8tO3u9+aOmuQy0SxS15/C7vsPYCklVVMtm5nHYiQng+fuoUpDEdv8T8V24DoEUne7okPvsU58TL1oVJbaV8OBVCKCcF1Wu6CI8Q+uVh/fUC1ljCWcDyj1z2J/71qiFA4gaIC1R6QMAq/9mAzBi/VI1G0we8kmkGiWLwdLmrJHNWmx/AE0HSrNJh01DAAAAAElFTkSuQmCC",
        "rad_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABUUlEQVR42q1U2U7DMBCcWTtUtOpFA6X//3GoNNBLLQqJd3iwAAk1jYQ6L7bl0XgPz/J9fwYgAQCJDBcA2Pfxz+1FxLxkUtumc51ScncBMGMINhyEGAP6EH92h1MNhrKcwkEIgEAYqrcj6noyGvQISSK52Z6elyXSJ9pWkEsASNI5Hw8Q7tbrajEbsjs9I7k9nFer0rwh6VIWASjBJZLmzXJZbg8fVyKypkmCmSd1kwSYWrPQtKlTaH+qy4cZ5NdLQOjpcXY81Z1CbUryVn1NkSBPTZPkl7lmtNyjPiExV78rItwI5nKBvTySgiR1vWwxBFpkvxBooSgC7TLXpqNB9b4De3IU+LrZjbv/txVFINwt8Frv4Yzuqeg2nUmaT4YvL5VbIcmYbSBAJIyU5Fas19V8cn8t9zxGfk27GF8wrVKvaX+FbjNG8uiKMUxi+N9g+wJ++b/cV4xt0gAAAABJRU5ErkJggg==",
        "rad_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABUUlEQVR42q2UUW+CQBCEZ+8OCCpgU/3/P1CtCkXk7pbpA8b2QSBpnJfLJpMve7uZla/rDQAJACIYNV++lBuf0RSjdl5VGVUBOGutlTy1zlks6QEi0LSekKqsYvTkAEDEOJde61p6LVbpfEeGJIDjud2UVZaY/v4dg48hxBBi8P39O0vMpqxOl3Z0ToJE5FJ3+/3Od82fcYiIPEvfNZ+73aXu5kAhqA4IfQfMtC6hv1FsjDoJatq+LItBdX6WHIaPbdW0/STIq8boubQUAjH6qMqBEzOCgMPidkmCAylTVoM3yRCELONEBGJEOGU1qbXOpbIIApxLnbViXntNsc7qujF2IQRizPlyLdbZ5NeSxFqDJMuBmdUxyVZCnQmdIbkt88PhmObFM70kx0CMZZoXp+NxW+ZzLT/OyG9oyxehBRdD+wCNescZIQA4Zwtn/3fYfgBAOMtYHcH1HQAAAABJRU5ErkJggg==",
        "rad_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACXklEQVR42q2U3UpUcRTF19r/c+bDyWwMUTBMTClNCcwgNN8g6SLsrnuD1IugxwjEBOkBuki6sldQgsyIRAk/KCFSBmeUaWbOzDln7y4sIRq7yXW9Wezf/ljMH5UBmEENTgBAFT8CAjiXMhEAiBVCkPiHvGMXEo7Y2dOFJfv4VfNHCqC5SW5clvERdrXJSdlp4sFhGUQcY/ZN9PotFWmNK9AYAMSJSwsq92/b5F3POeB0L+YKJYCP5oK17xfi4EBowK9qMwBQo0tdHGg/nJtIipCo7yVO+HyxuraXRS1HGEg1FisoVqBGkIShlvv0LTu7WBNCrX5HsrMXv1oyqxXUSGE5MDUM9/rDvb4ayoFRqEYL8wvL8mVfndT3cv61p9u5NDQgWana1Uvei6nzU/cy46OpO9f9D9vRfkF9jzCl11StVkb7PQXkLzp5txmbBmZQhecwM9E42O3HMeIYg93+zESj56AKAqaV91tarZn8Ht8fRoUSLI6ELFVtqMfv6/AihXNwDpGir8Mb6vFLVQNhGh1VLAhPGTbOSJLNgM5Ts0ySK5vh+m7kCY7RPMH6brSyGWaShIHiNaWZ8utwAZBbPY6SIiGCKMb0fHF1KzxGW90Kp+eLUQwRGEBJ3+yWZIJa75S48rn48FmoBtOIZDmwhM/BKx6A1e2oFlpDimZGcaT38onrbBW1elvranMPRshEVmim1pCiEMsb4fJGKERDiqYmNPrN48Pa2SrHD1wHLVZ7PJbsbysg0WIgzITWmEZjGkKDmYFItAy0FybHEnV7OeunzR+VT/Lhv2LkrILtJ83jWX60JhkIAAAAAElFTkSuQmCC",
        "popup": "iVBORw0KGgoAAAANSUhEUgAAAlgAAAJYCAIAAAAxBA+LAAAJRklEQVR42u3cQW7bSBBA0aomRUu2EzmZIIHn/nczEiSGldgmTZHds9DAd4j03pa9qs1HNQnm42GMiIhorWVmret8bNM815a11nVZMzMA4O/UWuv6rpRSsm2HYdhkKd0peacD/fvJzBzf5vGt3t5s//1022VEqyIIwN/fwogsa4unP9PT87S7WndXQ0SLyIjIx8PYWs3Mw/PU98P915vOzAA4U2vEw4+XZZn3t9vWWmbJX08vmeXpz8u3b/9sSy2lnOJpFwTgzPbCU9pqrVMt37//uvtw01otmWWaj8Owu+6jlNIiIlQQgHNzSluLKKVc9zEMu2k+ZpbSoh6ex/sv1/F+XQoA55rDiNPKd//l+vA8tqjldTx+3n8s+f9jADj7FkZEyfi8//g6Hss4He/22zh9VAMAF+CUvLv9dpyOZV1rFy28FwTgcpbCjIjooq1rLX3fWwYBuMzFsO/7siyLUQBwmZZlKf6gBsDFysxiCgBcMiEEQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAITQCAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAITQCAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBEEIAEEIAEEIAEEIAEEIAEEIAEEIAEEIAONsQttZMAYDL1Forfd8bBACXqe/7sixLZJoFABcnc1mW0nVljYwIV6QAXIhT8tbIritlt908HaYIayEAl7MKRkQ8HabddlOud5vHw+/aIiLshACc/zoYERG1xePh9/VuUzLK/nb38PM1IlILATj3Cp4uQB9+vu5vdxmltFa3w2aex9claq2nx94XAnBuCWxxWvlqra9LzPO4HTat1Xw8jK3VzDw8T30/3H+96UwLgDO1Rjz8eFmWeX+7ba1llnw8jO/L4vg2j2/19mZ792HbZUSrvqAB4Bx2wSxri6c/0/PLtLsqu6vh/Zb0PYTRWsvMWtf52KZ5ri1rreuyphgC8BdXsHV9V0op2bbDMGyylO6UvNOB/wBwtCPGVnS5FAAAAABJRU5ErkJggg==",
        "sb_thumb": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABJUlEQVR42u3bzWqEMBwE8JmY9aNID3Vh3//xFmoPrVSXaqYHNWhhoQ8wOUXyc/yb+1AS9nXck8z7gMMiKUE6CQDx+HDvh4/PbwBvry+3rj0laRdF1cYixiIWVXvvh3wUARCQ8JgxfvXL/AOgf++bppKwfnabSdA0ToC0va1pnLQF5cEFpZTnJamUdpOTcvThV/ONnK7g2TIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjJ6ikji0GQEACm3//YkgiHkfp8khgD+SQLrpgZIrEesm5o4JAkgUUV01+5Slpey7K5dFUFu/cKA7VXcunZ5DPMyz8u8PIa1FrkeUed5UxKAEE51RP6nqvkLv/5qZyCwMysAAAAASUVORK5CYII=",
        "sb_thumb_h": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABRElEQVR42u3bwU4CQQwG4P/voFmCxphIFG8mcpSDvP8j4AGPmHiTGA4EhbBRpvWwsLvGmPAAf08z7ddJ5wHKiMAh3J0kgIgwszrfnKrCLvsuu5m1m9m+PD3PXl7fANzf3T4+DH+9VLnJdDZfbCIQgfliM5nO6lIHAMmcff6+/Fhv3B3AarWM/JWzp2TNTO6+LUsEwj3cEdiWZdXQoAA8gjxMSnhrWKv/hr9xSBqOCCEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhIaH/Ub3p145Dco8IGFnv/EXA2PTtkZl1iwIEzWgGolsU9WZkB0BEpGSD60um0/XnCsDZ+cXNVS8liwiSBqB6eDwaDvo9EiQG/d54NKxLze5k1fS9ywBOOqm67ic+ZlXzB9yeje4bh6QoAAAAAElFTkSuQmCC",
        "tick": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABgElEQVR42r2SvS9DURjGn3N6bm5vREg6GEjEIBJGuegt0VqIvWYmg/gLpHl7ImkMiI9IkBgt+ieYLGJgsFiMxECEG23d9up9DXURgjTCM52P/J73ec97gH8Xs/gNXYOJZf3sC2TPuLG62WFiBQAD9DCRXPQvEvOPSQAgYil/6i+9x5EDLZ7imXvbMM11aag2VIMuADjrgfgU8b0Jce2sb+6uYyhXuU6tMDvZwkZY/VNUe+Yy9npJLIlY2jk3lpj3jkbWmZ1saSdMFT6oDJ0c/Ziy2ltOE9nitNYiAACtRWBUjF2z2ez37spHZbZmiVjm0wgAwQCgwj6kCDojSrXCUpsJerA8XG2burBsNlmjZdc7l6Xy+MlCtHRCLCFqMIAaTMRSaxE4VJhU0eiaUJFGv1Q8U9GGbg7826rnjx3qhuP0HkfyE6L67ajiumgP5io3I6vMgznfdzJu/K3vH9S7xQYA9Gfue5NL1f141p16b17Xj/ty/0HiKxN6WYYT+TM9A5kRqQdc1kADAAAAAElFTkSuQmCC",
        "menu_chk_on": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACl0lEQVR42q2UP4hcVRTGf+e8mffmz87sbMxGkyykUQJaqqXptNFCtFAblUUstDAsiAQkjKawsbVwxVUjklaLEBACVlqonQRWUBJMNFnFTHZeZvLezL2fxewOM0ncKh9cuMU53znnO38MAGRgAnj0dTWGgVqS3lAot40ZJGlboVy0esKtn9dtMOtru5+jq5cOqdI5KekpFJoomqQ5IjMT5sKSm2b2rY17729uHPkTZAayI69s3Z+l6Y+edVZiuQ0Se8IMT9vEone5KMvHL31x4JqDqZokXc86K2GwVWhcSLH83+eUIhQKg63Cs85KNUm6YLKjq3+3IrpgSXZYsZiE2wP9oainRrUiYRkKxRXHHnYbFamM+kSrvTEK8PbzTQ7vd4pSmMkEdRsVqXsaZRBvk2AO1QSu55HVJ+usPdfgg1dbRE1to6dRDiBhsySjMbiBdkiu9iIvHKvx7ktNouD0+SHSxHbX12cjSzAsxf5F52YhalW4MRBPPJJy6uUFzKD7Zc7XPxQ0a0acqcNnMylG4s1nGnxzssNjD1X5/Wrg0H3OJ2+1WVpwznx3i4/PDdjXsmlpu6jMzwc8eDDh4D7n87VFTp3JefFYjeVF59xPBWvrfZYW/K5jVtnJRgBZxTi+3uePfyLHn23w4WstAH65OOadT3MaNQMDxbnGCMBj6SZwaSJwMzPe+yrnxGc5AL1cvPHRNv/mkbTCnC4A2uGoqJqVJg3BJhkLHlhyTp8f8ttfY67n4uK1QKtuhHjHrsjEUNWs9M2N5b7ws561DamUpBClVh19f6HUr1dGamRoHKRJXyUkIZWetU342c2N5X4FZKOw1fWi93TSODBdWgGthakrntyxtFksepdHIXSn23+Pzsi9OWz/AbC+iQzwakdvAAAAAElFTkSuQmCC",
        "menu_chk_off": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAACJUlEQVR42s2UT2vUUBTFz81L3iQzzUwcpaKdblyJ0KXfQRj8DKKLguPCLhQUStOUgkIFK+gIs9BPUfA7uBdXrvyDRdvMpJ2kL3+OiyqmA0IXXXjgwFucexfvd+8VAAApECEALC+HTe9SoOM4RoAAdcWIEQQB0m+xGY2iab1W/jzu3AsvO9pbFcGNimVAEgKReiOCFBFYomIS73KTbr55FX0FKQJQBg+2LpZl/t5vd3sHSYyyLA8FAoA4KQFBKKVac36AZLL3WSnn+vDZw+8WICwKs+a3u71ksr+DolqyPbXoodmDay/U7aHZsz21iKJaSib7O3672ysKswYIZTB4OZc7449a6wvTvLj2dvvxJ5xCt1eeXGk69gdjzA8n71y1yMQRgW9MlnsdfzcMQwsILZACzJgUILTCMLS8jr9rTJaLwCcTx9baZYppKRB1GOf28EVUAX8pznwRACKKhLfuP7cbxzBKrV1a9UjDPSJOqVpWAMDCGen/bUQAOMoactrCWpYAYBmTCQBFkK3AKY7xr8u/8a9LGIZWK3AKggSgjMnEEvFzEonWrpOOk/koiiogqo7xz1iEQFRFUVSl42Rea9chkYj4uQDA8srmsN05fzeZ7O9IyUfStL7o1GU6Mw5e1hDjZcJptUAlT/32uf5k/PP1aHt1YAMU297aSCZ7N/12t3+QxP0iLQ9LTIHs5FilKMGUULZq+b+X1rb1BkA5yzNyNoftFx27Pe+wP1zgAAAAAElFTkSuQmCC",
        "knob": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAC1UlEQVR42rVVy24cRRQ9t7p62u3WTAY5xEtb7IBELCBCwA+AyAYJhJRPALZIRAh2fAJiGfER+QajCISUDUZxZCn2REB65Hgm7Z6pxz0saqad2GOEeNxVV+neU6fq3nNaSOKZIAFQRLqlkgCMdHsgCZwuU8gZoBQh6rRxzczP5wFCAKAUha3W8n7Vs5k5XyLnGLF+0jatv/LipTIHgHRwSmo9/nh8XJX55WF5lhJJkqok6ZzfHx01jlF5UURl47g/OnLOd4Uk0WX4EPYOxi4ulkqqMkT6QB8YIlXZ4bvIvYOxD6Er7xjpg4d1QtHlyecjPJPgIh88rHVJSVRVRH4fTweX+qUFCREoYQQAfrrvf/jV+4CrW/adV/KyEFUYs0hrAybH082NPkkrIqlHmxsATlF+OQhf3H76856feYKwVravZF/drN57o0hYAEqLUeM2hmozIyTro6bqV6UFASqMwe5h+OibJ/WEw2rRHBKt48zhu88GH7x9itUGNNPm8guVAXDS+tIumywIEbduP60n3OhLVISIEBEVZU+qNfny++lhrWKgykTqpPUAjCrnLigBLC51bz/8eN8PK3HhuUGJirUc9bHeuTsXoCuZu6BKo6TI4mnTbO7sOud5ZtxSKGGt7Oy6JBoARtKzcsWw+4BVsllKQeDDin1jRMgFz8Ti2ra1VlZiiSAEXt2yS+lCCRJGxBgjRc+mqxkBibdezrc3s3aOLDuLooqelRtvFp0IjaDoWWPEAFgv8zaxFSixXsjXN6uZV+eRZ8gMjIHNIILfjvSTG+vXtq0qjJHU/vUyB2AADAfl6NE4nZEZqOLd14tvPx0UOR4f6+SE0xOOJ2xm/PzD6tbHlRIiC1cYPRoPByWACySiMAaHdbxzd76z633Aq1v2/evFay/ZlEBA8JxELhZtXOUhkXqBaP/KRmKkDxpj+mCI+nds5N8a239mtf+j+f/D39GfbvIidPvw1d4AAAAASUVORK5CYII=",
        "knob_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAADLklEQVR42rVVz4scZRB9Vf11T/d0ZmfczRqz8QcxrP4BguJBEAwunjwpRPAHBu+Cx6gnQfAqCuJJvOpB9KjiQXJT8SC5rFmSdeK6yczO7qS7d7r7q+eh14nO7qwgWKf+ilevXvHV91pI4m9BAqCITI9GAlCZ5kASuHNsQmaImqi9jbMy268mkxpCAKC0Wi6Nw04auUAPl8ghRbw1KrKiunu5m4QA0DRuQEWF7Zu7aRKe7CWzkkiSNCPJsqw2+jtZSW+cF96Yldzo75RlNS0kiSmiquv1zUHpSbL2dypHt/3ObT/NNB+l5/rmoKrrKexgNJIbvw3vO7MUKsygiuHYPvlm/7ufy/7Ak1js6COr7uLT7dUzAQkRVIbN/uDsvYvNjGJmIvLHYLzQ7SQOZlSV73+p3vh4fHWrjiOJnACoPfcrdGK5dCF95XxiRKAoauztjk8tdUiqiDR3lDh4g6pcvlI9/+5oe+SXu5q2xAVwAZJIljoSBHj9o/EHX+WBwhsSh3FW1t5EREje2snSTpo4kNjNuPbmcHvEOIK3Q3csEEFW8PO3eo8+FAIoamTj7ORdqQLIiypxB7hPvy2ubvl26wiWZj9V4A3vf5EbASBxyIsKgJpxUtZNtvb4+qcyjsQfsaR/7aohjeWH9Wpr6AEYMSlrM6qRIlABgHzC/sCHgXA+EYhAsZfz2rZNhzVSZ5TbMRT/YMNMM1WRaX0cyVJHvUGOZTGiHclyT5reJFREVaUVuWa0VojHHg73S1Ody6KK/ZKrK8HZUwEAFbQipyoKoJ2ERX2Ae3UtOZGI95A5qpwin/C1Z9ouEAOKGu0kBKAAegtJ/8YAgDc8eE/w9gsntkYmghm3UEHksHnTLjwZP/t4yxsU6N8Y9BYSAI6kC7STRkWNxMEML59P9nK+91nmPdJYAgUEZihK5hO++FT8zksdAVRR1Gjsac6jJVRw+Ur14Zf5j79W45wEkkjOnQ4uriXPPRE3Amcf7dTYau+v/b57/8piqPAeQQAA/YG/vm0klrtybsWpwAAFKuJ6f/jA6a5rcMcYmz/S1fxcY/sXq+XUagmR46z2fzT///g7+hO29IMLdW8elQAAAABJRU5ErkJggg==",
        "ico_system": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAB8UlEQVR42qWTzUtUYRTGf+e8d7RiZBK6MOmgIPTBBVMSWhSou8C9rfqgf8BttJr8J9q7aSMEbSLaxES0kzJjSihsQJ1qFjYkQXPvPafFjJQfm/DZve97zsPznuc5cBgK8+Hw9Xzovu2HHDgHIAeoVCaGPUTnRMw6kq5/33j/7WDNAYKZCGrZ2ZHxy6qFB47NioYBFcUsB/y5m93bbqy+7apZzvfYgKrCUl4embgZQrQsKuNAv1nedvyGm22JyJyILhRLZz7ttl+8633Hpdu86EOjlyZFwyvglJt3UCm4+87Ql1BeYSUdHJsqnXR7LOg1sCtbG2/WoCoCREBWHp18FkJ03fM0QyQgIu6+w+9wvtks/oBaFsdJsa944rNb/mG7sToLRApklcrEsApX3XNHZJ8DhUInh1qWJElfq1XfNbMl0TAdjyZlIFMAV78gqgO4+xHOAFCPYwPE8KeiQZTCRY7y9X+hAGKy7mY/ERHAjypMWi0FXJE5t9yN9OMeQbS5ubplzmuRILjn/zamaV+Amaher3fiOCmq6h23/GWrUf/aG2LVAFHsPp7/EtUIJ+0p8aEmbahlg2NTpUKx/wlISVQXurOqmvwN0qJ1gxQeisiAu2FmbVG95WbTqnoX5LRZervZWHvUU2/HjvKxl4njrvMf/UbvCHuUTBgAAAAASUVORK5CYII=",
        "ico_light": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACPElEQVR42pVTPU8UURQ972MhbNRkEWHf7O7sW3cTkjVk3rBhI1AMFLZQ2dkYvqId/AFioX/AUnt6C6002USxMWYtpLIQDAqRRE3QBHgfFjPLDisW3GSKue/ce8+57zygGxS4zQAQAKjX632eDB+KiroFAFhfpzGsiwEAlmrggC2X5JwdHMz2k+xzY82vw597LwAwbG8D2LI4OxUUADwZzgkZLAEwADDwO6e1Pn5FCNoACIaHHQCblyry/bFcUk86lJCX4Uqp1nRCji/HTTuUu/K8SrhWrE64Qrkxm5JzygTCV4tCqvmOPK+qprxqOHl6LoONQjlYTdeQ7hdRoKUBYKQU3OCcPQEwmYDfGmMX93baW/FvxBEBaLUsSS8EjUamfHDATkjuDWWZcauPNQBQ3setOXmf5YdTnwoFg1Y8CACIV1H3KeN3jdbvvn1u3xPXg2nq2GvnrAbAE5wmhHJn7PTXnfam8NUC6+MVY3SL4wLhuCOJ+jsEdIY4R89KiCJe291lf/SlzfMkZNyP6e2hIVPcz/CjK/3sGr4fJwtcJ8ADALAAkPdVnTH6NL1Erc3S/pcPH/9DLr7zQjlYFTLY6FyTVw0nvaqa6jhWSDUvfLXY4+LYDIVyY7ZYnXBeJVxLcrRnABVyfLlUa7q8DFfStQQAfH8sl5cqivPxgxEVtSCkelks3hzotBIyWPJkOJc2U29QRBGP7a0el2pNd3V09PI5j++fDiShZDEzYwGAEDwz+uTRCGNHCcb2yvsLnVCs1ujAAsMAAAAASUVORK5CYII=",
        "ico_grey": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABvklEQVR42q2TPWuTcRTFf/f+nzQSaOoSjS00JlgsVfvyBYqTe4YsDrrVzaVDxkA3P4JLiw4uDu3cyX6DBBUakJgMjW8EbENLIM9zr0MMaOqi8Wz3nnMvh/sCl6FQCZfTlTDifodMxAFIAK4V715XT90GMBk2v35892VSM9GgEuB1Ml9YWxfVZyAPVEdGzBLAD92s2u006mPtrw0UsBuFew9VUy/Bv+P2wtT3AdSkjOhjkKtmw0efOm9fjWsUagr4QnFjVXVm1/EjG+jiSbux7apNV22etBvbNtBFx49UZ3YXihurgENNBYiAeL6w9kZU7wzOLkohm8pEHj1xuPnTZjuW+HlyNry4ks203Ox9t9O4D0QKxLnCSl40bJr5Xq/X7KvrlrstCZwLnLvbkrpu9XrNvpnviYbNXGElD8Q6GkBqWTWIEO/nb63nBC0heup4cDwgeipoacTF+6pBlNQyf9rr30IBjOGxWeJOVP78of7NsRZuc4IkgiS4zTnWGnFR2SxxY3g8XuO0Q6wZIKL6FHQ2nc0chEG6323Xdzyi6hHVbru+EwbpfjqbOQCdHWkRqNnUh/TfTvmfn4lp3/kHcfECJiXZ5NwAAAAASUVORK5CYII=",
        "ico_dark": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABxklEQVR42p2Tv2qUURDFf2fut4nETbKgaNy/YhTFIpuwgqBFGsEnSGVEtLHyGdZUPoPPYBFLIxYGbMTCGEhAbAxEUwjKkhBMsveOxbfoojErTjWX4czMmXMu/BkGc4H/jJ/AWq01Wau1JntP/Q1gv9LZDIjlxtRM5dyVpzFLr6J1R/NaWwMGtw1got6cr5yd6dTPX/UzjebDvHY0nSwHL3i5MTUjs8c4I924/92kxaNW76OwYIAn7BGyEcfd3Xcz9w3A4Uka0IButdqsmLjmKSaQANvbU+Ffrm4Abn5RZqP5RI8mGy8U4qWcwpwNbNAXAgdJ3RDuAs7ltTCwgZLee0rbSAKZp5hMdqdcn77B+vo+rVahp4Z+P6xyJehONKafhZDd9HjQRQpIuPMV4q2tj6tLRzivDSwzVjq1JnFb0jDuEVwmHZfCfLF0ul4sTXROjNf2hkql4m7ny06/jAna+ryx+jbGdB+0bSHLciopuscYLNwrhMLLA4tvhnz4em9z6/P+ssNsttN5vVIcO7kkrAxeVsiOSTJP/g38eSQ+2NpYedEDp8M+SQAiQLXarHjILgAodj9sbr771Hf4QeY6zP9z4RDZ+QHB3JpRO2kOwQAAAABJRU5ErkJggg==",
    },
    "grey": {
        "card": "iVBORw0KGgoAAAANSUhEUgAABkAAAAPoCAIAAAAJGaXUAAAd1ElEQVR42u3dS64kt7VAUZIReaskC4ZH8JqegOc/J9uQ6nMzI/gaJVg1AMu1G2s1CbZOc+OAnP/393+M/5hj7DHGmGud54fjOOY611p77wEAAAAA/21zzvu+9/26ruv1+rrve4w/ItU353fXx9hjzvn24ed1vh3HOfbe+1avAAAAAPiT7L3XWvP4eL7N8/p4v97fv37ae3/fsL4LWHscx+Pt41/Ox9t9ve7Xc8wxxjRHAAAAAP48e++9X2OPtdb58S/reLx/+e26nv+5sMb4PVKdjw8//fK3tdbr+dx7jznVKwAAAAD+J+aYc+/9ej7XWj/98rfz8eHb8Rhjzflt9+r8+PNf7+u173vKVgAAAAD8CHOOfd/39fr481+P4xx7zDnW3mOu+fbxl31f4/fFKwAAAAD4QeYce+/7evv4y1xz77HGGI/HT+fj7b7VKwAAAAAC5rzvfT7eHo+fxhhrzXWcb/f1Eq8AAAAAiJhz3NfrON/WXGs93o7zcd+3uQAAAADQcd/3cT7W420d69x7W78CAAAAIOXbW1jHOtc8jr3v3/8kBAAAAICKufc9j2OtdYy9zQMAAACAnL3XOpZ6BQAAAEDX3ssQAAAAACgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASBOwAAAAAEgTsAAAAABIE7AAAAAASFtjTlMAAAAAIGrOdd+XhgUAAABA0Zz3fa19XXOuMbaBAAAAAFCy51z7utZ1v+acW78CAAAAoGTvMee87te6n+/X67mW19wBAAAACFlrXa/n/Xxf976v1/s6TktYAAAAAETsPdZxXq/3e99rjPF8fn4939eaQ8QCAAAA4Ifbe635er4/n5/HGGvOse/9/uXXuY4xNSwAAAAAfqhvb1+t4/3Lr/vec4619xhzXNfry6d/r+Oca0lYAAAAAPwQe4+51jrOL5/+fV2vMcfeY40xxh5jjNfz6+df/3nf9/l4zN9XsaQsAAAAAP4H9th7znk+Hvd9f/71n6/n12/HY4zzj2tzXNfzy6d/vX34eZ1vx/kYe+99bxtZAAAAAPxp5pxzHmPO63q9vvz2/vXT3nvMP3arvgtYe4w59t5fv/w21+fz/HAcx1znWkvDAgAAAODPMOe873vf79d1vV5f932PMb6vV2OM/wd95E07fH3IewAAAABJRU5ErkJggg==",
        "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACQElEQVR42u3aTW7jRhCA0eomRcqUNRZkYAaZRZa5QO5/IAOJIFiWzB+RnYVnfARZQN5bEc1dLT40Cp3+/Ovv+K1aNd1m17QPuWoiSgBwC2mZx3F4v5yP8zR+ntafX912/7h9zlW9lLksi4EB3EqpVu2m6R66p7fTv5fT4deleff8MyK2u+9P+z/meVqWxd0Z4OaJLsuyRIrNdh8RY39OEblEdI/77e7H1F8iIiVzAvgCH/md+st296N73JeIXNfN5tt+GofI2gzw1XKaxmHzbV/XTV5vdlW9KsXSGeAulLJU9Wq92eWmXS/znJK9M8BdSKks89y061zVbSlLhP0GwL0kupSlqtvszQbAXSrZDADuk0ADCDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAJtBAACDYBAAwg0AAIN8L8LdDIFgPuT8nwdUsoRxTAA7kNJKc/XIY9Dn6uqFPdogPvIc0m5qsahz/35OF+nlCyjAe5CSnm+Tv35mK/X8fx6WDVtLLYcAF9tKaumPb8ertcxp4jL2+F0fFmtu4goKg3wFT7yu1p3p+PL5e2QIqqn558RMfbneb62bVfVq0g6DXBTKeeqqqOU1+PL+fWfj8P68/fldBj6t26za9qHXDXedQDcrM/zNLwP75fzcZ7Gz9P/ALItr3fCeTq8AAAAAElFTkSuQmCC",
        "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACIklEQVR42u3aS4rdRhSA4VMPSVFfGwzeRMZZQ/a/k4Ah6RZ6VFUG1zg7uC3I900EqtkZ/ByKSr//8WdERIyIlEpZ5jXXKaUSMQKAV0hjtH6d+7GN1p5Bjoj663ha1mV55FL7aKN3AwN4lZFLrXWp02/7/n7u2/Nvfn6W9cvj6/cR47pOdQZ4daF7v65zxHh8/b6sX/4L9DS/rY9vz2anZFAAn+CZ33Pf1se3aX6LiJxzmde389hDmgE+v9NxHvu8vuVccp3XUuoYrjUAbmGMXkqt85pLqb21lLzZALjHDp1Gb62UmvPP9dkFB8BdEj1Gz6Vm750BbmlkMwC4J4EGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQTaCAAEGgCBBhBoAAQa4H8X6GQKAPeTcm9XSjliGAbAPYyUcm9Xbu3KpYxhjwa4R55HyqW0duXr2NrPJRqAz5dSbu26ji333o7tY5oXlxwAN9ifY5qXY/voveWIOI+P7f3HtKwRMWQa4FPKPCIipmXd3n+cx0dE1OfBvv3Te1uWR6m1jzZ6NyyAl0k5l1R6u97//uvct+fP+qvd575d17HMa65TSsW7DoCX9bm367q2/dhGaxHj+QD6XxtWtTWmg0EHAAAAAElFTkSuQmCC",
        "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACYklEQVR42u3awU7jVhiG4f8cJ8YBhjCJgGEkqq56A73/i6mQSpkZmIQmxCTxOV3QziVkIvV5lsdefYtXlu30y2+/R0REiqjjk+7i8rrrzkZtF1EDgENI+23f9+uXxZfdW/8e5IgY/Xe5TmefLue3zWhcyr6WYjCAQ6njbnJy+uH8Yr54elg+//V+2lzOP0fE7Pru6tOvw7Arwz6iRiSDARww0aUMQ0px8fE6IjbrlxSRa8R0djO/ues364hIKakzwMGllFJE9Jv1/OZuOrupEbltu8vZ7fbtNWddBvjJck7bt9fL2W3bdvl8etWM21p8EgQ4CrXUZtyeT6/y5Oy8lMHDM8CRSBGlDJOz8zwad7UMkSQa4EgKnWoZRuMu+98Z4CjVbAOA4yTQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINIBAmwBAoAEQaACBBkCgAf53gU5WADg+Ke93fcpN1GoMgKNQa8rNftfnzXqVcyPPAMfS54icm816lVfLr8Num7IXHQBHIeU07Lar5de83faL54f25LQUj9EAP1kptT05XTw/bLd9ThHL58enx/tuchYRtdYIpQY4sFprjYhucvb0eL98fkwRzXT+OSI265dhv+tOP4zG7fud1gI4mJSbZtTWUp6+3C++/fl++G+gI9LbZvW6XkStOVJuxvYCOFif92/9+u/v3x7/eF0tfvz9/A8eirhB7YFTfwAAAABJRU5ErkJggg==",
        "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACSklEQVR42u3aS27cNhzAYZJ6zEO2lQwCBMgJuu4Zev9jFAhQuJFtzXj0ILMY1LnBREC/byOB2v0XPxCk4h9//hX+UzfNoevbZpfqJoQSALiHmJd5mq+XcVjm+VeTP96OD333dKqqOuel5GxgAPdSqrbt9sf98XF8eT6/DbfVdHs89KfPX76Fkpd5Knk1LYC7FjqvyzyFkj9/+fbQn34F+vjY96ev18sYQogxhBANC+C+YowhhHC9jP3p6/GxDyGkum667tN0vcSkywC/u9MpTtdL132q6ybtj09V05bsShBgE0ouVdPuj0+p3e9yXqN/NgA2sokOJee13e9SVbUlr7ezZwA2UOhY8lpVbfK/M8AmlWQGANsk0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQBsBgEADINAAAg2AQAP87wIdTQFge2Ja1ymmKpRiGACbUEpM1bpOaXq/plQV+2iAjfQ5xJSq6f2a3s8v6zzFJNAAmxBTXOfp/fySlmUexx/t7lCyUw6A3719zqXdHcbxx7LMKYRwfh2G5++7QxfC7SxaqQHuXebbVeDu0A3P38+vQwihvn15G57zunZPp7quc15KzqYFcDcxVVWq13X595+/z2/DbbH++Hx+G6br+dD1bbNLdWMfDXC3Pq/TdJlfL+OwzPPH6k8jSLdSRlw+HQAAAABJRU5ErkJggg==",
        "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACeElEQVR42u3awW4aVxiG4f+cATMudmwMEjVxLW8SRd3m/u+jUtQqUtNQt6R2DBgwzJwuiHoJBKnPsxzN6lu8Gp0z6fbt+4iISBGld9ofjG76Z5cn9WmUEgAcQEov69Vy8fgw+7RZLfdBjojqYjjZvzD68e713c/nF8Oq6pTSWgzgYLonvbNXV68G44j0vHjcP6wuh5OImPz09vr2XbPbNs1LRIlI9gI4mFLaptmmlK9Gr3NK86cvKSKXiNH4dnzzZrV6iigpZXUGOLiUUo4oq9XT+ObNaHxbInKv7o+u7zbrRU7ZQgDfV055s16Mru96dT8PRtfdbt22rgQBjkLblm63Hoyuc/980DY7iwAcUaObXf98kE/qfts2KTl3BjgKKaW2bU7qfva/M8AxKsXFIMCREmgAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKBNACDQAAg0gEADINAA/7dAp2QFgKOTUn5ZL3OuSinWADgGpZScq5f1Mi/nD7nqWATgeOSqs5w/5IfZdLtd5+ygA+A46pzTdrt+mE3zZr2cTT/26rO2tHYB+L7a0vbqs9n042a9rC6Hk+fl15zS5dWk2W1LaVOKCB/UAIdUSikp5fr0/K8/Ptx//i1FVBfDSUTMn77sdtsfzi66J/X+RWsBHEzOnU6317S7Pz99uP/86/7ht0BHpOfF4/zrrG1LzlXV7doL4EBS2qyfH/+5n/7+y/zx7//OMP4FTFe41E80xiAAAAAASUVORK5CYII=",
        "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACYUlEQVR42u3aQW7bRhSA4TcjShQTKypkO3aTRQCvuu4Zev87BChQ1YnVKLZLUZRmujDq3kAR0O/bkBju3uLHYIbpl19/i3/N2vnF8rrr3jazNmoNAE4gpcN+6Pvnp+2X/bB7XW5e35ar258ub5pmVo6HUo4mBnAitc7abv5msViuvj38ud2sX5bzy+Py+uPNh7uoMY59KQfjAjilUg7j2EeNmw93l9cf/wv0cvX+6vZT33+PqClyRDIsgNNKKXJE7fvvV7eflqv3EZGns/lydTsMTzllEwL4sXLKw/C0XN1OZ/O8WK6m07YUV4IAZ6GUOp22i+Uqz7tFOR5CnwHORI1yPMy7RZ6281KOKTl3BjgLKaVSjtN2nv3vDHCW++jqYhDgTAk0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQRgAg0AAINIBAAyDQAP+3QKdkCgBnJ6U8DrucJ7VW0wA4B7XWnCfjsMu7/jFPmrCNBjiXvXPkSbPrH/PjdjOOQ84KDXAWck7jODxuN3nc77abddtelFrMBeDHKrW07cV2sx73uxwR28391/XnrnsXkWqUCOfRACdWa5SI1HXvvq4/bzf3ETG5+vkuIvq/Hw+Hcf7mYjqdR4Q7Q4BTyrlpmrbU48P97389/PGy2Lx+3m7W/fO3i+V1171tZm1oNMBppLQf+r5/ftp+2Q+71+V/AHKPud0LJpEtAAAAAElFTkSuQmCC",
        "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACw0lEQVR42u3Yz4rVdRjH8ef5/n7TOdWZM2MjyGQKAzZtQkQFo24i8AJsrqJ7aB1BtIjWIbRuES2UIPxT7pIgUkN04TjjxPn7+327i+MhXq9L+CzePDx5fv9KREZm1H7j1IXRB58Oz1xtx2ejBgCrkLE8/mf67M7JHz8sDv+MLFFrRM3z+1cjI2odXzzYunijGYz6ZVe7ucUAVpfo5o3SNt3s5OjBd8cPvo3MqNFsnz4bNd659vnOtc+6ed8vplG7yLQXwOr0i34xz2zHFz7O5tTkye3MbLZ2dscf3tj56GB6dJSRWRp1Blj5CZ2ZJWq/mE429y5309ns+W9lY3tvfOlg/mpSso0sVgJ4fZkuJdv5q8n40sHG9l4Z7V9vB6Pad+oMsA6Nrn3XDkaj/etluHulXy7TWwNgTRKd2S+Xw90rpR2fq93C+QywRkd0t2jH50rUzhoAa6d2JcLtDLCGijoDrGuhTQAg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCDQAAg2AQAP8HwLdWwFg/fQlsjEDwNrJpiyPH2ezEdUdDbAeap/NxvL4cZk+vVvattZqE4C16HOtpW2nT++Wk4c3l7OTLI0jGmAtzufSLGcnJw9vNptvvxl9Hb//yWI6ycjItA/A66pzX5eD8ejw168nj35utk+/N3v+ezanNvcud/O+9l1GyDTAitNca5+lHYxHh/e+f3n/q8zSbO28GxmTJ7e6+WJ45mI7HEU0UTtzAaxMtoNmMKzd9MWdb17e+zIyo0aztbMbkZFl9uz+5PGt2i9L+1YZju0FsKo8x/Lo0b9//fjily8mf/8UWaJGRP0PFgLVdtI3QwkAAAAASUVORK5CYII=",
        "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACuElEQVR42u3avW5cVRSG4bX2mfH4J7YLJkZ2YdkhQpGRMKTIDUCF0oO5BkruhB4hUaRGiqgpKBAUyMJJi2VBEoWkiAc783fOpsg9TEboeS7hK14tbe28c/fTiIyMqLW3fTA4/Gzl5nG5sRs1AFiEjO7fp9N/Tid//jh/dR6ZUSOiNsPd997Uee3OF5v3vh68+2H2t6JrLQawMGXtncHO0cr+JxExf3EWmRHZDPduR40bH321/fFJO+m62ThqG5n2AlicbtbNppm9jcN7Ubanz36LzGa4e7j2/ufbd7+cvLrMiCyNOgMsWmZmidrNx+P1/eN2PJm/PCvN1v760cl09DqziSxWAnh7mS6ZzXT0ev3opNnaL6sH95vBRu1adQZYhkbXrm0GG6sH90t/57ibz9OzBsCSJDqzm8/7O8el2dyr7cz5DLBER3Q7azb3SlQ/6gCWT21LhNsZYAkVdQZY1kKbAECgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBvg/BLqzAsDy6UpkYwaApZNNaUdPsulHdUcDLIfaZdNvR0/K7Plp6fVqrTYBWIo+11p6vdnz0zI+f9hOrrI0jmiApTifS9NOrsbnD0t7eXH9+MHK5lqtrUYDvN0619qubK5dP37QXl40w73b85ePomyt7x+30652bUZEpqEAFpvmLktvsLUx+uOH60ffRZZmuHsrMqbPfm2ns/7ND3qrNyKaqK25ABYme4NmsFq7yej0++uzbyMzajTD3VsRGZnzF2ezp790bVt6qznYtBfAovIc3eiv8cVPV79/M/375zd1jqj/AVa90UBeXOYfAAAAAElFTkSuQmCC",
        "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC6UlEQVR42u3azWpdVRjH4fWuvfPRRo6EnEIMJmhNjx1oG2iIxXYoSqexOLRI7sLLECdCHTgvQRQEnTgwHVjrR4VCSUtBAqElhWBq0pOTs/fyKkwO8jyX8A5+/FmsWOhdSikiopR2em7x/JXV2XPLne58SZEA+O9FKnvPtp48vPvg9vru9qOIXEpJqcTCm8uRUinl4vtrFz+4MTF1ejhIzXDoZADHpqrrejwd7h/c+/6rez98GRElpWq6+2op5d2PPl1Z/XhwmI/6R6VtI8xngOPTDodHh8OoxhdXVsbGu1v3N3LkqjMz+/Z7n1z+8MbfOwe5RFSVOgMcs4iInFPbvtg/fH3pQv+fo6ePf8vTs2eXrq093z3KUaecnQngxOSco36+e7R0bW169mzuXb0+OTXZNm2oM8CJT+mc26adnJrsXb2e53orw0ET/mwAjEijUwwHzVxvJXfOzDfDYj4DjM6Iboalc2Y+l7ZxDoBRU9omp7CdAUZySDsCwGgSaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoJ0AQKABEGiA/0OgS+sKACOntDly5Q4AoyZylfd2tqo6SmtHA4zIdG6rOvZ2tvL25p16vCqpOArASAQ6lXq82t68kzc3bvX3+7nKRjTAKMznXOX+fn9z41Y1MXGqtKX3zuUX+4c5RYpwIICT0bZtGb48M/nz+hd//fljNd2df/r497Hx7mtLFwaHqW2alFLINMDxDufStlHXnZmJP75b//Xbz3NUVaf7SkTauv/T4KCZfeOtyZdOpVR57gA4TvXY2MTpuhn0f/n65t1vPouIkkos9C6lFBFRSjs9t3j+yursueVOd74kIxrgOEQqe8+2njy8++D2+u72o4hcSkmp/AtlKuZajUfvTwAAAABJRU5ErkJggg==",
        "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC6klEQVR42u3azW5VVRjH4fWuvfvBR2mEUqQkkhZJ0IbEQtOhMaIjgw5RuQjvxbFOjDEOTYCBmhiNDrAmUgGRgVRJKBFpJKSUtuecvZZXYTkxz3MJ7+CXf1ZWnDrzRkoRkWqtk8/Pvrj01vTcK/sPztQUCYD/XqT65J/7f6+u/L585fFff0RErSmlGqfOvhkp1Vpffu39+dffHd27Z9BL3WDgZAC7pmnbdjT1nm79+s3nt779LCJqSs3hmZO11sV3Plg4f6G3nfvb/VpKhPkMsHvKYNDfGUQzMnv2TDty8P7tHyNyM3V09tSr7519+8Ljh1u5pmgadQbYZREROadStjZ7x0/Pbz/pr9+9nienj8+fu7jxqJ+jSTk7E8Azk3OOZuNRf/7cxcnp43lu6fz4vrHSlVBngGc+pXMuXRnfNza3dD4fObEw6HXhzwbAkDQ6xaDXHTmxkCemjnWDaj4DDM+I7gZ1YupYrqVzDoBhU0uXU9jOAEM5pB0BYDgJNIBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg0g0E4AINAACDTA/yHQtbgCwNCpJUdu3AFg2ERu8sb6WtNGLXY0wJBM59K0sbG+lh/cudaONjVVRwEYikCn2o42D+5cy6vLl7Y3d3KTjWiAYZjPucnbmzury5eaiQOHaqknFhe3Nns5RYpwIIBno5RSu8lDYz9f/mTt1g/N4ZmT63dvtCPPvXB6vreTStellEKmAXZ3ONdSom0PHBq9+fXl6199HNE0UzNzEen+7au9p9307Evj+8dTajx3AOymdmRkbG9b+jsrVz795cuPIqKm2kwdnUspIuLhnzfWfrtaBqUd3TO2ZyIlIxpgN0SqG+v37q5899MXH967+X1E1JpSqv8Cj9nm0rRrqtIAAAAASUVORK5CYII=",
        "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACpElEQVR42u3az2rcVRjH4fc9ZzIJ08pEB1qSaFtEKm4qwWV3gtvsBbsVl269CS+g4KpeQS5AcCO6KkFX4p8UbApiSxPpmGbmd44L9RYmgzzPJXwXH14OJ2/cfi8iIzN6yytv1t2DMn03JzvRA4BVyOjzJ+30aDg57C9+iSzRe0Sv09leRET0euOj8Tuf1df2c3Q1+mAxgJUpm7P66p167YMe0U+PIjIi/w306K1Pt25/3BZ/teU8+hCZ9gJYnbZow3lkHe++33PSnn33T6B36hsfbr39yeLFk8zIrOoMsGqZmSWiDRdn4+t328Wf/ez7UiY3R7fuLedPM2tEsRLA5SmZdTl/Orp1r0xulrJ7UMbT6Et1BliHRkdflvG07B6U2N7vw3mEZw2ANZF9OI/t/VIne31YRDqfAdakz6UPizrZK9GbNQDWTm/F4wbAmh7SNgBYTwININAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg2AQAMINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwi0CQAEGgCBBvhfBLpbAWD99BLpiAZYP1nKMH+cdSN6swbAepzOLevGMH9c4vnDrFseOgDWp9BZt+L5w9JODtvFaeQowhENcOla5KhdnLaTw9Lmj5bHD0aTWe+DRgNcbp17H0aT2fL4QZs/qtPZ6/3sh56T8fW7bXHe+5ARkWkngNXprUfLHG1cufby5y+H4y8iSp3OdiOiPfu2LeZ1+07ZnEZk9MFcACuTdbOMr8bw8uKn+8Ov9yMyIup0thORkaWfHg1Pv+ltiLKV41fsBbCqPEef/zb8/tXix8/bH1//9/u5/w33XcGfLp/DvwAAAABJRU5ErkJggg==",
        "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACnUlEQVR42u3YMWvddRTH4XN+/5v0pg0Gml7rLVVo7SC1OLh06yTUVeyuk6tvx1nExb4AuzsIolOJroaSIKHSxjS55ub/Ow7iW7i9yPO8hO/w4XDyvQ8/isjIiKraeqdmH9f23ZhejwoAViEjFn/kyV4efZ9n+5EZFRE1XJu/GxER1d/6NG5/mTsfxHAlarQYwOoSvXk1d96vqw+qIk/2IjIih935nYzob38x3PqsL8/6xWnUGJn2AlidvuzjImKYXH/QYyuPf6nIYTa/Vdc/GW59vnx1mBmZgzoDrPyEzswW0cfz48nsfp3/la9+bTG92W88ujh9njlENCsBvD4tc7g4fd5vPIrpzdZnD9vmTtSFOgOsQ6OjLtrmTp89bH37Xo2LCG8NgDWRNS769r2WW/Mal5HOZ4A16XOrcZlb8xbVrQGwdqo3zw2ANT2kbQCwngQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBhBoEwAINAACDfC/CHRZAWD9VIt0RAOsn2ytzg5z2Ijq1gBYj9O557BRZ4etnTzNYerRAbA+hc5h2k6etnb0pJ+/jJxEOKIBXrseOennL9vRkxaLZ+3g8eTybtWo0QCvt85V4+Tybjt4HItnw+78Tr76rcd0Mrvfl4uqMSMi004Aq1O9omdONq68Oe5/1w6+rWjDbH47IvL45748zTfuts2diIwazQWwMjlcapvb0f+u/a/bwTf/nsnDtfntiIzMPNmLFz9VH6tdio1tewGsKs8Ri4P484f8/av24sf/fhj1D0EWuzya7/TsAAAAAElFTkSuQmCC",
        "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAy0lEQVR42u3UMREAMAgAsVI1zGjAvyZscFwi4YePrH4A7PMlADBoAAwawKABMGgAgwbAoAEwaACDBsCgAQwaAIMGwKABDBoAgwYwaAAMGsCgATBoAAwawKABMGgAgwbAoAEwaACDBsCgAQwaAIMGMGgADBoAgwYwaAAMGsCgATBoAAwawKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGMGgADBoAgwYwaAAMGsCgATBoAAwawKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGuG4A4L8BHhipPMcAAAAASUVORK5CYII=",
        "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACSklEQVR42u3aS27cNhzAYZJ6zEO2lQwCBMgJuu4Zev9jFAhQuJFtzXj0ILMY1LnBREC/byOB2v0XPxCk4h9//hX+UzfNoevbZpfqJoQSALiHmJd5mq+XcVjm+VeTP96OD333dKqqOuel5GxgAPdSqrbt9sf98XF8eT6/DbfVdHs89KfPX76Fkpd5Knk1LYC7FjqvyzyFkj9/+fbQn34F+vjY96ev18sYQogxhBANC+C+YowhhHC9jP3p6/GxDyGkum667tN0vcSkywC/u9MpTtdL132q6ybtj09V05bsShBgE0ouVdPuj0+p3e9yXqN/NgA2sokOJee13e9SVbUlr7ezZwA2UOhY8lpVbfK/M8AmlWQGANsk0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQBsBgEADINAAAg2AQAP87wIdTQFge2Ja1ymmKpRiGACbUEpM1bpOaXq/plQV+2iAjfQ5xJSq6f2a3s8v6zzFJNAAmxBTXOfp/fySlmUexx/t7lCyUw6A3719zqXdHcbxx7LMKYRwfh2G5++7QxfC7SxaqQHuXebbVeDu0A3P38+vQwihvn15G57zunZPp7quc15KzqYFcDcxVVWq13X595+/z2/DbbH++Hx+G6br+dD1bbNLdWMfDXC3Pq/TdJlfL+OwzPPH6k8jSLdSRlw+HQAAAABJRU5ErkJggg==",
        "entry_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAB4UlEQVR42u3Zy40bSRBF0YyoSpHUdyEntB4b5L8nwkCDVrPZVRWhxcgEocnFOSa8xUUgM779833EGD0icp4u6zxHDADeWPfYt5ftdu2u/7O8RozusSzz/P7zMmcdR3dZCuCNZeb5/ac5zy/P/x3HFjGye+Q6P3z5mpn7tqkzwJ0u6Nq3LTM/fPma6+weGRHny8eqOqo8bgDcUcQ4qqrqfPkYEbm+u6zzVMehzgCP0Og6jnWe1neXnH/q3HYBeIxGdx3HnKeMzO4aw/0M8CiJ7q7ITEsAPCaBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEE2gQAAg2AQAMINAACDSDQAAg0AAININAA/JVAd1VEjtG2AHgMHZFdldt2y2XpDpMAPESeO3JZtu2W++t1/9NoswDcvc4jl2XfbvvrNbv75fqUmUumRgPct85LZma+XJ+6OyNG7duvnz+qap0zwrchwB1E5DpnVf36+aP2LWKs3WPEOI7t+enfebqs8xyeowHeXFW93p6327W7Rozu8RublaYaI1XNCgAAAABJRU5ErkJggg==",
        "entry_f": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC1klEQVR42u3ZsW6TVxjH4fN+n00cx4oalFgMJOoCMZUslLCUspVEYuwA19ANJAYWpg5dGJCouvQa4AKQKroBY4S8ENgSBuREpIocJ8F2TgdyDbalPs8l/IefXp0TrfWNiMg5x4X5+uq9meVbReNyzhEJgHHIKUXks96n093X/e3n+evheZav3djMOVcXr8/ffFSpNwfdzujgfcqjJNEAYyp0TlGWC61qsz3sdw/fPhnsv4uIaK1vVBfbF+88HXY/nGw9y0e7KZ+llC0GMEaRooi55drag0rz6peXDwf7nfjhx1++2/wrBgfHbx5HHqVK3U4AkzHs5yhnf/o9Vxf+/fvXSu3K3WpjqffPb+d1ziMTAUxGpR7D/snWH42f/6xduVvMrNwe7HXy0U6qzKozwCTlUarM5qOdwV5nZuV2UTYujQ62U84p+RUEmLhIOY8OtsvGpSKl7FcQYKoO6W9ZLhzOANN5Shc2AJhOAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADCLQJAAQaAIEGEGgABBrgfxfobAWA6ZOLlCJFkVIYA2A6nGe5GPU+lwurKcIpDTANh3OKKBdWR73PxenOq+pSO+ZW0vA4RWkbgMmdzmUaHsfcSnWpfbrzqnLy8UXt+83a2v3jN49j2E+VuokAJmPYz1HOrt0f9PZOPr6I1vpGdbF98c7TYffDydazfLSb8pnnDoAxH88piphbrq09qDSvfnn5cLDfiWs3NnPO1cXr8zcfVerNQbczOnif8iiFb0OAscg5RVkutKrN9rDfPXz7ZLD/LiKitb4RETnnuDBfX703s3yraFzOWZ4BxtXnlCLyWe/T6e7r/vbz/PXwW5b/A01c4kobistrAAAAAElFTkSuQmCC",
        "pill": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC40lEQVR42u3bwW7bOBCA4ZkhJUa2XNubXaBogT32Bfr+jxOg6HZhJ5asyCY5e0jXfYEm0eH/zjzN4cdAIvXvL1/lRlXczULqNqnrQ2hCjO4uAIDfTVVLzqVc52mYp1Ot5SXCtwPxdlLExX3d77t+H5vk4l4LdQaAV+LuIcbYprtuk69/TMNhHA6/giwStvef/m+57f783G//EpFSstTK+ADg1TNdS63FQuz6XWzSPA0vdf61QZvZ9v7z3epDvkyipqpMDQDegqqKuNd8mbr1VlUf/32otYqIqYiIbvYfb3VmXADwHqW2fJnuVh82+48iqiLmIqt+t+r31BkAltDoVb9f9TsXsZcPHyVfqTMALKHRJV+7fmchWkrr2KZaC2MBgCWotcQ2pbS2tluLC38FAWApO7SquLTd2mKTnPUZAJbEa4lNshB4KwgACwu0ewjRqDMALLPR3NwAgIUi0ABAoAEABBoACDQAgEADAIEGABBoAACBBgACDQAg0ABAoAEABBoAQKABgEADAAg0ABBoAACBBgACDQAg0AAAAg0ABBoAQKABgEADAAg0AIBAAwCBBgAQaAAg0AAAAg0ABBoAQKABAAQaAAg0AIBAAwCBBgAQaAAAgQYAAg0AINAAQKABAG8YaFVlCgCwNKpqpWQaDQBLq3Mp2fJ1VguMAwAWFGgL+TrbZRpFxd2ZCAAsgbuLymUabZ7HfJmNJRoAlsEs5Ms8z6PVkqfhGGIjXpkLALz3/lxDbKbhWEs2FTkPx/NwiG1HowHgfesc2+48HM7DUUXMRUT8dPj2fH6i0QDwvnV+Pj+dDt9E3G8PVWqtxx8P0/gY207V3F34bQgAb9Fld3dVi203jY/HHw+1/lyUw/b+k4iIqIg/n5+85Nik2CQ1E6HRAPCKVNVCDBZLvo6P/5yO30Vc5OfblHhr+MvZcThM56fUbVLXh9CEGLmBBwCvVOeScynTPA3zdKq1iKq435bj/wBBOBwKCXXmnwAAAABJRU5ErkJggg==",
        "tab_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAy0lEQVR42u3UMREAMAgAsVIhjBjAvzdscFwi4YePrH4A7PMlADBoAAwawKABMGgAgwbAoAEwaACDBsCgAQwaAIMGwKABDBoAgwYwaAAMGsCgATBoAAwawKABMGgAgwbAoAEwaACDBsCgAQwaAIMGMGgADBoAgwYwaAAMGsCgATBoAAwawKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGMGgADBoAgwYwaAAMGsCgATBoAAwawKABMGgAgwbAoAEMGgCDBsCgAQwaAIMGuG4A/BsA96EQYNkAAAAASUVORK5CYII=",
        "tab_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACiElEQVR42u3aTW4bRxSF0feqf0hKlqXABgQYQobZQPa/G2VgRHAs0abIZne/DJJBNmCZQM5Zwh18KFRV/vrb7xGRGVUREeP2end92/dD68aICgB+rFyXaZ7Pr9+fp+P3/wa5j4jIrKrWuptf7re7m8xca611NRvAj1fdsBnG3XZ3c3zd7//6vK7LP5HuM6Oq+mFz9/GhHzbLfKqKzLQZwBsVel3nWjJjd303jLuvT4/z+ZQZrSpb1919fOj6YZ6PEanOAG8sMyNyno9dP9x9fGhdV5Utot7d3vfDZlmmjGYmgJ+W6WjLMvXD5t3tfUS1cXO1vbpZzuoMcBmNPk/bq5txc9W2V+9bpu8aABeiIlrm9up964dxXVeJBriUQ3TWuq79MLauH6vWCA+DAJeS6Kq160f3zgAXSqABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIE2AYBAAyDQAAINgEAD/M8CvcxTZosoWwBchspsyzy1+Ty11qrSJAAXkefK1tp8ntrx8LLKM8DFyIi16nh4adPpcDzsu2GsWO0C8JOPz7F2w3g87KfToUXkt+fP8/nUdRoN8LPr3I3z+fTt+XNEtsxal+Xr0+Myn/t+G1FVHgwB3jbNVRHV99tlPn99elyXJbO62w+fInNd5uPhpXX9MO66rouMkGmAN5GtdV2f2Y6Hl+enP5blHJlR0d1++BQRmVFVp9f9eTpGZkZl660G8AZ9XudpOr3un/887L9UVea/P5//BvRt6OLS1nhrAAAAAElFTkSuQmCC",
        "tab_s": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC+UlEQVR42u3az2pUVwDH8XPOnTvOZNJJYmrS2kSpkUChuyCIpQguuqgLHyarPEFWrvscLlyUgmClIrjoCxghTZBqGqPTzOTP3HtPF7rwBUyG8vns7va3+HK458Qrq2shhBhTzk0Iobt0a/r63dbMtVZ/KeQAwOcVQzXYrd6/PHzx8Gj36adBjldW1z58FJ35uR82ess/xlQ0dZ3rU7sBnEWii3YqitzUw50nB39s1sf7H7M8++U3Oef2/HeLP/8y9dX39clRU52EXIcYrQZwFppxU52Epu4urHa//enk7z/r0V6MMeUQUnfu0p37ZW9xPByEmGJqhZgsBnBWR+iP4R0PB2Vv8dKd+6k7l0NIIef5mxvt2YXqeBBTaSiA8wt1WR0P2rML8zc3Qs6pc/nG1NXb49FQnQEmodHj0XDq6u3O5RtpeuVeTEXIXmwATIacYyqmV+6l8uJKU9fRlSDAhByiY2zqury4klr95VyfuhUEmJhCp1yftvrLyc8NgEmUs4MzwIQSaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoE0AINAACDTA/yHQMVoBYOLEmKrBTizaITfWAJgIuYlFuxrspPHbrVQUOWebAExEn3NORTF+u5UOtx7kpvajA2BSxJib+nDrQTp+9Xy0/bic6uVmbBaAcz4+N+Nyqjfafnz86nkKMe4/2zx996bV6Ws0wPnWudXpn757s/9sM8SYYgjN0cHeo/Xx8HXZ64fc5KZyZwhwlmH+EN6y1x8PX+89Wm+ODmIIxcz81zGmerQ32vo1fbF8YW6lKDshFiHXRgM4A7F1oWh3YioOt3//57f16t+/Ykw553hldS2EEGPKuQkhdJduTV+/25q51uovBS87AD57nkM12K3evzx88fBo9+mnQf4PFt7+eikJ/YMAAAAASUVORK5CYII=",
        "chk_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABMklEQVR42t2UPU8CQRCG35ldgQvHKRcxRKKdwc7EP2Dl/6+1EotDA4EIx4e4u6+FJEi4IxKtfLLNZjbPTiYzI9e39wABiKqKEgSxQSCQwMAQ1vet8AYL0BibtjqVWh0gAiHf4gRUAFkt89Ew886hBGvtUfviisR0MiIpOy8IiEicNM8vu1nvwftil+ne3Ima0SAjyVAAQwjBz/O3WtSoVKrz2USw+x20FsX5dGyslb2osflkXI3q6zruikQEJH4EAYFIYUxxEAIUew4Vlad+oAj/VyR/JWJpvZVkWWsU5cOyptPlIo8bTe8c9xK8i5Pm+2IWGApHxCTNdnJyGtUT51aiatTo9hE1xtjj9MwYHfSfyFA8/c599J8f01ankaT718jrMCsb/a99JN67wUvvl4vtE9HPvSG8QfehAAAAAElFTkSuQmCC",
        "chk_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABNUlEQVR42tVUTU/CQBB9M92SUmgUxGhIPJp49j/4/896k0ODASxarE26u8+DH2jaRYgnX+aymcnbN293Rq6ubwACEFUVJQhiC4FAPD29/zj/SG9hAEaRGU2mSX8IIQn5VkmBCECpXzfFKnfWIgBjTHx2cRnHvboqSUJaJYSIDI/G/UGW3986182lo8k0ikxZLKxtvLfetsJba5vn9UKj+Pjk/KPdtqIkzeqqVGO+TGlDBJFGdVUmg0xFPX2HIhEN+dduUqAQ6W5tb5ZPud08UBwChm89jGgH/juRhKwGFOFcl9nBR1bS780lhAe7mbSuyiTNvLUkAYKtAEk675I0q19KT989IsUy7/UH2eh099Am6djZZr2ah36TsbaZz+5+XSObp8dilYdG/30fiXN2+TD742J7A6IfvK4WUrMcAAAAAElFTkSuQmCC",
        "chk_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACY0lEQVR42q1UTWsUQRB91d0zs1+aNYlhFYMHjSgexI9ojBchKOLNiCfFu3jyDwgJIkrEi7/B4C1i8CiIggmrBk8iiEoQg6iYZLOZ2ZnprvKQRDfZWb1YVJ+6uurVe9VFew+fgggAmICUDwgEf4wAkHACGwMA0WpwixmIqGBLYf8lr+cgKV9YoJruGaRIOEm/zYRv73Njvl0uo3KdHSfvBN29NnJAdjWAgn29XuXI4pNrnCxk5tI7z9zN7zhkl2oQBruNLk7BibOuEQblHhY//VolUq0ljbf9qI0iaC8DBiDAcoxCAMCzUeJV+knnxUWtoJQyuXYdsUArDPapOAURACLjg3RmsIK4FW1ayEMtkuF+c+9ycHHQ1GNRCiQMaqfamki0eiACrbAYYWC3vjrkLUby+hMbDRFIVsk1RGtZLKORIk6hFRKL7hJdP+cbjduT6cysK/gk7SRtTsSAURgZ9i+dMN9rYhk3Lvi9nfRg2k6+cd0lcg5/NwNAEZZjHO9TZw9oQP9YkkoHHdulpj/w2OO0XIBl/NMUwCwoBnjxnm8+SgGMnvevDHk/6zI6kRi9jhVqO7FQIA0IC0oBxqfSW5PJypcaeZjMzUvOAze9FVKQbL4N24bSwcrUdJVofMrGFgCev3Ob8+TWNSViE0g2Wyadqxb3nLb1GpR2DuUCJl4lADbliZvACKdeqRh9fCkuIlIiG2nT5VziVQb8zh5hTUqDTCEwOd8IGVK/3fOKhXj+S706JhxnItJdW7cln58JBeSX4BJOQmdDl4ZiQ7GhJCFcxMlCY/ZpvTrGcds1Qv9rsf0CtXU0xUSmWXgAAAAASUVORK5CYII=",
        "rad_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAB0UlEQVR42q1U2W7bMBCcJSWKPhJfUQQb8UuBAH3uN/T/v6AvhgtfqnwktixTJLcPtntKTlB0nhYgMTs7XA59/PQZAAAC+FoIGQDwzvLvRzcQ/KgYUEp3+kkYNYgIADOXp+NuvTSmwPuICMDg8anZ7lprjvne2hJAEIS60UqenvP9Nlt9vbarISIA4GT8HCq9TmfOOUEEIgCuNMd8L6Xsx6MwihbTL0TgGirBQO9hpKJGupwys5QBCUFnCCFlwMzpcqpUcxCPmEE1ioRSunnXW6/mggTR37YyEQkSWTpv3veV0nWzic4gsaWxzpwNrgQROVdaU3Z6MQCqkiUi3SqKgxDy9qMIoqI4KN0iElxluRAknS3r1fxU5WyJy/hVnfCfIDw7GYT85uYyyyAEe665Kk7FQeuW9+42j2fWumWKA7OvNnuXLYNQBVJxvSpmljIMVLjbpACqzTamyF83/cehv8j+oxsxs2c/iIf5y9qYonYhCdh8m5nTMU7GROScZe/5DO+ds0QUJ2Nj8iydEdV+Nvkw/ADQ/mUdhuq+G0e6cd0LqSJ9d99rtbv5fpvOJwC9+fsZQLaavm7TTj9pNNu/xki2mLw/Ri5RYkyRLib/FmzfAePn7poJF8u8AAAAAElFTkSuQmCC",
        "rad_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABtUlEQVR42q2Uy47aQBBF7602xjzsMQMCZbLNIut8Q/7/CzKbKENihAePzcM07q4sGEaJZBMSpVYldevU8xY/fvoMAAABvThiAgDeNfr70xUL3jwFwjBKJvMwGooIAO+9rfflZmVtjdtABDCdP4yTmUIbW5+sBWBMMIzTUTzZlut8tbyE6wARAHTx/sNgnGzL3KsnSACAc83RHoSSTBZBOMi+fSGhHShRIJ29G8Z3VZEBKhSSIEGSFAqgVZGNRslk9qAKdmQkvTAa382qMicN2r+RNFX5nEymYdjvqk3S+wXgvXOXgtpRXp0q43QOgG3xpD8YneyRVyiv4+DJ1tFgJBRta7mIBN41N4DgXUNjuhIX/CcT7xsxgeofVlcBMYE61zV/OR52vbB/A0h7YVQfdudFawEVzxkgYgyusFSFhtSqWJ2hLaCTrbcv6ziZqroOBaiqi5P7cpNbe+xcSALF+vu+eonTBUCvXlWhClVV9eoBxulitys36yXZKbZAAYA/nh5/Fa1zzVm0QRgRLDdZvloCvNLK4E3T+eqpKvLzGemF0fmM7Kvir87I68pZW6+zr/922H4Cwmbn3CZCQakAAAAASUVORK5CYII=",
        "rad_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACi0lEQVR42q2UvW9UVxDFz5x7312/Xa9NYmyBxNpyjDcrgYVlUUZUQCoSIkRPxx+B5MIKdZr0hhos5eMPAOqgCMuERHZceI0QMgohYb3P7+POpLBEEe/SwNSjo98czTnSWboIABCBGBSACJE0AKDcN1MAAhoMMAwff6gCmMFccyadv+I/7TAcA6DFm+r1H9nWz/Htzru1YULSWboEAeAaZ2/U579mbUQrmFYAhJ4emh/0t37cf3oHiDAM03KTJ+dEZOyLb0fbl2NRxvIAsSKiWNSqjGUOMG0tcvzzvPtABBAZLHT85Gf1MzdGO18W/74VgaMzSL+QMkrixZFmGg/ykalZ1aTc+1XAgVB0zen6/NWylwlJMiuhhvOzPD9LNWQlSApZ7mf19jdu9JRBB0L5tH2dtXqV9ZxzWYm5Kbn1VVhoEcDGrt7+qdjeszRh1MrXmunpq70n3wvEjkAxmVzUsiBFDZ5YuRYWWoyKqFhoceVa8IQaBNSy8pNnhcHMjkKR6SemlZD9Auem2T7BqHCEI6KifYLnptkvQMLUpDYOhsEe4SMNNftb6E21HrDe1c2XeshyyLX5Ute7Wg9QhVAs/wdaAAPMZvnqCZOgahRUiuW1YmNXD0/b2NXltaJSUGBQJr569dS0EBHY/6/z2ea9kdYFoVPVNOH2nt1czRdOEcDGcy0j0gSqKuJjnmd//gDABnnkJiYm4NL6zFI8yAEELwC6f9mLNxY8goOqmmpoNnrP7hfPHw19SIFkz+72dx6HsSaEUSuYNmraqClMo1YQhrFmv/tL/7dVETGxYRGZgyDvPjRLwvGOTxuQYCDE04/4Wg0a939f6z3+DtD3hFY6Sxff9cMH1sjHKbb/AEndTdX+YFjgAAAAAElFTkSuQmCC",
        "chk_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABLUlEQVR42t2UzUvDQBDF35tNbNRt2qBQUChCoQie/Dh58v/Hq+hFRbCCUtq0CRWazY6HIlpMpMWe/LGXYR+PN8vssNu/ABSAGCMUVSzKT0jCq/dluSiXb78IAA2Crc5hb9u2CahX8JtUSaEC73n6+nLvijlqYO/k8qh/Bko2HakqfygUIGnjRICHu2vnqr3M8emVCRujt4EC6itQ770vZ1ka7cZbUZRNhiQrWrPNJE2HJgwBoh4Jwnw6tnFLxHhfVghIgSpWQgmpjANAsA5K1AVfzwj10dc0wv814oaMqLUPLqoe5Mo+XmuGTvJsbJtJWRT6K94VNk5m+cT7snImTSOyyf7Bjm07N6eIESPLh2KMCVp7HSGeH28q/wcAdvvnG1kjAUDn5oOn2z8utg/aPbuIAAyVyAAAAABJRU5ErkJggg==",
        "chk_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABVklEQVR42tVUTUvDUBCc2U3b2HxoRIp4UPBQvCr+AP8/XpVeFBE/QPwoSa21zXvrIYqUJGLx5DCXx1tmZ3fZ5e7wGDAAoioUM1TPL5CEN++dq57Lv98IAAuC7mBnP0oyEGagfYcaSQKG12L8cH9RLuZoQdDp9PaGR91eOJsWZgbWQgwkN7a24zS7HJ2WZbOWHhyerEVpMX40GODN1wjvvZ+9TcJ+qhpM8ieSDY7idHM2LTQIvnrSkI2Eis6mRZRmIuq9q8cIqW39qxdJaqMdAPJrlU9rzZ4BwSowa826mtAP+O9CbSOrhLhKs9E2ZTFzv9aimWsbnEzy57CfuLI0M8BgNcLMzHkX9pPX/MV711ig9sI4zQb9eN27khSqUJZJUdUoydzi/fbqvHE/AGiSDfKXB9VOL4xElVSlCLUiJVBVoRbjx5urs7bVr+4Ry3J+dz3642H7ADFVscH5T/MpAAAAAElFTkSuQmCC",
        "chk_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACXUlEQVR42q1UzUvUURQ99703v4+ZQU0tI8uKknZFkJVWK3fuMloVrdxE/0OkRBRtglYt2ko7I2sTtElRCQuXQYX0JUQ5Mer4+3rv3haTH9PM1KbD2b37zjvncu+jniMnIAKAcgEpDwJAsAUCQTiVLAYAompxPQxEdNDRenzE39OnVCAioG3nAiJijpOlV+WFhy5abqZldNi5a+hBuHO/jVytly1oUHj0QNDd/+3piEtKDbX0waF7hZ6T2WoZwmD3J8UpOHHWxuvBji6hIP4yTUrVC5mg56yNItJevRECBKgkyPtQyNkoDboHyIRio3pTSpmgWSIWaIWBXpVkIAJAZDwi07BYQRxq2rthVWElkuE+c/+Kf2nArCWiFEgYTWAAtRmkKigCrVCOcPqwvjaYK0fyepGNhgik0ZMbjjZULCPOkGTQCqlFZ5Gun/eMxp3J7M1Hl/eoyQDVCjFgFEaHvctnzPcVsYybF7197fRozk4uuM4iOYe/wwBQhEqC/l41dEwD+seq7G6lU4fU3Ae++yxry8My/gkFMAsKPmbe8a0nGYCxC97VwVxpTcYmUqNrukKQ5kKkAWFB0cf4bHZ7Mq2u1OjjdOmnBDnwtrtCqmk0trHSfnVqOoo0PmsTCwBTb11LSK4mlIhNRWxjR/GnaROG4lIIO8dteZmYTyfm00IgzAz5TebMhF78dUZs1HBFdCglf++5oL1LWJPSIJP3TeAZIUNqkzmvkI+XP5de3hAXN17slta2aPEFKCC/CJtyWnHZusvWucp0XWzkklLl/fPlqVEXN/1G6H99bL8AhopCLlyBi3sAAAAASUVORK5CYII=",
        "rad_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABz0lEQVR42q1Uy3IaQQxUa/YxsOFRYCCQgC8O91T+/xtyyyHlqpRJYl6G2DgLA7sj5bAUh2TBh7hPKh1aLbUkjMafiIiIAFI9BsaEROR9dsoUwQUEp0iVrE3avZGt1pgNEYl4t31ezSfOpfQSTKM9IAIR+sNx7/2Yg9C57W6X7vdORGy11uoMoyj+vVkT4ZIigIj0+sPHuFJbL++9zxlMABH57LDbPhsTtDqDuJLcff1MgJ5pklWpO7ix1fpyPlFVY0IwowCzMaGqLucTW6n33t2oKs7IYmuTRuvtejFlGABEfxVUAAyzWk4b7X5sE1Uq7ZGv+td5dsj9ATg7AgDeH/Isu+oOCxNLiCpJ07m0sOkCGOxcapM6mEvHxIYDn2fAS/YCPs+YAwaXV6JXAnvJTRC+uLikaoJQJBeVcqJd+mhtIuIv84iKtYlLNypSags/TO+CMApMpOdVqaoxURCGD4vvxTGVEDmXPq1nrW5f1KvqPzsCVRX17U7/aTXdu7S4hDJbQYv7W7fddHojAN5nKqIFRLzPAHR6I7fbzH/eAjin+3i0j6tZFMXNdj+2lWMFNlFsa/VW8qa5+TX78e0LEUq1HJWf/hHRf70RvNZj+wPx3fPMGZliQwAAAABJRU5ErkJggg==",
        "rad_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABxUlEQVR42q1UyW7bQAx95Ei2vEmxZMiBjTiHBLkX/f9v6K2XNiia1IFjeIu8RLI0ZA9qjAKV3AINT8Rw8Pi4PNLk7iMAAERQ/eUY4wKwNj+9lM4Zc06eKjyvE8aTVqfHxgEgtnjdb1fzhzTdA/8ERAAur2770VihxTEt8gyAMY4fxkE4XC+ns8evZbpaICIAen37oeOHu2QpYomYAADWFll2YDZRPGl63Ycvn0CkNUWyKuLRTTeIkvUzoMyGiEAEIiJiNoAm6+eeH8ajG1UlqmbETa9zMRhvkwWzKWv8w4jZbJNlGI+bXlsVld94cHkNiFiLulwAiESsgqL4qhxiBVC7e5EfMyI+PxQizo9pqxMwc2Wb2BhXbEFn6LzNVWzBjluXkvFOxtbmbBz92+YqwMaRIleVaqDDbuM2mnXh3/Ze3Ib3un8Rkco+8GL2HWA25pycVJkNQZfzx1JMFUBZut8spj1/IGJrFKAitudHq/k0Sw+lEiqAiDB/ut+9LP3+ECARq6pQhaqqiliA/P5wm6zmT/dEVMfbBNEIoM1qZhzjB7HbbNHbOrtuw2v3Go3WavFj+u0zQGdES6d7BPzXGaH3Omw/AeU34hoXT3lpAAAAAElFTkSuQmCC",
        "rad_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACm0lEQVR42q2UP29UVxDFz5l733v22msvBqw1CQvG0UoxayHLhjoNNEBlJRBaOj4EhaFAdDT5AFGUIhFSyihpQVGUoASMQKLAweaPIcIxttnd9+67MxQrUVhrmjD11dHvnplz2GjOAQBI0kwBUITJMAAL26YKgBQzAwy7j++pAGZmSW2y+vmX2f6WZGMANF/P/72/9fDHsLH8/tluQmw050EAbs/cper0Vy4b0BKmJQCKF4+Yd7ce/PDfnW+ACMNuWq627wDJ8ZM3RqdPxyLE0EUMgkiLWhYx5IAMHZpPxo62H/9MEuxP5Eb3TozOXqq1zuabmySdOIO0C4bIxIsTMdOy263UPzNNui9+J6UvlCS1wyPT58J2R8SJSCdADfOTMj8paugEiIiIC287I62v/cghMwWlD9HhU9cG6i0NuXOuEzA1zuvns4tfJGdn/Ykj7v5TfbWF1FOt9IMVKDvPblMI2wkl2cRxDYUI1eAFiwvpzEGJiqiYOSiLC6kXqIGghjKrz9KlpgbutErc4JhpSZF2gWMNadYlKpzACaKiWZdjDWkXEKGpcaBGyfp7hI80EjvrFG+qlRR3V/TRmvZYelyP1vTuilZSqBqF1t0wzdHvBCR/8YckqaoJUSou3yyWVrX3taVVvXyzKBVCGEwSn6/9ZbHoazanTizUz3wLEKa99ScOM58KgKWnGiIGE6gqKBR5/tOFcvMJKDDduf7qUIW+Mjx5vOx2AaaeAFZe2/MNSz1SB1VVjWl1eOPv79r//Mp+Kr2IfJK//DPZM1OpT2mIaiVhWYLUm5mqKenS6vD28m/rt6+QtN2yNrr3AIC3j38B0my85QeHwNQgoBc/4LPMNL659/3rW1cB/UBo2WjOve+H/1kjH6fY3gGfDVELzkXyvQAAAABJRU5ErkJggg==",
        "popup": "iVBORw0KGgoAAAANSUhEUgAAAlgAAAJYCAIAAAAxBA+LAAAJuElEQVR42u3bz3IbZRbG4XO6JYhLsiI7WJjgpCYUZtahuP9LgPVUqMlUCKlEJpbQn5JB6j6zSBG4hVjPs+lNr77Nr96vuvPpdz9ERERkREVExvTscnI+e/BglE0bVZEBAJ+qisisvru7265u58vF26i/kvchfx9DGBGnD8+//Po6Irab5W67Ouz/zMxyiAB8sjKiqgbDz05Gk9F4GhHvfn2x/v02/hnCzKqK2eNvzi+u3s9fr5Y3UdU0baQxCMD92IXV911kTqYXj2ZXtzev52/+mxlVOfjwmD3+18VXz17+58euO7TtMDOqTEEA7s0wzEHbVsVqebNdL579+/uImr/5X2Y0VTGenD2aPX354qfq+8FgGFEqCMC924QVUYPBsPr+5YufHs2ejidnVdE0mZdX3/42/6Xb75u2lUAA7ncOm7bt9vvf5r9cXn3bZDbj6UVEs17ctO1ABQE4hha27WC9uIloxtOLZnI2226WVZU+jQHgOGRmVW03y8nZrDk5Ge+266ZxKQrAEY3Cpml32/XJybhpB4P9/g9/SgBwbKtwv/+jHQwal6IAHGsKs6oaBwHAMRNCAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEACEEQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBQAgBEEJHAIAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAoAQAiCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIAEIIgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACgBACIISOAAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBAAhBEAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIAUAIARBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCABBCAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAIQQAO5ZCDOzqhwEAMemqjKz6Q6H4fDz0EIAjiyDw+Hn3eHQ7Habk9Fp33eZ6VgAOAaZ2ffdyeh0t9s0q8V8NJ66IAXgmNZgZeZoPF0t5s1meRPRn55ddN3BKATgGOZg1x1Ozy4i+s3ypumr3r7++YvZk3Y47DsXpADc8wr2XdcOh1/Mnrx9/XNf1WTGZrV4P3/17Pp5Ns3hsI9IOQTg/iUwIg+HfTbNs+vn7+evNqtFZrQPHz3OrO16mZmXV9d9193t1n3XZWghAPdFVdcdqvrJ9OKrJ9fv372av3mZGVWZT7/74eNrpw/Pv/z6OiK2m+Vuuzrs/8xMn9AA8AkPwYiqGgw/OxlNRuNpRLz79cX699u/X/gYwoyoiMiYnl1OzmcPHoyyaaPKMgTgU96CEZnVd3d329XtfLl4G/VX8iIi4v/QlFFAYTndcQAAAABJRU5ErkJggg==",
        "sb_thumb": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABO0lEQVR42u3bwU7CQBDG8f8MhBCCBtNolJuePPsMvv8jeIWQrDRICJIw42HbGrjoA3x76XT3t9vp3j97fXvnr+FDZQbg5m4+vNYxHqpMFs3jzW0DfO1KW9YXyCDhrnm6Xz6fvg/Aw/LFsG1Z1SWnPszni+Z0PEScI86n42G+aNw8+566XiwBDDMMsASvfVnfeBIZXUUCkUFeNW7ZHcnwV4bl9RX8656EhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISEhISE+tEn+bLmCGHI+JGkXSLDu3xgt+DmQ/Jv3G2NrNuSrDANojvb61Rk7Nsymc7cR+6jyXS2b0tk2PC56rdllWSNRW7KR41F5kVPYEZb1rvPDRAZZuR1TpFuqo80/grgB3LaaVWCF5DsAAAAAElFTkSuQmCC",
        "sb_thumb_h": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABXElEQVR42u3bsWoCQRAG4H92x+YQKxtRUEwRESQkRZ4g718kRFBSKMRCtBKxyc5NivXWswl5gH+r5fabm5kH+GX28oZyROB+dwEAhDaAu0bVqHAXudVqubnjcb4YjiYAdt+b1fKjPMX+YCoQALP50+L51b3WTmc0fqjNjod9fgqAODxGHY4nl/PJUrKULufTcDyJUR0OSMi9Qwx5UgkiQXL7EEOeVctAcACC604Cv+1XtnO01skMTUXAPw4RERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERHRH6gE/ZqT038ASk5RpMn3SUMEJc+oOR1YW52/ee3XBiK11QDcEQAXiFnabTdVtxdVo2rV7e22G7MkEMBjfzDN/zwe9mY/VdVNKX2tP1fL9zKelBRmDl5qVADJUjuHeRewhEiylCu8FdX8BSrCeCEyFJkTAAAAAElFTkSuQmCC",
        "tick": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABo0lEQVR42r2SP0gbcRTHv+93d7lorLGYLFoQh1KwowQ3MVNLBymCWVWEdhDBMSbI5Ya04qgIuhQ6dIm0Gv8hOAg66ODi4uIotLRFMGLSXu5+9xyOk0tDKKHU7/R+v/f7vN/78h7w0GJm+heaAMAwWDTN+tDUUqmzefiAVQCY/WKl8ofyMrtlDwGAwSzE3/wVCqyYSXLSn8sJvU1Z0nTxBMTPAOD5GqiuxWARg727bPFXr7EnfyycMM9uWMvBXM2PUx9Lnctj0Ss/CQDWOh6rYWcnGlcHrr/ZH/LDockCs5IiuACx8B/PbdvJrp7IWXaz+tYkcgHAJHKVkP2pI64OlL7LExXatMEsRuHBACB8HxL8VKhKt96mrWSK1RlsfQ1nitZKe0x7cfPTuXBw+8ocpgpyAJEH31swmIVJ5GaKzrgeoUVFFY8qN/Z5S0Trk1JeVSvuy3evQ6ejBVbWUiSDtik4KjNJTnqzmgjrYrc1qsQqJdf5XbYG50dajz3ftXCd3qyyBgDp9XL/+yO5n96wJoJ70NTGNTr/KWpYJOfF/kT+m+4AYSm4XWnQuk0AAAAASUVORK5CYII=",
        "menu_chk_on": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAClklEQVR42q2UO4idVRSFv33+c85//zvXO4mv+BhEsLMRElQIiKKghRAtFSwsxGBlJcEUyVWEEEjQ1sbKyoAPJL4asRnwkcYiWAXR0aAxJPO69/6Pc5bFODdzR4lNNmzYxT7rrLX2OdsAkAwzARx4V/2wQc83qJuuGjvC9xbVRawdMD132MY7z9p2cfD4pbtcOTwm8aRlLeScDdMcEDI55yRnm2Z8leu1N5ffuO13JDMke3TEvi7U34eqXOqmCRDXD8P3CtpJveLb8sFvRvzhMFNb1KPQL5eajc1aXS11zX9namS5EalWs7FZh3651Bb1CDPZwZO6iXpy3hXhbnUNmNn1uGxMRS8awSR8JKf2N8rqftdeWYugCrD/0UOX4ZUnAncuGnUCAwNV7ZW16IpSAvKcA7sgvYPVMTz3sOfw44HXDwWkWV8uSsnN3NsB0iVwtmW5L+DSuji0v+DVpwJZcOa7hK4NxADc3HQF0xZuXjDGDZQe1ifw0H0Frz0dMIPTn7V8+WOiH428Y7gzIGdQJ3jxEc97L5c8cI/jl8vijkXj1PORPX3j43Md7y937OlDzrvkz78OuPdWx76h8fYLkXe+aHlmv+eWgfH1+cToo5ZhtcV8d/iZKkH0cPzDhotXPS89Fjj2bATgp4uZtz5pqcLWZbvICMCl2gxw+kdeFeH05y0nPm0AWJ2Iox80XB2L6JnzZduVVJv5sHfYUE8m26wAbh8aZ77t+PkvsToWv14Wgx6k/C8QgU3C3mHjlo/YOrizvvIm1CApZWnQQz9cSLrwZ1YVpS5J6FoKNb7yBu7s8hFbd0gWUjlqx/VKHCyU5kuzIppctEE/WtXbqp2PZrMsLQ4WynZcr4RUjma//8askRu02P4GEuZ6oCIMBcAAAAAASUVORK5CYII=",
        "menu_chk_off": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAB/klEQVR42s2UsWtTURTGv+++dxP7XoItbRrbpiAOIkI3dVF3oSJdnMRNEP0LHKQh4OBfoAhu4lKXIgbc1UUdRcRBClbra1NaafMwuffdz6EUUrDQIYMf/OAM53wczj33EAAkkaQA4MnLj8np2fHSyso2RnFQ2wBOnhzF1++b/dvXzuWDtdwPni6/nU5s6T7AK0VRjCoEkOKgkUTRGERRtA3ode76D24tXPopiZTEF+339X4IH2r1qcbmRgbnfdeQgHSwJRJBgo3jdLxWx0a2tloy5vz1+QuZIame94u1+nSjk2Vt3/NzcVydrYSRRjktzwxSCSONOK7O+p6f62RZu1afbvS8XyQpLi19qvRKv78cS5KJfn/37I2rl7/hCHr+6s2pUqny+U+ed8r942dMkgQrqJp3u86mY+tNyWgPHoJpSsamY+t5t+sEVZMkWONcIZKFIWnh4hYZAIjkPwGgFhksXGxIkiycK2T2xwgAzhfCETWQSwAwGJL+XyMBgI0jHrVwIFcAYKyNKCkKkhysb0oGwGFPTwBsSsbB+iBJUmRtRJPnxhHcSdLUuu7WZIsM3OOwFQgtMrju1mSSppbgzp4HgGfL7x5NTjXudLJf7cL5e1G5+iNxhVzl4DrY3Yi5jVj0dmYiGz+cqJ+YX19bfXxz4eLdoX3a4Z2RYR22vyEKbrJ4nW6XAAAAAElFTkSuQmCC",
        "knob": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAADo0lEQVR42o1VTW8bVRQ95743Htvjr6SuaSOkRon6gWCFYM2GX8Giv4A1/wl1wxKWrNh0DWqRSpq2IbWT+HNsj+e9e1mMkyppBNzVaPTumXfPPecMn3z5LW4WAds+iZACwExN9eMDV+VvgzDnfau9m9azJE1JAjCzsiiKdb6YX8QQPoa7AWQAe3fudXp3nK+FsijLjWkEQHFpo5l1drq7g9nkfHJ+euNS14Cc84O9g0azlS8mIU5hJMHqCzGUmwKceZfs9u83mu3hyasYw1WvXF4Ezvm9B499UptORjEGoYiQ4iAe4ilORIQSY5hORj6p7T147Jy/ahcAJEkO9vYBLvOJiJAEBQDCCuUM5QwhhykoJEVkmU8ADvb2q95qNJpZZ3fQyLqz8amIr7aFuAY9ep9Z5xHokR9z+jvKBXwTpiJulY87O/faO4PZxXuAvtpRt9fP52PSbVHCEq19O3xq7QNU0Ga2HvLoGUe/wWcwJV0+H3d7/Xx2HkMQAM1WzydpiCWqieIarX394gfrPEIsUOYoFwhL1Hbtyff2yTcIOSggQyx9kjZbvS1H9XoWyoJGADAFvR4+RdJGmIMCCuhAgW6ghR18h8YedAOQxlAW9XoGQIRSSxshFGRFTWGdh2gfIqzA6yqjQEskLet/jViAQiKEopY2hCIgCepW/oQFdB5CHKC4pQgzdB5BfHVAVQmi8tHNEo9/L3G3vIOZwUQulUnB4hiq2EoaNz1EIn8DjRW/ImIwmImaboqV96kZYAZJOf0DxQiuBtOPnCjQiLPnoAPMDN6nm2KlpgJgvc59khoNMIhHOefRMzCBeFiEKUxhEWaoNXnyC2cv4RswNZpP0vU6B+D69w9i2GTtnull4rgaF69QnKP3OZIWJIF4uBR0fPcz//oRLgUMZs4lJC9G70zVA4whTCdn/cGns/Ep6WEKn/H9r5z9af2v0HkMOizf8Ow5Zi/h6lUSmcWsffds+DaGsLUIifl4mGXtRrazzCcirsLCesTjn0APEhpAVxkNMNXYzHZW+XQ+HpIwsypGzcyGJ0eANbOeqpoZTOESJG34BlyKpLXlxUxVm1kPsOHJUdV7lUcEEGM4ef0ilJtu765zXk01qmms+DaNGqOaOue7vbuh3Jy8fnEZbNyS/WG9povZhQFZq9todpxzAAmS4nxSrzcbzY6ITC6GZ6fHdl0ct4T/5Pzv+XT0Ify9r8YvVsvZePT/wx/bPY6H//U7uhb+/wASqwB0PUM8zAAAAABJRU5ErkJggg==",
        "knob_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAADkUlEQVR42o2VPW8bRxCG35ndu+MdP46kKCpUENuQDdhAZBd2mypwFaTIX8hPSJFflDb+CXGRJmldBqYNC1FEWrJE8sj73t1JQUqwKCvO4Iordh68mLl9jh49fY7tIkA2b8xEDEDEiXM3D1yV/hRClNatdj9oNL0gICIAIlKXZVmkq+WFNeYmbgskAHV3vuh0d5T2TV3WdbUOQsxBGDU7vbg/TObn8/PpVqhrIKX0cP8gjFrpam5sAjDBERwEQlTXNbDUSvcHozBqn568tdZc9fJlECil9+8+1J6/mJ9a5xjCNiUIvDb8NrFmm7IY69xifqY9b//uQ6X0VbsGQEQADffvAZSlc1YeTAa/K199L70n8PsgoF5R8pqmL2n1jlSUpUnUjIf796bHbwCIQA1G9wF0+ntxb5gmH1j5sIX0HsvXP2HwDF4M1mAffozOA9n9Bq6iZEys6yprdXass2WeAqQGowOl9e7enSJbCphsLr3Hcvgz2IfNIW69R4iFLUHA8BmcpdkrqNDURbMVp8uZOMcAolZXe4GxhsTC78mDH+EMXAVSIAIuH1IAUKZy5wfpPyGbGWe1F0St7mbYjUbT1CWBYQsZfYtwF64EMT5RBAiI8eV3IEUipi4bjSYAZmI/CI2piBx0A71DOAsQbiti2FJaBwj3yBljKj8ImZhBRCDnHMRBt8TvQyzodhAI4qAjBLsQ45wQCLSdn/4ryzbw2kmGiECYGSDYnMzqlulcR7gS9QLEzCwQiLATV5W51r5AoV5hOQZriLuVIg7sIZ8gOxHytPaqMnfiGEBRpNoLBA7sYfIbTAFSN0XxEUjT5CVsLszaC4oi3aw/W81NXWqlhX1avaOjX+GHELmRS+AMGm06/ZPe/y4q0qxNXWarOQA1GN0X50Dc7e+V+ZJUQMsxrEXvEMqHWIhs5sI+dEjv/6A3v0Ac4NrxYHY+LdLl5ooQoSqyRhgFjVZV5aQ0zV4hGZMfw4+hGlAexCL7h45e0NELiHOgKIqrIr04PV5vjx49fb722VojALI0IVZkCxAj3EMwABGqBPkJbCEqFJEoagM4OfrLWrNpH4wO1t+OiEuTWdiMW+2eqUsLFlKoE8omyKdSLwRK2NNKtTv9qiymx+NLsdG2Ia01k79fr1UbbVRbi2xU62lPe4E11cWHyWdUu76T8/PJcnH2kfzVWv5lniWzs/8vfwBkjVnMTj/3O7qW6F+UX+ea8GlwFAAAAABJRU5ErkJggg==",
        "ico_system": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABlUlEQVR42q2TMW4UQRBFf0+P18a7gCwhGckHgAgBB0DESFzAQuI+cAKusCGBBYHViIDIoQMICJCwxODd3pme6enume75DhZbC9gErF9Y+r/0S1UF/AHJjKS8pC5JZvgX0+n0wmit3XM9n7Ydn9Q1dy/T/IZSKgeAn4vmsYvpbWWD6bnEhoG+S++/L5qH52n+ig0Ap7p9EWIyiWTtEnXlSl3559q41zbEme9iPC3b/VXP+cxi0YRH1ve28ZHzygXTxkEbP39zdLQBAF+1vm3b7tCF3mtdPyApSGZQijkA6Mq/G0jOyrafV24wbaQ2Xp8Yc0dxqTkuiol1fTEr3Yfl2Ms6rOVeZYMpm26YV25YbfCtLHd+JR0BwKx0rxrXD0XT3AWADAC6Id7b3h7dTClRCCGuWNJAUkiJg/FWLkaU9y8arEMGAKMs/9K2XS2lFCR5lVYIwZTwzPrITqTPAJApxXw8Ficp8tOt8YYgmVZdeZZJReZCiO64KCY3NvOXPsSPu5PJD6WYr7/GtQ/pWk75Wp7pf9/5DEXYw/ojAlF3AAAAAElFTkSuQmCC",
        "ico_light": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAB40lEQVR42pVTO27bQBScR9G/IC4M5BT2CawUjgu3duUune0YSOdcQE1yAhc5ggGV6RN2agIDqdkQSBeIy8/K5K5IWpNCS4JSlACZhsu3+z4zOws4kPRIDkiK+99Oi/pTnJmzdt99uzMbQXIAAFNynyRVXt67uN8W6cNrg0lhz1VqbkTkGQAM0ORF/Y0iP1xHisgi0dVJlvHAFZWuo9LmliQzXb1zdLx1emluP5BkOjOn/Wk7fkqb66kuLgDgcjwelBWHZcXj0chNmZuHOLd3/RyQFJJeEAR+21Gp+ZGdNxNTk6Ymbd1MYm0P2/0gCPyNmpDciqJoV+XmcSmgqVVuard+DMNwh6S/kpRk5j3J78nMfgaAX6p8beoFVW7rRFsm2lLltl7GqiEApNpckfwYZ+bMx/9AGgGABeQtgDci+IOCH4bhzt8oRFG0S3KL5B7JlyS3OxH7gsTaHtq6J+K8mSg1P/qX+zwAiHN7l+TmAQBGI3plxeOy4vByPF66UxcXSpvrdQ8MACCdmVOSdGYZbDCS50xGpc1tl9s+jCzjQaKrk/6DibW5yp6qrz/Jvc4jqblJCnu+YqZ1Ou1dq7y8J8kpub8ydg9+L1EAeCLyTNLF5EtWNvrVC3/uji1cEYrIAgB+Axll5iSjC/krAAAAAElFTkSuQmCC",
        "ico_grey": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABnElEQVR42q1TzWoTURg938yYTpOSRGmIDAiShRSE0geQYh+h276ALyDduXJX7AP4Ctl03UWJLyEUF0GQDIaEyeRO5ubOzdw5XdhKq6WI6YFv83EO3/n+gD9A0iPp35P3SXp4CP1+/7cwy9hVlvvKcj/L2L2P81cFABjPFnvGunNtK95A24rGuvPxbLF3m3vHNgBMUn1kbFnqwk0TVZwmSr/5FcWpLtzU2LKcpProtuamZ0mSbHdZrEyu7cVoxDoAKKU6SqkOAIxGrOfaXiyLlUmSbJekkPRkMGBwcCDlNF1+CWv+6x/5vPfUhfVa/ck7AC+vTX63evV55hv9otEaGuu+brc33w4GDAQAxovF84a/EZui/LTd3jxOlPnAiq8gkl7bbIsn3541w4/TdHkSbgTvc1dE3a2tnx4A1OjvNMJARHgWx6rDCj2IzAXwBfAhMmeFXhyrjgjPGmEgNfo7APDwXv8BHgBYcZe5KUnKYRQ1J+JhCLJFwBFwIFviYRhFzQkph7kpacVdAsDaQ1x7jesf0qOc8qM80/++8xV3patnCv4eMQAAAABJRU5ErkJggg==",
        "ico_dark": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABkklEQVR42p1TvW7UQBj8PtsB6xChjbgyUqCDUNCSAokHoE3Dm9DxFLzAVVGqdJeXOFEjCpTE59v17Y/3dyhwEDpdbMGUuzuzs/PNEu0AQAGgpP/BYrH4QxTCHgthjwdRniQvl8uKiOh2o059TBdSu58b5V7fuxol3x+4a8258UkCwFraz8NeOUkGwBvlTnUftOojtEu2Ve4VAJ4SKK6vqWBmIOFL/biaORfgXDAymO/MDCLKYwJMRKQ15pH8N4CfMHOBnIWBO3l+eHgHgAeh/Q6IiHyOL2azR09zzkgppbquntVUvxzSHw2w2MmDAdBBVXDK8RMzY7VaTXdCa8yldp1QPq+lzW3Xpz6k1Aj7fhA+AFAOF/DO/FEREbWyv8oAGmHCWtq8NT4rGxqh7Id/HmMjTGiETVsbYfqEdtt/vW3NOwBHNzfqaLRILqYuAxDKoxEmrqWNGb/Rh/hj0/Ufh6cUD1X5jY3pUmrXBQA+A512rfXpohH+7Wi1//5MWuu5DTizAWda6/mu26lMyj3r5T7yL8P8dV2OpUOFAAAAAElFTkSuQmCC",
    },
}
LOGO = {
    "dark": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAAByElEQVQ4jZ2TwWsTQRjFf7NZzWq6iwStoTWpiUXtwRIVrKgHEaKgPYWC4MGDePDiv9BD/4QePEvBk3gQvIhF8KLQXoo9RA+2UjUEYjEbu9l1J8nnRWK62VjwfXyH4b3vMfNmRgHk8lMlERaAImDxbwTAmlLMb21WXqlcbqrUVfISUHsMRiGGqBuJESf9BMhG2f3WCCcvz+HWNum0wzgDJcikARQRIdqFmTLnyvMUZsoDXF+fNQSxhL+FEq4UbTCShBowksjwskwR6e1pn6l4MJflzuwJFt+fJwhh9HSJpDNOW7f48PoRuuXuOodJn4HWwtKbgyQvPqRpnwENqcw0qcw0ANX1ZbY/r+wOIjNWECKwDo2Tv3Sf7IW7fFlZ4tvaM9p+k9aPrYEkTWFgHr/xlZ1GjVDDTqOGW12Pu4U/BjJoANBpC6GGbgeGaSCSQT9+eS5hCJg2wzQAhogQ1169gtbg5G/hTFzFSp+K1anDR7M+Q97/8ZuPsSeu9dYbz2/jVd/1S4JEKuXMAsfiDNxPLwi974RBk1a9gvvxKdL2e7yCVZUeHSspUf/1mTDkesL3fm4csOy3GEwiHAHMPQYDFKuqy73tenX5Ny3Y8ACml1uuAAAAAElFTkSuQmCC",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADkUlEQVRYhb2WTWwbRRTHfzO7jl07thOa1DWBVtnitnyLj6iAUC8ISqQmQpUKKAgOOVZwoQcqcYnIAYkDFw5IhQsHRItU0QNFgIKEqIQ4VKgFKWmS1rQpNnLqxDhpGn/NDgfHTt3geHeT9j960qzmvf978+btmxHcAsuyohW77YhGvALsAaJsDvLApEB/Y8rSp8lkMl9bELXJ/b17X9I2XwJdm+S0Ga7bWgylZybG6gGsOD8DmHfYeQ0VW4v+9MzEmLAsK1pSvkvc+Z3fjtmATyWMYDj2LjBwl50DhJSSeSMSvedjoMeNZeyBp3nxyHH27h8il55iaT7tLQRBWIpqtbvCvsMjhLclCG9LsO/wiDfnAJo9pq11xImuEKB1de4Px1Bqda5rC+7RIZ1q7n9itSUou1E2AomGVmJKwdGhezGlAA1KNYoTjqbcmubpCwYkjydCDA9u56kH2/l8tI8TZyU+Q9V3roVJd+LZBrsb2SvczDkrzJaNR2vwBTsA6Ort4+H2A8wsB+s1gBHkueEvGm1sxbmTR0n9ccZBAOsU0M1lxW9/LlCwDrArcYXPkm+jtNGSFAx6HhskdeHblprSyVGlJ3/ldOoQJWWgbOjy/bOmEG+XzPRZR2UgtvdYjv6hSPwhIvFHeHRHmdE3JR9dfJ+FchRVLjDx/WiD7tLsFLlrvzuhxVynBhuwkB4nUJjmtYFe4sEuXoj9wOlrh6iUS/x97oQzkv+B1DgfmfkSwx9M8fXlg5z861WKFZOKjQuGtcNxBmpQSnPq8ssY/uq3XesDHmF6sa7YAlb6QLUfeI/A9GKqFAi1Ot9AAtbvA81QKRURvpUP6ccLRw2OL6NbUVzK1e8BGz9mcKv3ALxU7o3MRMNl1Ll7wPNfYIRC0RG3UQujjYjVj9bV7Lf3PI+/Yyf+jl2E4n2Y/k6KuaQzru7YDtcHKIw2dr8+Rlt0Z1Od1M/HmB//qiWX1Frntda4EbtS5OqP71AqLDa9C7bEn2nNhc5JYNJtBgCWZ8+TPDXIwtVf1jxQlNLkL33XkkNoJsXW7vuOCcGHXoKowRfqIRB7EsMfRduKQvYCxbnxlnYa3hOdnVZUmqVpoHsjQbiHzghdTMhcLplH2kOgKxt63LmTMpI3stnsogSYy6THkLofmL0LW88g6Z/LpH4CqL+vlpcWk1sCvuMaMw+EgXYgsElO/0VwXtt8Iim9NXc9c7G28B9NbWHLyQXHyQAAAABJRU5ErkJggg==",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEcElEQVRYhc2ZW2wUZRiGn//f2e1hd6HQbqHbDViQo8hJEKliTCAapMZEU1QSjXiIJt7prRdecKteGUIiJJKoUaIXNZ4uPFxQBG8MFrABbEq7LK1btrCz28Nudz4v2t3abrUzO9PgO/mSmX9m3n33+/75/nd2FeVQK1rWt1mWaleKVqAJqJ3jOi8wgpBAcUZpOdXX0/01IDPE/PMg1rJusxL1IbBzgQTNA/WraHkl3tPdVRop7sRWrt0P+nMgdEe0TcNUivb+3u7vYUpgrGXdZizVyZ0XV4SpLNXa3//HBQ0oLDkGEpos//8iwqKs44BS0RXrn1BIx8ImpEIoq81QyEG3PM0bH2bVzgNkUze48MMJciNpL+SBqHYDZLcbjujGPex9/Rioyeetcc0uvnvvWU/0gbRqRDW5mS53bWvDEoVlgWVBw8pthJbGPJqKKmoIluMmrBTIVDvV/moK1szzvkANMrPfVoqgdnpHdUDzwKZw6dgSStkrhpdwLHDLmiD33zMtUKxygeJJ8ooCRbAbCuHFtgjte+sJ1WgQwbKgMCuccM4Xhp0vu3J5Fc88GuGxXXVsaJmcsr98tJvOngjnc9UMzCrrqocOk8umZoxNjGfp/62D7HDcUQZVU+xuWwWprdY8srOBd9/aRDgwwpeJQ5wbfpDMxCLbH5Yfvc2P7+9nzEzavscXDi95xxb5hDAka2ncfpjRQg1fXH+O8UKVo4ppoxpz8DLpxCXbAm2VuIiR4etcSK0nVzBKT6tf58lbftsc5lCvowbkCy2yl0GAiVyWZDIJjXuYMCKIwFPRz+jJrCZn+f8ze6PmX1z96QNudH3lQB6o5dFVFTWFmiofB/c1cOSN1VxK38snvc8zMNYEQOfR/WQGL1dCWwbHfbCIxSEfsWVV+JRF2DBZGhiabtQe9kGj0iXpxs1xjpy4xpqte+i49Sa3cnWlczK1eYGKM1jE0TM7SI3VzVxJvFA2BcMtW3rMT2D2+uthmQ23TCLlBkFKfsk9HPXBuVCYw8F4Jw8Mt9ajkB8t84NaV3lmaQy3BPmxTFkGjZp6t7QlaLeufHS4t8xu1TZt9+wF1JEfnCuyg7+XGdb6jYcIBJs88YMqsmyFq8mitI8NL5wmEI7OGLfyWcy+0+QyCbT2MzF+m6Guk+QzA8743QoEiGx9leWtb897XS6T4Mqn+7DyWdvcWpCR4tJU6ZY8fxzz+rmyUs8OozZKsLnVCXdWIyTczmSxCvR98xLpaz/PKzKfTTrhTviCwcU7QLbYzvm/QArjpK92MJa6gi8YRdc0IrOewdTFk9zu/tg+p5IO1bCsuQ1RzlykDWh/iEDdanyBRYhY5NPXyGccvjAJBxSg6iOxTsDVbzSeQzh3cyi+WwNiaV4DMb1prZ6EKYZ+GRANMDwY7xKl2wFzAXNiF6YoeTo10HcRwFccHc2m/6yuqvsKJfcBsTsiTXGWgu/J1FD87PTQHJctaWh+XClpR2gFmlnIvyEgjnBGtD41nIx/y2SNS/gbEzJk8NLViAAAAAAASUVORK5CYII=",
        "64": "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",
        "256": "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",
    },
    "light": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAAB10lEQVQ4jZWRP2tUURDFf3Pf2+wSowQ2oMEFC4NrY2ERsNDC3lZr7bIo+AH8CoqgiDZiZaNFKhEblQgiKBISYUmKYCGuoFlNNuv7O3cs1s3mJS+CB05x58ydOedeALq9uBUl2VKaa5yrt38xzTWOkmyp24tbDC/nql69t/9hruq7vbjlxkLXAhEz2MmtGOY/5GzFxfqQIDIWuLkwFHdiUCji2ceMOy9S0tS4eKaytwEInWs6w6pmxoge/faWKPH4zBMlnqK+g1g1BNg24DOS9iM22/O012+ieYPXn1K+riu1MeHy+SqHxqXoYpQJkAqfJ69wt32M9xvTgLK8piyvDeSzzYDTx0dxzED6UWrOucLUzk/l8auIJ29iLp2rcWG2xsS40KgHhT7v/S4Hf3FkMqA+IfjMU58Qmo1we+NOmEE4fJA98Ibmivl9dMDMyh0AHKgJmikbvbxUHzpwxuAXdnNmOkAz5fm7PgtLEatfstI++bWZxC6QatmGa7e+s7D4e/v88MZhZk/WRinVkjBXW604OVU24Pb1KZ6+7LG4EiMCM0crhTiZtxXpdONWLZR7IiJlQ/aDmVk/za8KQOdHvxUGMheIayKUxhndJFHzK4nqg8bUwft/AAttco7PfnBDAAAAAElFTkSuQmCC",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAAD0ElEQVRYhb1XT2hcRRj/zbx5+952m2yjiZsmpqErsQfLikLFgtqAevCgEgQFwYOhB0GERsSDl1pPQlorFm+NilI8CIFCsV68FIJUKaWx0kOjK1mT3WZjtt3N7r63b2Y+D5v9E90/b18bf8OPN4833zfffN/M981jaEIqXThi2/xYSBiJkGnEGGMR3AMQUdH11K2KVNccT3+674G+S/8ewDLZwumi493WmmgnWSx5uXQ2f4qIWN2ATLZw2pPK2+nJa/Sk8tLZ/EkAYKl04cjAgHU+HBLRe+Fuv3AqKreeL78kQhY/FjZFFPR/Tg/YpjFgG8a7whI80evci8saJy96AID3XjCR2McDGWGZPMFNIWIgoBfOXqggmVFIZhRmL1R6km2mIYyYYBwRfx4gANWNm72jQZoa/UDrBwzOdnOCv6YyC403raG3SFr71NC6cV/uUhL6+hlASYAA0gRSW9QUOAQgQNT6LSHLoNyv0De/Af19FdkfZ7A+9DoMFYfWNgDA84BfluQ2sbFBjtie7huTAAh0soAAEMPtEhAFcDUpMX/ZQcmh+h4oOsA7Zze3iXEOnHgtgucSZlcLOntAhIGhQ/h68wAmCxmcWPoIkkSTda2hFPDDFRfPdjGAAPCmpbbl4xM25laOoqI4tNZ40Pqzvgnb8YmHja56AYAVihUSonu8bq5I3PhLIuosYmz5ON6+/hk2vPtghYCZl7cXzYeGBRL7RRtNDUip0X3UFiZGBSYGc6ArX0HZy3h1+DucTU1DMBNTh22/av4DTgT4ZmgIePIMvlydxufJo3AlhybyL9+Cvj1QBzNwbuUNkKrGsPYMiuop6FGHkgStNQBAq97la6jmgY6JoA10Iw9AB5BvMqFzHmgDkzdc77rBi1E1DwTI3/27qH7ey67CRl4FrgU8iNzESKhRjBTh4uVy4HrUuRa0wdMJC9//1Mj/p77N4UaygvhI9VDt32ti8rFwd0UEsI28Q8Lo7UpV8QhTH6witSbbjjn+5v14ZXJ3Rz1SaXCtqdir20yT4eO3BhEJsW2haObPv3UPiyYUuNKUCRK8g3EL5z7ci8OP2NULShNBhOcPRbrqkJ5aYytrhfnILmvKt/9bIL0usbjkIl9U4JzhYNzCgfFQV7nNkjvP/lgtPNMXNs6bQuy5GyN6hefJXKksX+Txkb5LZcf9QpGWd3O57KVJraTjVubGR/sXGAAQEUtl7syGbXtaCDawoyuXKuc4lbmx4ej7jLGmP1QAv6/mn7IEmzE4f9TgLAbGOp8jvyDalErdUpquaYlPxkf7F2qf/gEY4fQdbhnXngAAAABJRU5ErkJggg==",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEsUlEQVRYhc1ZXWhcRRT+Zu7cuz/JbjZtkzQbkixWfNC2QSli9c1C/XvwzQo+KGpfFMWi9kGxKtgK4oOgFITSFsHUl0JLXxQKfbCoLbRW2kIRQn7W3W3a/O2a3Xvv3pk5PiSbZLNpcm/utvWD83Bn5p755pw5Z86dy7AM2exEjxGxDglhbI+YRloI3sYYIsvHNQNEcKXURddTeSnVX9JxP+rr68jf8YXcePHzyaI9qrQmTXRPRWlNU0V7JDde/HRlcrdKxxxXlrUmup9iO145d6t0tMFyc+Q0/R/Edqrl3HjxAACwbHaiJ55sOZ9KRDLN213hMV1yxiql8k7BLOtQW4uVAd1vSvVItUb6HFceFKbgA2AsFL8LQwpnr2tsTjK89ISBRJSFZ8gYTNMYEJYpusPouTCksH+wurDASyMKh19rTlayBE8LYbA2CmG+s1cVtF5UcHVUIT9F6G4Pb0Vh8DbBGFvHcgnAHAHb1dBa1/Xa3mJ/GDDGonxusgCibNDtiwvPRATS9RJY5yrCiYAgoievQd26tNimGwkSUSCdqwkPZnSCGvoReuQUyCvPtaxkwSamLFEz5qooZ6GHT4Jy50DFGwCA0undGDZ2gU/tBultdcNPnK8i1VK/B+MWwzOPmuhu928TAsBKsy5FLLH2aGnDy/+K0m+fIcFncPifd/DL9LOY8dp9T5iMMQzuS2Bj0h9JtyohakzXhIjhBj2NM9k8BhJX8NPNl+c7/PuzWCb8/rfECzss3+/4MN0iNrdzXJ59HK4WoPnkafEqqtr/hL2bgqUfPhfN/kJqU4LhzRe3YAw7FwJib8/3aGGllaN5iWxoYXjruSi294sAYQyw4r8uWZYRaFUAAGmDRk9B/nkIF2d24JvhdzFm9wEABj9MYUv3OnQuQ7WqgqaZJfBKQCUPDoWUMY1OqwCtG0+VsBA1DwdGtAvY+j4uXy3gk+tvYKK6EbWAqXkoLAgBg2QlnHHew23HRF003/NEvQps1QrSTl0bgZrCcc6CYf2xUCAs1dwsH1N4F9cKhvrGsFoX4f8kuQMs0UjQkc1xMQAIhNyE8UgjwamiAsgMxwwACOBhS8reTjFf/y3KlaFq00rW9SfqeTzcbzYcayfPzeLmlAyrGgDAJmccMs31H0tKA8/vz+HmZD2hWJTjyUei6NpgQEpCIm5gz65WdLX7j0vPU2CTM3YoggDww88lfH1ies1xmzcYOP1lGrGoP8d5ngInIjcUOwCv7E7isYcia1Y0hQmJP677n45ADpeKiqE/bBjw7b5OPLU1tnbZleS+9SqJIpdK3/nCMABaYxzffdCFr97uxLYHLHA0ktuzK4HtD/r/DPeUyrOx8dLxZDzyKlgT7lOWoOxoDOc8zNoanAG9nSa6OwIcXEQold1jLJud6DFisfPxiJlpKsOQqLjeaHW2spP39m7KKU8e96SqNCu5hhVPqkrVkUcymY7Cgl9HCjNHW6LWHiGM+N2zy9qQUlUqdnWwP53aCyy74RktTB8whfl6LCL6m3H5EwwE25Wj0lNH+tJtX9RaG1iMjd1Ok2kdNDgfMDhPM4OlOO7ObwgNuNA07SldIK2uaNf7OJPpKCwd8x9kBwuPv70R4QAAAABJRU5ErkJggg==",
        "64": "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",
        "256": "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",
    },
}
# <<< generated


BASE_SIZE = {"card": 40, "popup": 24}  # size each rounded piece asks for (24 px unless listed)


def pick_font():
    fams = set(tkfont.families())
    for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Inter", "Ubuntu", "DejaVu Sans"):
        if f in fams:
            return f
    return "TkDefaultFont"


def system_prefers_light():
    """Read the Windows / Mac light-dark setting. Falls back to dark."""
    try:
        if os.name == "nt":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 1
        if os.uname().sysname == "Darwin":
            import subprocess
            out = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True)
            return "dark" not in out.stdout.lower()
    except Exception:
        pass
    return False


def setup_theme(root):
    """One-time setup: fonts, rounded pieces, layouts. Colors are applied by set_theme()."""
    if IS_MAC:  # Mac Tk counts font points at 72 per inch (Windows: 96), so text would look a quarter smaller
        root.tk.call("tk", "scaling", 96 / 72)
    F = pick_font()
    root.F = F
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=F, size=fs(10))
        except tk.TclError:
            pass
    s = ttk.Style(root)
    s.theme_use("clam")
    root.trees = []
    # images are created once and recolored in place when the mode changes
    im = {k: tk.PhotoImage(master=root, data=v) for k, v in IMG["dark"].items()}
    root.round_imgs = im
    root.logo_imgs = {k: tk.PhotoImage(master=root, data=v) for k, v in LOGO["dark"].items()}

    def el(name, normal, states=(), border=8, padding=0):
        # border = how much of each corner is kept round; padding = inner space (styles add their own)
        # The images are drawn big so they paint fast (see tools/make_images.py); width/height keep
        # the size each piece asks for small, so widgets are no bigger than before.
        size = BASE_SIZE.get(normal, 24)
        s.element_create(name, "image", im[normal], *[(st, im[k]) for st, k in states],
                         border=border, padding=padding, sticky="nsew", width=size, height=size)

    def button_layout(elem):
        return [(elem, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})]

    el("Round.card", "card", border=12)
    el("Round.popup", "popup", border=11)
    s.layout("Popup.TFrame", [("Round.popup", {"sticky": "nsew"})])
    # rounded scrollbar handle on a plain track (no arrow buttons)
    s.element_create("Round.vthumb", "image", im["sb_thumb"], ("active", im["sb_thumb_h"]), ("pressed", im["sb_thumb_h"]),
                     border=(0, 7), sticky="nsew", width=12, height=24)
    s.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Round.vthumb", {"expand": "1", "sticky": "nswe"})]})])
    s.layout("Card.TFrame", [("Round.card", {"sticky": "nsew"})])
    for where in ("bg", "cd"):
        el("Round.btn_" + where, "btn_n_" + where, [("pressed", "btn_p_" + where), ("active", "btn_h_" + where)])
        el("Round.acc_" + where, "acc_n_" + where, [("pressed", "acc_p_" + where), ("active", "acc_h_" + where)])
    el("Round.ghost", "ghost_n", [("pressed", "btn_p_cd"), ("active", "ghost_h")])
    el("Round.tab", "tab_n", [("selected", "tab_s"), ("active", "tab_h")], border=9)
    s.layout("TButton", button_layout("Round.btn_bg"))
    s.layout("Card.TButton", button_layout("Round.btn_cd"))
    s.layout("Small.TButton", button_layout("Round.btn_cd"))
    s.layout("Accent.TButton", button_layout("Round.acc_bg"))
    s.layout("CardAccent.TButton", button_layout("Round.acc_cd"))
    s.layout("Ghost.TButton", button_layout("Round.ghost"))
    s.layout("Tab.TButton", button_layout("Round.tab"))
    s.layout("Seg.TButton", button_layout("Round.tab"))
    s.layout("Tile.TButton", button_layout("Round.btn_cd"))     # Choose your Workflow tiles
    s.layout("TileOn.TButton", button_layout("Round.acc_cd"))

    el("Round.entry", "entry_n", [("focus", "entry_f")], border=7)
    s.layout("TEntry", [("Round.entry", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])

    el("Round.pill", "pill", border=11)
    # a small rounded accent label on a card (same piece as accent buttons), like "New version"
    s.layout("Badge.TLabel", [("Round.acc_cd", {"sticky": "nsew", "children": [
        ("Label.padding", {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})]})])
    # the folder bar under a list: a rounded field-colored strip (same piece as buttons on a card)
    s.layout("FolderBar.TLabel", [("Round.btn_cd", {"sticky": "nsew", "children": [
        ("Label.padding", {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})]})])
    # the header row over a list ("Current name", "New name"): the same rounded strip, as one bar
    s.layout("HeadBar.TFrame", [("Round.btn_cd", {"sticky": "nsew"})])
    s.layout("Pill.TLabel", [("Round.pill", {"sticky": "nsew", "children": [
        ("Label.padding", {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})]})])

    for sfx in ("", "_bg"):
        s.element_create("Round.check" + sfx, "image", im["chk_off" + sfx], ("selected", im["chk_on" + sfx]),
                         ("active", im["chk_hov" + sfx]), sticky="")
        s.element_create("Round.radio" + sfx, "image", im["rad_off" + sfx], ("selected", im["rad_on" + sfx]),
                         ("active", im["rad_hov" + sfx]), sticky="")

    def check_layout(base, ind):
        return [(base + ".padding", {"sticky": "nsew", "children": [
            (ind, {"side": "left", "sticky": ""}),
            (base + ".label", {"side": "left", "sticky": "nsew"})]})]
    s.layout("TCheckbutton", check_layout("Checkbutton", "Round.check"))
    s.layout("TRadiobutton", check_layout("Radiobutton", "Round.radio"))
    s.layout("Bar.TCheckbutton", check_layout("Checkbutton", "Round.check_bg"))
    s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])


def set_theme(root, mode):
    """Apply the light or dark colors to everything, live."""
    C.clear()
    C.update(PALETTES[mode])
    for k, img in root.round_imgs.items():
        img.configure(data=IMG[mode][k])
    for k, img in root.logo_imgs.items():
        img.configure(data=LOGO.get(mode, LOGO["dark"])[k])  # grey uses the dark-mode logo
    F = root.F
    root.configure(bg=C["bg"])
    s = ttk.Style(root)
    s.configure(".", background=C["bg"], foreground=C["text"], fieldbackground=C["field"],
                bordercolor=C["border"], lightcolor=C["border"], darkcolor=C["border"],
                troughcolor=C["card"], focuscolor=C["accent"], font=(F, fs(10)),
                selectbackground=C["sel"], selectforeground="#ffffff", insertcolor=C["text"])

    # frames & labels
    s.configure("TFrame", background=C["bg"])
    s.configure("Card.TFrame", background=C["bg"])        # rounded panel sits on the window color
    s.configure("CardIn.TFrame", background=C["card"])
    s.configure("TLabel", background=C["bg"], foreground=C["text"])
    s.configure("Card.TLabel", background=C["card"], foreground=C["text"])
    s.configure("CardTitle.TLabel", background=C["card"], foreground=C["text"], font=(F, pt(11), "bold"))
    s.configure("CardHint.TLabel", background=C["card"], foreground=C["muted"], font=(F, fs(9)))
    s.configure("CardWarn.TLabel", background=C["card"], foreground=C["yellow"], font=(F, fs(9)))
    s.configure("CardSection.TLabel", background=C["card"], foreground=C["accent2"], font=(F, fs(9), "bold"))
    s.map("Card.TLabel", foreground=[("disabled", C["muted"])], background=[("disabled", C["card"])])
    s.configure("Line.TFrame", background=C["border"])
    s.configure("Muted.TLabel", background=C["bg"], foreground=C["muted"], font=(F, pt(9)))
    s.configure("Done.TLabel", background=C["bg"], foreground=C["green"], font=(F, pt(9), "bold"))
    s.configure("Title.TLabel", background=C["bg"], foreground=C["text"], font=(F, pt(18), "bold"))
    s.configure("Sub.TLabel", background=C["bg"], foreground=C["muted"], font=(F, pt(10)))
    s.configure("Section.TLabel", background=C["bg"], foreground=C["text"], font=(F, pt(13), "bold"))
    s.configure("FolderBar.TLabel", background=C["card"], foreground=C["text"], font=(F, fs(10), "bold"), padding=(12, 6))
    s.configure("Tagline.TLabel", background=C["bg"], foreground=C["accent2"], font=(F, pt(9), "bold"))
    s.configure("AboutTagline.TLabel", background=C["card"], foreground=C["accent2"], font=(F, pt(10), "bold"))
    s.configure("Badge.TLabel", background=C["card"], foreground=C["on_accent"], font=(F, pt(9), "bold"), padding=(12, 4))
    # the safe-cancel prompts: compact, and their text follows the Aa size like the rest of what you read
    s.configure("PromptTitle.TLabel", background=C["card"], foreground=C["text"], font=(F, fs(11), "bold"))
    s.configure("PromptNote.TLabel", background=C["card"], foreground=C["muted"], font=(F, fs(9)))
    s.configure("StatNum.TLabel", background=C["card"], foreground=C["text"], font=(F, fs(14), "bold"))
    s.configure("StatLine.TFrame", background=C["border"])
    s.configure("Pill.TLabel", background=C["bg"], foreground=C["yellow"], font=(F, pt(9), "bold"), padding=(12, 5))
    s.configure("Summary.TLabel", background=C["bg"], foreground=C["muted"], font=(F, fs(10)))
    s.configure("Warn.TLabel", background=C["bg"], foreground=C["red"], font=(F, fs(10)))
    s.configure("AboutTitle.TLabel", background=C["card"], foreground=C["text"], font=(F, pt(20), "bold"))
    s.configure("AboutBody.TLabel", background=C["card"], foreground=C["text"], font=(F, pt(10)))
    s.configure("AboutFree.TLabel", background=C["card"], foreground=C["yellow"], font=(F, pt(10), "bold"))
    s.configure("AboutLink.TLabel", background=C["card"], foreground=C["accent2"], font=(F, pt(10)))
    s.configure("Update.TLabel", background=C["bg"], foreground=C["accent2"], font=(F, pt(10)))
    s.configure("Check.TLabel", background=C["bg"], foreground=C["accent2"], font=(F, pt(9), "underline"))
    s.configure("CheckBusy.TLabel", background=C["bg"], foreground=C["yellow"], font=(F, pt(9)))
    s.configure("CheckFail.TLabel", background=C["bg"], foreground=C["red"], font=(F, pt(9)))
    s.configure("CheckHover.TLabel", background=C["bg"], foreground=C["accent"], font=(F, pt(9), "underline"))
    s.configure("CheckOk.TLabel", background=C["bg"], foreground=C["green"], font=(F, pt(9)))
    s.configure("UpdateHover.TLabel", background=C["bg"], foreground=C["accent2"], font=(F, pt(10), "underline"))
    s.configure("AboutLinkHover.TLabel", background=C["card"], foreground=C["accent2"], font=(F, pt(10), "underline"))

    # buttons (the rounded image draws the shape; background = whatever is behind the button)
    for style, behind, fg, font, pad in (
            ("TButton", C["bg"], C["text"], (F, pt(10)), (14, 7)),
            ("Accent.TButton", C["bg"], C["on_accent"], (F, pt(10), "bold"), (20, 8)),
            ("Card.TButton", C["card"], C["text"], (F, pt(10)), (14, 7)),
            ("CardAccent.TButton", C["card"], C["on_accent"], (F, pt(10), "bold"), (20, 8)),
            ("Ghost.TButton", C["card"], C["muted"], (F, pt(10)), (10, 5)),
            ("Small.TButton", C["card"], C["text"], (F, pt(9)), (10, 3)),
            ("Tab.TButton", C["bg"], C["muted"], (F, pt(10), "bold"), (16, 7)),
            ("Seg.TButton", C["bg"], C["muted"], (F, pt(9), "bold"), (12, 5)),
            ("Tile.TButton", C["card"], C["text"], (F, pt(10)), (18, 12)),
            ("TileOn.TButton", C["card"], C["on_accent"], (F, pt(10), "bold"), (18, 12))):
        s.configure(style, background=behind, foreground=fg, font=font, padding=pad,
                    borderwidth=0, focusthickness=0, relief="flat")
        s.map(style, background=[("active", behind), ("pressed", behind)])
    s.map("TButton", background=[("active", C["bg"]), ("pressed", C["bg"])], foreground=[("disabled", C["muted"])])
    for style in ("Tile.TButton", "TileOn.TButton"):
        s.configure(style, anchor="w", justify="left")
    s.map("Ghost.TButton", background=[("active", C["card"]), ("pressed", C["card"])],
          foreground=[("active", C["yellow"])])
    for style in ("Tab.TButton", "Seg.TButton"):
        s.map(style, background=[("active", C["bg"]), ("pressed", C["bg"])],
              foreground=[("selected", C["on_accent"]), ("active", C["text"])])

    # inputs
    s.configure("TEntry", background=C["card"], fieldbackground=C["field"], foreground=C["text"],
                padding=(10, 6), insertcolor=C["text"])
    s.map("TEntry", background=[("readonly", C["card"])], fieldbackground=[("readonly", C["field"])],
          foreground=[("readonly", C["muted"]), ("disabled", C["muted"])])

    for w in ("TCheckbutton", "TRadiobutton"):
        s.configure(w, background=C["card"], foreground=C["text"], focusthickness=0, padding=(0, 3))
        s.map(w, background=[("active", C["card"])])
    s.configure("Bar.TCheckbutton", background=C["bg"])
    s.map("Bar.TCheckbutton", background=[("active", C["bg"])])

    # tree
    s.configure("Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                rowheight=round(28 * BASE_TEXT * TEXT["factor"]), borderwidth=0, relief="flat")
    s.map("Treeview", background=[("selected", C["sel"])], foreground=[("selected", "#ffffff")])
    s.configure("Treeview.Heading", background=C["field"], foreground=C["muted"], relief="flat",
                borderwidth=0, font=(F, fs(9), "bold"), padding=(8, 6))
    s.map("Treeview.Heading", background=[("active", C["hover"])])
    for tree in root.trees:
        style_tree(tree)

    # scrollbar
    s.configure("Vertical.TScrollbar", background=C["card"], troughcolor=C["card"], bordercolor=C["card"],
                lightcolor=C["field"], darkcolor=C["field"], arrowcolor=C["muted"], gripcount=0, arrowsize=12)
    s.map("Vertical.TScrollbar", background=[("active", C["hover"])])
    s.configure("TSeparator", background=C["border"])


def style_tree(tree):
    head = getattr(tree, "head", None)
    if head:  # the rounded header bar: labels in the bar's color, sized to the text size
        font = (pick_font(), fs(9), "bold")
        for lab in head.labels.values():
            lab.configure(bg=C["field"], fg=C["muted"], font=font)
        head.configure(height=tkfont.Font(font=font).metrics("linespace") + 14)
        place_heads(tree)
    tree.tag_configure("changed", foreground=C["green"])
    tree.tag_configure("stripe", background=C["stripe"])
    tree.tag_configure("folder", font=(pick_font(), fs(10), "bold"))
    tree.tag_configure("empty", foreground=C["muted"])
    tree.tag_configure("missing", foreground=C["red"])
    tree.tag_configure("clash", foreground=C["yellow"])


# ---------------------------------------------------------------- shared widgets
def wrap_to_width(label):
    """Wrap a label's text at its real width, so a narrower window gets more lines instead of cut-off words.
    The label must be stretched across its space (fill="x" or sticky="we"); its wraplength is only the start."""
    def fit(e):
        want = e.width - 8  # a little less than the width: the label keeps a few pixels around its text
        if want > 20 and abs(int(str(label.cget("wraplength")) or 0) - want) > 2:
            label.configure(wraplength=want)
    label.bind("<Configure>", fit, add="+")
    return label


def card(parent, title=None, hint=None, **pack):
    """A rounded-feel panel. Returns the inner frame to put widgets in."""
    outer = ttk.Frame(parent, style="Card.TFrame", padding=(16, 12))
    outer.pack(**dict({"fill": "x", "pady": (0, 10)}, **pack))
    if title:
        head = ttk.Frame(outer, style="CardIn.TFrame")
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text=title, style="CardTitle.TLabel").pack(side="left")
        if hint:
            ttk.Label(head, text=hint, style="CardHint.TLabel").pack(side="left", padx=10)
    inner = ttk.Frame(outer, style="CardIn.TFrame")
    inner.pack(fill="both", expand=True)
    return inner


def popup_panel(win, expand=False):
    """The rounded panel a borderless popup is drawn on. Returns the frame to put its content in.
    Windows: a rounded image whose corners are a key color the window makes see-through.
    Mac: images don't show on a see-through window, so the panel is a drawn rounded shape instead."""
    if not IS_MAC:
        panel = ttk.Frame(win, style="Popup.TFrame", padding=7)
        panel.pack(fill="both", expand=expand)
        return panel
    cv = tk.Canvas(win, bg="systemTransparent", highlightthickness=0, bd=0)
    cv.pack(fill="both", expand=expand)
    inner = ttk.Frame(cv, style="CardIn.TFrame")
    inner.pack(fill="both", expand=True, padx=7, pady=7)

    def draw(_e=None):
        w, h, r = cv.winfo_width() - 1, cv.winfo_height() - 1, 20  # a smoothed 20 looks like a 10px corner
        pts = [r, 0, w - r, 0, w, 0, w, r, w, h - r, w, h, w - r, h, r, h, 0, h, 0, h - r, 0, r, 0, 0]
        cv.delete("panel")
        cv.create_polygon(pts, smooth=True, fill=C["card"], outline=C["border"], tags="panel")

    cv.bind("<Configure>", draw)
    return inner


def own_window(win, owner):
    """Windows: make a borderless popup belong to tidy's window, so Windows always keeps it in front of
    tidy (a click on tidy can't hide it) and hides it with tidy when tidy is minimized. Ignored elsewhere
    (a Mac uses transient(), and Tk can't do this for a borderless window on Windows)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        win.update_idletasks()
        hwnd = user32.GetParent(win.winfo_id())
        top = int(owner.wm_frame(), 16)
        setter = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        setter.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
        setter(hwnd, -8, top)  # -8 = GWLP_HWNDPARENT, the window's owner
    except Exception:
        pass


def close_x(parent, on_click, F):
    """The small ✕ at the top right of a popup. It turns red under the mouse, like the ✕ in tidy's menus."""
    x = tk.Label(parent, text="✕", bg=C["card"], fg=C["muted"], font=(F, pt(11)), padx=4, cursor="hand2")
    x.bind("<Enter>", lambda _e: x.configure(fg=C["red"]))
    x.bind("<Leave>", lambda _e: x.configure(fg=C["muted"]))
    x.bind("<Button-1>", lambda _e: on_click())
    return x


def round_corners(win):
    """Windows 11: ask Windows to round the corners of a small popup window. Ignored elsewhere."""
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        pref = ctypes.c_int(2)  # DWMWA_WINDOW_CORNER_PREFERENCE (33) = DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def key_color(h):
    """Must match tools/make_images.py: the see-through color around rounded popups."""
    r, g, b = (int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % (r, g, b + 1 if b < 255 else b - 1)


class PopupMenu(tk.Toplevel):
    """A dropdown in tidy's own style (the standard Windows menu looks out of place).
    items: (label, on_click, on_delete or None). An item with no on_click is a muted heading.
    footer: (label, on_click[, None, image]) shown under a line.
    build: makes extra content under the items, e.g. build(box) for the Text size slider.
    at: (x, y) on screen to open there (a right-click menu) instead of under the anchor button."""

    def __init__(self, anchor, items, empty_text="", footer=None, width=280, build=None, at=None):
        super().__init__(anchor)
        self.withdraw()
        self.overrideredirect(True)
        if IS_MAC:  # keeps the borderless menu above tidy's window (a Mac would otherwise let it slip behind)
            self.transient(anchor.winfo_toplevel())
        key = key_color(C["bg"])
        self.configure(bg=key)
        try:  # make the corners outside the rounded panel see-through
            if os.name == "nt":
                self.wm_attributes("-transparentcolor", key)
            elif IS_MAC:
                self.wm_attributes("-transparent", True)
                self.configure(bg="systemTransparent")
        except tk.TclError:
            pass
        F = anchor.winfo_toplevel().F
        panel = popup_panel(self)
        box = tk.Frame(panel, bg=C["card"])
        box.pack(fill="both")

        def row(text, on_click, on_delete=None, image=None, checked=False, muted=False):
            r = tk.Frame(box, bg=C["card"], cursor="" if muted else "hand2")
            r.pack(fill="x")
            lab = tk.Label(r, text=("   " if image else "") + text, anchor="w", bg=C["card"],
                           fg=C["muted"] if muted else C["text"], font=(F, pt(10)), padx=10, pady=6,
                           image=image or "", compound="left")
            lab.pack(side="left", fill="x", expand=True)
            parts = [r, lab]
            clickable = [r, lab]
            if checked:
                tick = tk.Label(r, image=anchor.winfo_toplevel().round_imgs["tick"], bg=C["card"], padx=10)
                tick.pack(side="right")
                parts.append(tick)
                clickable.append(tick)
            if on_delete:
                x = tk.Label(r, text="✕", bg=C["card"], fg=C["muted"], font=(F, pt(9)), padx=10, cursor="hand2")
                x.pack(side="right")
                x.bind("<Enter>", lambda _e: x.configure(fg=C["red"]))
                x.bind("<Leave>", lambda _e: x.configure(fg=C["muted"]))
                x.bind("<Button-1>", lambda _e: self.pick(on_delete))
                parts.append(x)
            if muted:
                return
            for w in parts:
                w.bind("<Enter>", lambda _e: [p.configure(bg=C["hover"]) for p in parts], add="+")
                w.bind("<Leave>", lambda _e: [p.configure(bg=C["card"]) for p in parts], add="+")
            for w in clickable:
                w.bind("<Button-1>", lambda _e: self.pick(on_click))

        for item in items:  # (label, on_click, on_delete[, image[, checked]]); no on_click = a heading
            row(*item, muted=item[1] is None)
        if not items and empty_text:
            row(empty_text, None, muted=True)
        if build:
            build(box)
        if footer:
            tk.Frame(box, bg=C["border"], height=1).pack(fill="x", pady=6, padx=4)
            row(*footer, muted=footer[1] is None)

        # place it under the button, lined up with its right edge (or at the mouse), kept on screen
        self.update_idletasks()
        w, h = max(width, self.winfo_reqwidth()), self.winfo_reqheight()
        if at:
            x, y = at[0] + 2, at[1] + 2
            if y + h > self.winfo_screenheight():  # near the bottom: open upward instead
                y = max(0, at[1] - h - 2)
        else:
            x = anchor.winfo_rootx() + anchor.winfo_width() - w
            y = anchor.winfo_rooty() + anchor.winfo_height() + 4
        x = max(0, min(x, self.winfo_screenwidth() - w))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        round_corners(self)  # Windows 11's own soft corners and shadow, on top of the rounded panel
        self.lift()
        self.focus_force()
        self.bind("<Escape>", lambda _e: self.close())
        top = anchor.winfo_toplevel()
        if IS_MAC and hasattr(top, "close_on_outside_click"):  # no grab on a Mac (see App.close_on_outside_click)
            top.close_on_outside_click(self, self.close)
        else:
            self.grab_set()
            self.bind("<Button-1>", self.click_outside, add="+")

    def click_outside(self, e):
        x, y = e.x_root, e.y_root
        if not (self.winfo_rootx() <= x < self.winfo_rootx() + self.winfo_width()
                and self.winfo_rooty() <= y < self.winfo_rooty() + self.winfo_height()):
            self.close()

    def pick(self, action):
        self.close()
        if action:
            self.after_idle(action)

    def close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class TextSizeSlider:
    """The Aa popup's slider: one line for each 10% step from 80% to 150%; the chosen step shows its percentage.
    100% is the size recommended for the screen. The text in tidy changes while you move it."""

    LABELS = ()  # steps that always show their percentage; Rhea chose: only the step you're on shows one

    def __init__(self, box, app):
        self.app, F = app, app.F
        self.value = app.text_size
        self.hover = False
        self.pending = None
        self.pad = pt(10) * 3 // 2    # room for the handle and the end labels
        self.w = pt(10) * 24          # the slider's width
        self.ty = 14                  # where the line runs

        head = tk.Frame(box, bg=C["card"])
        head.pack(fill="x", padx=10, pady=(0, 4))
        self.label = tk.Label(head, bg=C["card"], fg=C["text"], font=(F, pt(13), "bold"))
        self.label.pack(side="left")
        self.note = tk.Label(head, bg=C["card"], fg=C["muted"], font=(F, pt(9)))
        self.note.pack(side="left", padx=(8, 0), pady=(4, 0))
        self.reset = tk.Label(head, text="Reset", bg=C["card"], fg=C["accent2"], font=(F, pt(9)), cursor="hand2")
        self.reset.bind("<Button-1>", lambda _e: self.choose(DEFAULT_TEXT_PERCENT, now=True))

        row = tk.Frame(box, bg=C["card"])
        row.pack(fill="x", padx=6, pady=(0, 8))
        tk.Label(row, text="A", bg=C["card"], fg=C["muted"], font=(F, pt(8))).pack(side="left", anchor="n", pady=(4, 0))
        self.cv = tk.Canvas(row, width=self.w, height=self.ty + 30 + pt(7) * 2, bg=C["card"],
                            highlightthickness=0, bd=0, cursor="hand2")
        self.cv.pack(side="left")
        tk.Label(row, text="A", bg=C["card"], fg=C["muted"], font=(F, pt(12))).pack(side="left", anchor="n")

        self.cv.bind("<Button-1>", lambda e: self.choose(self.nearest(e.x)))
        self.cv.bind("<B1-Motion>", lambda e: self.choose(self.nearest(e.x)))
        self.cv.bind("<ButtonRelease-1>", lambda _e: self.apply())
        self.cv.bind("<Enter>", lambda _e: self.set_hover(True))
        self.cv.bind("<Leave>", lambda _e: self.set_hover(False))
        self.cv.bind("<MouseWheel>", lambda e: self.step(1 if e.delta > 0 else -1))
        self.cv.bind("<Button-4>", lambda _e: self.step(1))   # mouse wheel on Linux
        self.cv.bind("<Button-5>", lambda _e: self.step(-1))
        popup = box.winfo_toplevel()
        for key, d in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1)):
            popup.bind(f"<{key}>", lambda _e, d=d: self.step(d))
        self.draw()

    def x(self, i):
        return self.pad + i * (self.w - 2 * self.pad) / (len(TEXT_STEPS) - 1)

    def nearest(self, x):
        return TEXT_STEPS[min(range(len(TEXT_STEPS)), key=lambda i: abs(self.x(i) - x))]

    def step(self, d):
        i = max(0, min(len(TEXT_STEPS) - 1, TEXT_STEPS.index(self.value) + d))
        self.choose(TEXT_STEPS[i], now=True)

    def set_hover(self, on):
        self.hover = on
        self.draw()

    def choose(self, percent, now=False):
        if percent != self.value:
            self.value = percent
            self.draw()
        if self.pending:  # while dragging, tidy restyles its text a moment after you stop on a step
            self.app.after_cancel(self.pending)
        self.pending = self.app.after(1 if now else 150, self.apply)

    def apply(self):
        if self.pending:
            self.app.after_cancel(self.pending)
            self.pending = None
        self.app.set_text_size(self.value)

    def draw(self):
        cv, F, ty = self.cv, self.app.F, self.ty
        cv.delete("all")
        i_now = TEXT_STEPS.index(self.value)
        x0, xn, xv = self.x(0), self.x(len(TEXT_STEPS) - 1), self.x(i_now)
        cv.create_line(x0, ty, xn, ty, width=4, capstyle="round", fill=C["border"])
        cv.create_line(x0, ty, xv, ty, width=4, capstyle="round", fill=C["accent"])
        for i, p in enumerate(TEXT_STEPS):
            x, here = self.x(i), p == self.value
            tall = 4 if p == DEFAULT_TEXT_PERCENT else 0  # the recommended size gets a longer line
            cv.create_line(x, ty + 11, x, ty + 17 + tall, width=2,
                           fill=C["accent"] if i <= i_now else C["muted"])
            if p not in self.LABELS and not here:
                continue
            cv.create_text(x, ty + 25, text=f"{p}%", anchor="n", fill=C["text"] if here else C["muted"],
                           font=(F, pt(7), "bold") if here else (F, pt(7)))
        cv.create_image(xv, ty, image=self.app.round_imgs["knob_h" if self.hover else "knob"])
        self.label.configure(text=f"{self.value}%")
        if self.value == DEFAULT_TEXT_PERCENT:
            self.note.configure(text="Recommended")
            self.reset.pack_forget()
        else:
            self.note.configure(text="")
            self.reset.pack(side="right", pady=(4, 0))


class RuleBox:
    """The rename boxes, inside a card, in three groups: Add to the name (prefix, suffix, prefix by type),
    Find & replace, and Rename all (a new base name plus a number)."""

    def __init__(self, parent, title, on_change, hint=None, show_types=False, remember=False, show_all=False,
                 notes=None):
        self.notes = dict(notes or {})  # {box key: note shown right under that box}
        self.remember = remember  # Rename Files remembers the last preset and boxes between runs
        self.show_date = show_types  # the "Date from" choice is for files (it's where photos have a date taken)
        # "Prefix by type" only makes sense for files, so only the Rename Files tab shows it.
        # "Rename all" is for Rename Files and Rename Folders (not for the folders Create Folders makes).
        skip = (() if show_types else ("types",)) + (() if show_all else ("all", "num", "order"))
        keys = tuple(k for k in RULE_KEYS if k not in skip)
        self.vars = {k: tk.StringVar() for k in keys}
        # The card is built twice, once per layout, and both copies share the same boxes' text.
        # Switching layout then only swaps which copy shows: nothing gets rebuilt or re-arranged.
        self.cards = {}
        for columns in (True, False):
            self.cards[columns] = self.build(parent, title, hint, show_types, show_all, columns)
        self.columns = False
        self.on_change = on_change
        for v in self.vars.values():
            v.trace_add("write", lambda *_: on_change())
        if show_all:
            self.update_all_row()
            for k in ("all", "num", "order"):
                self.vars[k].trace_add("write", lambda *_: self.update_all_row())
        if show_types:
            self.update_types_row()
            self.vars["types"].trace_add("write", lambda *_: self.update_types_row())
        if self.show_date:
            self.mark_date_from()
            self.update_date_row()
            for v in self.vars.values():
                v.trace_add("write", lambda *_: self.update_date_row())

    def build(self, parent, title, hint, show_types, show_all, columns):
        """One copy of the card. Columns: the groups go top to bottom, for the narrow card on the left.
        Stacked: the groups sit side by side (the long layout)."""
        # in the Columns layout the card is narrow, so the hint goes under the boxes and wraps
        body = card(parent, title)  # hints go under the boxes, one sentence per line, so none gets cut off
        body.master.pack_forget()
        head = body.master.winfo_children()[0]  # the title row: Presets sits right beside the title
        width = 12 if columns else 14
        made = {"find": [], "all_btn": None, "find_head": None, "types_btn": None, "types_row": []}
        notes = dict(self.notes)
        if show_types:
            notes["types"] = "Pick which file types get SM_, T_ or M_.\nFiles that already start with it are skipped."

        def group(where, heading, rows):
            """A heading, then label + box rows. rows: (label, var key) or (label, var key, widget maker)."""
            head = ttk.Label(where, text=heading, style="CardSection.TLabel")
            head.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 1))
            if heading == FIND_HEADING:
                made["find_head"] = head
            r = 0
            for label, key, *maker in rows:
                r += 1
                lab = ttk.Label(where, text=label, style="Card.TLabel")
                lab.grid(row=r, column=0, sticky="w", padx=(0, 8), pady=2)
                if maker:
                    w = maker[0](where)
                    w.grid(row=r, column=1, sticky="w", pady=2)
                else:
                    w = ttk.Entry(where, textvariable=self.vars[key], width=width)
                    w.grid(row=r, column=1, sticky="we", pady=2)
                    if key in ("find", "repl"):
                        made["find"] += [lab, w]
                row_widgets = [lab, w]
                if notes.get(key):  # a short note right under its own box
                    r += 1
                    note = wrap_to_width(ttk.Label(where, text=notes[key], style="CardHint.TLabel", justify="left",
                                                   wraplength=300))
                    note.grid(row=r, column=0, columnspan=2, sticky="we", pady=(0, 4))
                    row_widgets.append(note)
                if key == "types":
                    made["types_row"] = row_widgets  # shown only in the 3D Art Workflow (or once it's set)
            where.columnconfigure(1, weight=1)

        def types_btn(where):
            b = ttk.Button(where, style="Small.TButton", command=lambda: self.show_types(b))
            made["types_btn"] = b
            return b

        def numbers_btn(where):
            b = ttk.Button(where, style="Small.TButton", command=lambda: self.show_numbers(b))
            made["all_btn"] = b
            return b

        add_rows = [("Add prefix", "pre"), ("Add suffix", "suf")] + ([("Prefix by type", "types", types_btn)] if show_types else [])
        groups = [("Add to the name", add_rows), (FIND_HEADING, [("Find", "find"), ("Replace with", "repl")])]
        if show_all:
            groups.append(("Rename all", [("New name", "all"), ("Numbers", "num", numbers_btn)]))
        preset_btn = ttk.Button(head, text="Presets  ▾", style="Small.TButton", command=self.show_presets)
        preset_btn.pack(side="left", padx=(12, 0))
        clear_btn = ttk.Button(head, text="Clear", width=6, style="Ghost.TButton", command=self.clear)
        clear_btn.pack(side="right")
        date_row = []
        if self.show_date:  # where {date} comes from; shown for Photography, or when a box has {date}
            date_btn = ttk.Button(body, style="Ghost.TButton", command=lambda: self.show_date_from(date_btn))
            date_row = [ttk.Label(body, text="Date from", style="Card.TLabel"), date_btn]
        if columns:
            r = 0
            for i, (heading, rows) in enumerate(groups):
                g = ttk.Frame(body, style="CardIn.TFrame")
                g.grid(row=r, column=0, columnspan=2, sticky="we", pady=(6 if r else 0, 0))
                group(g, heading, rows)
                r += 1
            if date_row:
                date_row[0].grid(row=r, column=0, sticky="w", padx=(0, 8), pady=(8, 3))
                date_row[1].grid(row=r, column=1, sticky="w", pady=(8, 3))
                r += 1
            if hint:
                wrap_to_width(ttk.Label(body, text=hint, style="CardHint.TLabel", wraplength=300, justify="left")).grid(
                    row=r, column=0, columnspan=2, sticky="we", pady=(8, 0))
            weights = {1: 1}
        else:
            # groups side by side with a thin line between them
            c = 0
            for i, (heading, rows) in enumerate(groups):
                if i:
                    ttk.Frame(body, style="Line.TFrame", width=1).grid(row=0, column=c, sticky="ns", padx=14)
                    c += 1
                g = ttk.Frame(body, style="CardIn.TFrame")
                g.grid(row=0, column=c, sticky="nwe")
                group(g, heading, rows)
                body.columnconfigure(c, weight=1)
                c += 1
            span = c
            r = 1
            for text in [hint] if hint else []:
                wrap_to_width(ttk.Label(body, text=text, style="CardHint.TLabel", justify="left", wraplength=820)).grid(
                    row=r, column=0, columnspan=span, sticky="we", pady=(6, 0))
                r += 1
            if date_row:
                dr = ttk.Frame(body, style="CardIn.TFrame")
                dr.grid(row=r, column=0, columnspan=span, sticky="w", pady=(4, 0))
                date_row[0].pack(in_=dr, side="left", padx=(0, 8))
                date_row[1].pack(in_=dr, side="left")
                for w in date_row:
                    w.lift(dr)
            weights = {}
        for c, w in weights.items():
            body.columnconfigure(c, weight=w)
        # what update_date_row shows and hides: the label and button, or (Stacked) the row holding both
        date_toggle = [dr] if date_row and not columns else date_row
        for w in date_toggle:
            w.grid_remove()  # update_date_row shows it when it's needed
        return {"outer": body.master, "body": body, "preset_btn": preset_btn, "clear_btn": clear_btn,
                "date_row": date_row, "date_toggle": date_toggle, "find": made["find"], "find_head": made["find_head"], "all_btn": made["all_btn"],
                "types_btn": made["types_btn"], "types_row": made["types_row"]}

    # ---- Rename all: the number style and order, and Find & replace turning off while it's used
    def update_all_row(self):
        on = renames_all(self.get())
        style = self.vars["num"].get() if self.vars["num"].get() in NUMBER_STYLES else NUMBER_STYLES[0]
        order = "oldest first" if self.vars["order"].get() == "taken" else "A to Z"
        for c in self.cards.values():
            c["all_btn"].config(text=f"{style.strip()}, {order}  ▾")
            for w in c["find"]:
                w.state(["disabled"] if on else ["!disabled"])
            c["find_head"].config(text=FIND_HEADING + ("  (off while Rename all is used)" if on else ""))

    def show_numbers(self, btn):
        base = self.vars["all"].get().strip() or "Name"
        style, order = self.vars["num"].get() or NUMBER_STYLES[0], self.vars["order"].get() or NUMBER_ORDERS[0][0]
        items = [("How numbers look", None, None)]
        items += [(f"{base}{s}", lambda s=s: self.vars["num"].set("" if s == NUMBER_STYLES[0] else s), None, None,
                   s == style) for s in NUMBER_STYLES]
        items += [("Number them in", None, None)]
        items += [(label, lambda k=k: self.vars["order"].set("" if k == NUMBER_ORDERS[0][0] else k), None, None,
                   k == order) for k, label in NUMBER_ORDERS]
        PopupMenu(btn, items, width=250)

    # ---- "Date from": what {date} becomes (Date taken / Date modified / Today), saved in settings
    def date_from(self):
        app = self.preset_btn.winfo_toplevel()
        return app.settings.get("date_from", DEFAULT_DATE_SOURCE)

    def mark_date_from(self):
        label = dict(DATE_SOURCES).get(self.date_from(), DATE_SOURCES[0][1])
        for c in self.cards.values():
            if c["date_row"]:
                c["date_row"][1].config(text=f"{label}  ▾")

    # ---- Prefix by type: a dropdown of common 3D file types, ticked per prefix (SM_, T_, M_)
    def update_types_row(self):
        """Show Prefix by type in the 3D Art Workflow, or once something is picked (e.g. from a preset)."""
        app = self.preset_btn.winfo_toplevel()
        text = self.vars["types"].get()
        show = getattr(app, "workflow", None) == "3d" or bool(text.strip())
        used = list(dict.fromkeys(parse_type_prefixes(text).values()))
        label = (", ".join(used) if used else "Select") + "  ▾"
        for c in self.cards.values():
            c["types_btn"].config(text=label)
            for w in c["types_row"]:
                w.grid() if show else w.grid_remove()

    def show_types(self, btn):
        PopupMenu(btn, [], width=300, footer=("Clear all", lambda: self.vars["types"].set("")),
                  build=lambda box: self.build_types(box))

    def build_types(self, box):
        """In the dropdown: each prefix, then its file types as tick boxes, a few per line."""
        F = self.preset_btn.winfo_toplevel().F
        on = parse_type_prefixes(self.vars["types"].get())
        for prefix, what, exts in TYPE_PREFIX_CHOICES:
            tk.Label(box, text=f"{prefix}   {what}", anchor="w", bg=C["card"], fg=C["text"],
                     font=(F, pt(10), "bold"), padx=10).pack(fill="x", pady=(8, 2))
            grid = tk.Frame(box, bg=C["card"])
            grid.pack(fill="x", padx=(22, 10))
            for i, ext in enumerate(exts):
                v = tk.BooleanVar(value=on.get(ext) == prefix)
                ttk.Checkbutton(grid, text=ext, variable=v,
                                command=lambda p=prefix, e=ext, v=v: self.toggle_type(p, e, v.get())).grid(
                    row=i // 4, column=i % 4, sticky="w", padx=(0, 12))

    def toggle_type(self, prefix, ext, on):
        mapping = parse_type_prefixes(self.vars["types"].get())
        if on:
            mapping[ext] = prefix
        else:
            mapping.pop(ext, None)
        self.vars["types"].set(join_type_prefixes(mapping))

    def update_date_row(self):
        """Show "Date from" in the Photography Workflow, or whenever a box has {date} in it."""
        app = self.preset_btn.winfo_toplevel()
        show = getattr(app, "workflow", None) == "photo" or uses_date(self.get())
        for c in self.cards.values():
            for w in c["date_toggle"]:
                w.grid() if show else w.grid_remove()

    def show_date_from(self, btn):
        current = self.date_from()
        items = [(label, lambda k=key: self.set_date_from(k), None, None, key == current) for key, label in DATE_SOURCES]
        PopupMenu(btn, items + [(DATE_HINT, None, None)], width=230)

    def set_date_from(self, key):
        app = self.preset_btn.winfo_toplevel()
        update_settings(app.settings, lambda s: s.update(date_from=key))
        self.mark_date_from()
        self.on_change()

    def layout(self, columns):
        self.columns = columns

    @property
    def outer(self):
        """The card for the current layout."""
        return self.cards[self.columns]["outer"]

    @property
    def preset_btn(self):
        return self.cards[self.columns]["preset_btn"]

    def get(self):
        return {k: v.get() for k, v in self.vars.items()}

    def clear(self):
        for v in self.vars.values():
            v.set("")

    def set(self, rules):
        """Fill the boxes from a preset. Boxes the preset doesn't mention are emptied."""
        for k, v in self.vars.items():
            v.set(rules.get(k, ""))

    # ---- presets: rename setups you save yourself, kept in tidy's settings file on this computer
    def show_presets(self):
        app = self.preset_btn.winfo_toplevel()
        presets = presets_for(app.settings, app.workflow, app.settings.get("show_all_presets", False))
        items = []
        for p in presets:
            label = ("★  " if p.get("starter") else "") + p["name"]
            if p.get("workflow") and p["workflow"] != app.workflow:
                label += "   ·  " + get_workflow(p["workflow"])["name"]
            items.append((label, lambda p=p: self.load_preset(p),
                          None if p.get("starter") else (lambda n=p["name"]: self.delete_preset(n))))
        if not items:
            items.append(("No presets yet", None, None))
        items += [("Share", None, None),
                  ("Export my presets to a file...", self.export_presets, None),
                  ("Import presets from a file...", self.import_presets, None)]
        PopupMenu(self.preset_btn, items, empty_text="No presets yet",
                  footer=("＋  Save these settings as a preset...", self.save_preset))

    def load_preset(self, p):
        self.set(p.get("rules", {}))
        if self.remember:
            self.preset_btn.winfo_toplevel().remember_setup(p["name"])

    def save_preset(self):
        app = self.preset_btn.winfo_toplevel()
        rules = self.get()
        if not any(rules.values()):
            tell(app, "✦  Presets", "Nothing to save yet", "Fill in at least one box first, then save it as a preset.")
            return
        d = TextDialog(app, "Save preset", "Name this preset (it's saved only on this computer):")
        if not d.result:
            return
        if d.result.lower() in (n.lower() for n in preset_names(app.settings)):
            if not ask_yes(app, "⚠  Replace preset", f'Replace the preset "{d.result}"?',
                           "A preset with this name already exists.", yes="Replace"):
                return
        update_settings(app.settings, lambda s: save_preset(s, d.result, rules, app.workflow))
        app.status.config(text=f'Saved preset "{d.result}"', style="Muted.TLabel")

    def export_presets(self):
        """Save your own presets to a file you can send to someone, or carry to another computer."""
        app = self.preset_btn.winfo_toplevel()
        settings = load_settings()  # also what another open tidy window saved
        if not settings.get("presets"):
            tell(app, "✦  Presets", "No presets to export yet",
                 "Fill in the boxes and save them as a preset first. Starter presets (★) are built in, "
                 "so they don't need sharing.")
            return
        path = filedialog.asksaveasfilename(title="Export presets", defaultextension=".json",
                                            initialfile=PRESETS_FILE_NAME, filetypes=PRESET_FILE_TYPES)
        if not path:
            return
        try:
            n = export_presets(settings, path)
        except OSError as e:
            tell(app, "⚠  Presets", "Couldn't save the file", str(e))
            return
        app.status.config(text=f"Exported {n} {'preset' if n == 1 else 'presets'} to {os.path.basename(path)}",
                          style="Done.TLabel")

    def import_presets(self):
        """Add the presets from a file that tidy's Export made (on this or another computer)."""
        app = self.preset_btn.winfo_toplevel()
        path = filedialog.askopenfilename(title="Import presets", filetypes=PRESET_FILE_TYPES)
        if not path:
            return
        try:
            presets = read_presets_file(path)
        except ValueError:
            tell(app, "⚠  Presets", "That isn't a tidy presets file",
                 "Pick a file made with \"Export my presets to a file...\" in tidy.")
            return
        if not presets:
            tell(app, "✦  Presets", "That file has no presets in it")
            return
        have = {n.lower() for n in preset_names(load_settings())}
        same = [p["name"] for p in presets if p["name"].lower() in have]
        replace = True
        if same:
            names = ", ".join(same[:6]) + (f" and {len(same) - 6} more" if len(same) > 6 else "")
            replace = ask_prompt(app, "⚠  Import presets",
                                 f"Replace {len(same)} of your presets?" if len(same) > 1 else "Replace your preset?", (),
                                 f"You already have {'presets' if len(same) > 1 else 'a preset'} called {names}. "
                                 "Replace with the ones from the file, or keep yours?",
                                 (("Keep mine", False), ("Replace", True)), cancel_value=None)
            if replace is None:  # Escape: import nothing
                return
        counts = []
        update_settings(app.settings, lambda s: counts.append(import_presets(s, presets, replace)))
        added, replaced = counts[0]
        n = added + replaced
        if not n:
            app.status.config(text="Nothing imported: you already have all of those presets", style="Muted.TLabel")
            return
        other = sum(1 for p in presets if p.get("workflow") not in (None, app.workflow))
        note = (f"   ·   {other} belong to other Workflows (tick \"Show presets from all Workflows\" in the Workflow menu to see them)"
                if other and not app.settings.get("show_all_presets", False) else "")
        app.status.config(text=f"Imported {n} {'preset' if n == 1 else 'presets'}" + note, style="Done.TLabel")

    def delete_preset(self, name):
        app = self.preset_btn.winfo_toplevel()
        if ask_yes(app, "⚠  Delete preset", f'Delete the preset "{name}"?',
                   "Only the preset goes. Your files aren't touched.", yes="Delete"):
            update_settings(app.settings, lambda s: delete_preset(s, name))
            app.status.config(text=f'Deleted preset "{name}"', style="Muted.TLabel")


def make_tree(parent, columns, headings, widths):
    frame = ttk.Frame(parent, style="CardIn.TFrame")
    # the column names sit in one rounded bar above the list (Treeview's own headings are square)
    head = ttk.Frame(frame, style="HeadBar.TFrame")
    head.pack(side="top", fill="x", pady=(0, 4))
    head.labels = {col: tk.Label(head, text=text, anchor="w", padx=0, pady=0, bd=0)
                   for col, text in zip(("#0",) + columns, headings)}
    tree = ttk.Treeview(frame, columns=columns, show="tree", selectmode="extended")
    tree.head = head
    for col, w in zip(("#0",) + columns, widths):
        tree.column(col, width=w, stretch=(w > 80), anchor="w")
    style_tree(tree)
    parent.winfo_toplevel().trees.append(tree)  # so a light/dark switch can recolor it
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    tree.bind("<Configure>", lambda _e: place_heads(tree), add="+")
    return frame, tree


def place_heads(tree):
    """Line the header bar's names up with the list's columns (only the columns that show)."""
    head = getattr(tree, "head", None)
    if not head:
        return
    shown = tree["displaycolumns"]
    shown = list(tree["columns"]) if shown in ("#all", ("#all",)) else list(shown)
    x = 0
    for col, lab in head.labels.items():
        if col != "#0" and col not in shown:
            lab.place_forget()
    for col in ["#0"] + shown:
        w = int(tree.column(col, "width"))
        pad = 12 if col == "#0" else 8  # the first name clears the bar's rounded corner
        head.labels[col].place(x=x + pad, rely=0.5, anchor="w", width=max(10, w - pad - 4))
        x += w


def tags_for(i, changed=False, extra=(), missing=False):
    t = list(extra)
    if i % 2:
        t.append("stripe")
    if missing:
        t.append("missing")
    elif changed:
        t.append("changed")
    return tuple(t)


MISSING = "Not found (moved, renamed or deleted)"
TOO_LONG = f"New name is too long (over {MAX_NAME} characters)"


class RowBuffer:
    """Collects preview rows so the list can be updated in place instead of wiped and rebuilt."""

    def __init__(self):
        self.rows = []  # (parent, iid, options)

    def insert(self, parent, _index, iid, **opts):
        self.rows.append((parent, iid, opts))
        return iid

    def delete(self, *_):
        pass

    def get_children(self, *_):
        return ()


def commit_rows(tree, buf):
    old = [(tree.parent(i), i) for i in _all_iids(tree)]
    new = [(par, iid) for par, iid, _ in buf.rows]
    if old == new:
        # same rows, only names/colors changed: just update the text (no flash, keeps scroll + open folders)
        for _par, iid, opts in buf.rows:
            opts = dict(opts)
            opts.pop("open", None)  # keep whatever the user expanded/collapsed
            opts.setdefault("values", ())
            opts.setdefault("tags", ())
            tree.item(iid, **opts)
        return
    # rows were added/removed: rebuild, but keep scroll position and collapsed folders
    y = tree.yview()[0]
    closed = {i for i in _all_iids(tree) if tree.get_children(i) and not tree.item(i, "open")}
    tree.delete(*tree.get_children())
    for par, iid, opts in buf.rows:
        if iid in closed:
            opts = dict(opts, open=False)
        tree.insert(par, "end", iid=iid, **opts)
    tree.yview_moveto(y)


def _all_iids(tree, parent=""):
    out = []
    for i in tree.get_children(parent):
        out.append(i)
        out.extend(_all_iids(tree, i))
    return out


class Dialog(tk.Toplevel):
    """A small window that holds tidy until it closes (Save preset, Choose your Workflow, About).
    Mac: a click on tidy while a dialog waits brings the dialog back in front instead of leaving it
    hidden with tidy ignoring every click (see App._click_anywhere)."""

    def hold(self):
        """Call last in __init__, once the dialog is laid out and placed."""
        master = self.master.winfo_toplevel()
        if hasattr(master, "keep_on_top") and self not in master._on_top:
            master.keep_on_top(self)
        try:
            self.grab_set()
        except tk.TclError:  # not on screen yet (a Mac can take a moment): try again shortly
            self.after(50, lambda: self.winfo_exists() and self.hold())

    def to_front(self):
        """Bring the dialog back in front, with the typing going where it was (e.g. the name box)."""
        if self.winfo_exists():
            self.lift()
            (self.focus_lastfor() or self).focus_force()


class TextDialog(Dialog):
    """Small themed 'type a name' popup."""

    def __init__(self, parent, title, prompt, initial=""):
        super().__init__(parent)
        self.result = None
        self.title(title)
        self.configure(bg=C["card"])
        self.resizable(False, False)
        self.transient(parent)
        body = ttk.Frame(self, style="CardIn.TFrame", padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=prompt, style="Card.TLabel").pack(anchor="w")
        self.var = tk.StringVar(value=initial)
        e = ttk.Entry(body, textvariable=self.var, width=40)
        e.pack(fill="x", pady=(8, 16))
        e.select_range(0, "end")
        e.focus_set()
        btns = ttk.Frame(body, style="CardIn.TFrame")
        btns.pack(anchor="e")
        ttk.Button(btns, text="Cancel", style="Card.TButton", command=self.destroy).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="OK", style="CardAccent.TButton", command=self.ok).pack(side="left")
        self.bind("<Return>", lambda _e: self.ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.hold()
        self.wait_window()

    def ok(self):
        self.result = self.var.get().strip()
        self.destroy()


def tile_layout(items, cols=2):
    """Where each tile goes: (index, item, row, column, columnspan). If the tiles don't fill the last row,
    the first tile spans the whole top row instead, so every other row is full."""
    out, extra = [], len(items) % cols
    start = 0
    if extra:
        out.append((0, items[0], 0, 0, cols))
        start = 1
    for i in range(start, len(items)):
        r, c = divmod(i - start, cols)
        out.append((i, items[i], r + (1 if start else 0), c, 1))
    return out


class WorkflowDialog(Dialog):
    """'Choose your Workflow': shown the first time tidy opens. Built from WORKFLOWS, so new ones appear here."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.choice = app.workflow
        self.tiles = {}
        self.title("Choose your Workflow")
        self.configure(bg=C["card"])
        self.resizable(False, False)
        self.transient(app)
        F = app.F
        body = tk.Frame(self, bg=C["card"], padx=28, pady=24)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="Choose your Workflow", bg=C["card"], fg=C["text"], font=(F, pt(16), "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(body, text="Pick what you work on and tidy starts with suggestions that fit. Nothing is locked: "
                            "switch any time with the Workflow button at the top.",
                 bg=C["card"], fg=C["muted"], font=(F, pt(10)), anchor="w", justify="left", wraplength=round(620 * BASE_TEXT)
                 ).pack(fill="x", pady=(4, 14))
        # an even grid, two per row, in the order of WORKFLOWS. Tiles are tidy's own rounded buttons:
        # the chosen one turns blue like the selected tab. With an odd number, the first one (General)
        # takes the whole top row so the rest stay in even pairs.
        grid = tk.Frame(body, bg=C["card"])
        grid.pack(fill="x")
        cols = 2
        for i, w, r, c, span in tile_layout(WORKFLOWS, cols):
            tile = ttk.Button(grid, text=f"{w['name']}\n{w['blurb']}", style="Tile.TButton", takefocus=False,
                              command=lambda i=w["id"]: self.pick(i))
            last = c + span >= cols
            tile.grid(row=r, column=c, columnspan=span, sticky="nsew",
                      padx=(0 if c == 0 else 5, 0 if last else 5), pady=5)
            tile.bind("<Double-Button-1>", lambda _e, i=w["id"]: (self.pick(i), self.ok()))
            self.tiles[w["id"]] = tile
        for c in range(cols):
            grid.columnconfigure(c, weight=1, uniform="col", minsize=300)
        foot = tk.Frame(body, bg=C["card"])
        foot.pack(fill="x", pady=(18, 0))
        ttk.Button(foot, text="Continue", style="CardAccent.TButton", command=self.ok).pack(side="right")
        ttk.Button(foot, text="Skip", style="Ghost.TButton", command=self.skip).pack(side="right", padx=(0, 8))
        self.pick(self.choice)
        self.bind("<Return>", lambda _e: self.ok())
        self.bind("<Escape>", lambda _e: self.skip())
        self.update_idletasks()
        x = app.winfo_rootx() + (app.winfo_width() - self.winfo_width()) // 2
        y = app.winfo_rooty() + (app.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        round_corners(self)
        self.hold()
        self.focus_force()
        self.protocol("WM_DELETE_WINDOW", self.skip)

    def pick(self, wid):
        self.choice = wid
        for i, tile in self.tiles.items():
            tile.configure(style="TileOn.TButton" if i == wid else "Tile.TButton")

    def ok(self):
        self.destroy()
        self.app.set_workflow(self.choice)

    def skip(self):
        """Skipping keeps General, and tidy won't ask again."""
        self.destroy()
        self.app.set_workflow(DEFAULT_WORKFLOW)


class UpdateDialog(tk.Toplevel):
    """'A new tidy is out' prompt in tidy's own rounded style (no system title bar), over a dimmed window.
    Update now downloads the right file for this computer (tidy.exe on Windows, tidy.dmg on a Mac), swaps it in
    and restarts. Where that can't work (running from the dmg, a locked folder) it's a normal Download button."""

    def __init__(self, app, version, page_url, files=None):
        super().__init__(app)
        self.app, self.version, self.page_url = app, version, page_url
        self.target = install_target()
        self.asset = (files or {}).get(update_file() or "")
        one_click = can_update_in_place(self.target, self.asset)
        self.withdraw()
        # a dark see-through layer over the app, so the prompt clearly sits on top of it
        self.scrim = tk.Toplevel(app)
        self.scrim.overrideredirect(True)
        if IS_MAC:  # keep the dim layer and the prompt above tidy's window, never hidden behind it
            self.scrim.transient(app)
            self.transient(app)
        self.scrim.configure(bg="#000000")
        try:
            self.scrim.attributes("-alpha", 0.45)
        except tk.TclError:
            pass
        self.scrim.bind("<Button-1>", lambda _e: app.bring_popups_up(force=True))  # stays open: only ✕ or a button closes it
        self.overrideredirect(True)
        key = key_color(C["bg"])
        self.configure(bg=key)
        try:  # see-through corners around the rounded panel, like tidy's menus
            if os.name == "nt":
                self.wm_attributes("-transparentcolor", key)
            elif IS_MAC:
                self.wm_attributes("-transparent", True)
                self.configure(bg="systemTransparent")
        except tk.TclError:
            pass
        panel = popup_panel(self, expand=True)
        body = ttk.Frame(panel, style="CardIn.TFrame", padding=(24, 20))
        body.pack(fill="both", expand=True)
        head = ttk.Frame(body, style="CardIn.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="⬆  New version", style="Badge.TLabel").pack(side="left")
        close_x(head, self.close, app.F).pack(side="right", anchor="n")
        top = ttk.Frame(body, style="CardIn.TFrame")
        top.pack(fill="x", pady=(14, 0))
        ttk.Label(top, image=app.logo_imgs["64"], style="Card.TLabel").pack(side="left")
        names = ttk.Frame(top, style="CardIn.TFrame")
        names.pack(side="left", padx=14)
        ttk.Label(names, text=f"tidy {version} is out", style="AboutTitle.TLabel").pack(anchor="w")
        ttk.Label(names, text=f"You have {APP_VERSION}", style="CardHint.TLabel").pack(anchor="w")
        what = update_file() or "the new version"
        how = ("tidy downloads it, swaps it in for this copy and restarts." if one_click
               else f"Download {what}, then open it to replace this copy.")
        self.info = ttk.Label(body, text=how + " Your presets and settings stay as they are.",
                              style="AboutBody.TLabel", wraplength=400, justify="left")
        self.info.pack(anchor="w", pady=(16, 0))
        link = ttk.Label(body, text="See what's new", style="AboutLink.TLabel", cursor="hand2")
        link.pack(anchor="w", pady=(10, 0))
        link.bind("<Button-1>", lambda _e: webbrowser.open(page_url))
        link.bind("<Enter>", lambda _e: link.configure(style="AboutLinkHover.TLabel"))
        link.bind("<Leave>", lambda _e: link.configure(style="AboutLink.TLabel"))
        self.btns = btns = ttk.Frame(body, style="CardIn.TFrame")
        btns.pack(fill="x", pady=(22, 0))
        ttk.Button(btns, text="Skip this version", style="Ghost.TButton", command=self.skip).pack(side="left")
        self.main_btn = ttk.Button(btns, text="Update now" if one_click else "Download update", style="CardAccent.TButton",
                                   command=self.update_now if one_click else self.download)
        self.main_btn.pack(side="right")
        ttk.Button(btns, text="Later", style="Card.TButton", command=self.close).pack(side="right", padx=(0, 8))
        # shown while updating: a rounded progress bar in place of the buttons
        self.prog = ttk.Frame(body, style="CardIn.TFrame")
        self.prog_text = ttk.Label(self.prog, text="", style="CardHint.TLabel")
        self.prog_text.pack(anchor="w")
        self.bar = tk.Canvas(self.prog, height=12, bg=C["card"], highlightthickness=0, bd=0)
        self.bar.pack(fill="x", pady=(8, 0))
        self.busy = False
        self.bind("<Escape>", lambda _e: self.close())
        self._follow = app.bind("<Configure>", lambda _e: self.place_over_app(), add="+")
        self.place_over_app()
        self.scrim.deiconify()
        self.deiconify()
        round_corners(self)  # Windows 11's soft corners and drop shadow
        app.keep_on_top(self.scrim, self)  # never hidden behind tidy, until ✕ or a button closes it
        self.lift()
        self.focus_force()
        if IS_MAC:  # no grab on a Mac; a click outside the prompt brings it back to the front
            app.close_on_outside_click(self, None, self.place_over_app)
        else:
            self.grab_set()

    def place_over_app(self):
        """Keep the dim layer over the app window and the prompt in its middle (also if the app moves)."""
        app = self.app
        x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
        self.scrim.geometry(f"{w}x{h}+{x}+{y}")
        self.update_idletasks()
        pw, ph = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"{pw}x{ph}+{x + (w - pw) // 2}+{y + max(0, (h - ph) // 3)}")
        self.scrim.lift()
        self.lift()

    def close(self):
        if self.busy:
            return  # not while the new version is being put in place
        try:
            self.app.unbind("<Configure>", self._follow)
            self.grab_release()
        except tk.TclError:
            pass
        if IS_MAC and (self.app._outside or (None,))[0] is self:
            self.app._outside = None
        self.scrim.destroy()
        self.destroy()

    def download(self):
        webbrowser.open(download_url(self.version, self.page_url))
        self.app.status.config(text=f"Downloading tidy {self.version}. Open it when it's done to update.", style="Muted.TLabel")
        self.close()

    def update_now(self):
        """Download in the background (the window stays responsive), then swap and restart."""
        self.busy = True
        self.btns.pack_forget()
        self.prog.pack(fill="x", pady=(22, 0))
        self.place_over_app()  # the window's height changes
        self.state = {"done": 0.0, "result": None}
        self.show_progress()
        url, sha, size = self.asset

        def work():
            try:
                install_update(self.target, url, sha, size, progress=lambda f: self.state.update(done=f))
                self.state["result"] = "ok"
            except Exception as e:
                self.state["result"] = e
        threading.Thread(target=work, daemon=True).start()
        self.after(150, self.poll_update)

    def show_progress(self):
        done = self.state["done"]
        self.prog_text.configure(text=f"Downloading tidy {self.version}…  {round(done * 100)}%")
        self.update_idletasks()
        w = max(40, self.bar.winfo_width())
        self.bar.delete("all")
        self.bar.create_line(6, 6, w - 6, 6, width=8, capstyle="round", fill=C["border"])
        if done > 0:
            self.bar.create_line(6, 6, 6 + max(1, (w - 12) * done), 6, width=8, capstyle="round", fill=C["accent"])

    def poll_update(self):
        result = self.state["result"]
        if result is None:
            self.show_progress()
            self.after(150, self.poll_update)
        elif result == "ok":
            self.state["done"] = 1.0
            self.show_progress()
            self.prog_text.configure(text=f"Restarting into tidy {self.version}…")
            self.after(400, self.restart)
        else:
            self.busy = False
            self.prog.pack_forget()
            self.btns.pack(fill="x", pady=(22, 0))
            self.info.configure(text="tidy couldn't update itself this time, so nothing was changed. "
                                     "Download the new version instead and open it.")
            self.main_btn.configure(text="Download update", command=self.download)
            self.place_over_app()

    def restart(self):
        try:
            restart_into(self.target)
        except Exception:
            self.busy = False
            self.prog_text.configure(text=f"tidy {self.version} is installed. Close tidy and open it again to use it.")
            return
        self.app.save_window()
        self.app.destroy()

    def skip(self):
        """Don't ask again for this version (the small link at the bottom right still shows)."""
        update_settings(self.app.settings, lambda s: s.update(skipped_version=self.version))
        self.close()


class Prompt(tk.Toplevel):
    """A question in tidy's own rounded style over the dimmed window, like the update prompt (the system
    message box looks out of place). Shows a badge, a title, big numbers (like "1,500 files" and "18.3 GB")
    and a short note. ask() waits for a button and returns its value (cancel_value on Escape)."""

    def __init__(self, app, badge, title, stats=(), note="", buttons=(("OK", True),), cancel_value=None):
        super().__init__(app)
        self.app, self.result, self.cancel_value = app, cancel_value, cancel_value
        self.withdraw()
        self.scrim = tk.Toplevel(app)
        self.scrim.overrideredirect(True)
        if IS_MAC:  # keep the dim layer and the prompt above tidy's window, never hidden behind it
            self.scrim.transient(app)
            self.transient(app)
        self.scrim.configure(bg="#000000")
        try:
            self.scrim.attributes("-alpha", 0.45)
        except tk.TclError:
            pass
        self.overrideredirect(True)
        key = key_color(C["bg"])
        self.configure(bg=key)
        try:  # see-through corners around the rounded panel
            if os.name == "nt":
                self.wm_attributes("-transparentcolor", key)
            elif IS_MAC:
                self.wm_attributes("-transparent", True)
                self.configure(bg="systemTransparent")
        except tk.TclError:
            pass
        panel = popup_panel(self, expand=True)
        wrap = int(320 * TEXT["factor"])  # wider with bigger text, so lines break in the same places
        body = ttk.Frame(panel, style="CardIn.TFrame", padding=(20, 16))
        body.pack(fill="both", expand=True)
        head = ttk.Frame(body, style="CardIn.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text=badge, style="Badge.TLabel").pack(side="left")
        close_x(head, lambda: self.close(self.cancel_value), app.F).pack(side="right", anchor="n")
        ttk.Label(body, text=title, style="PromptTitle.TLabel", wraplength=wrap, justify="left").pack(anchor="w", pady=(10, 0))
        if stats:  # big numbers side by side, each with a small word under it
            row = ttk.Frame(body, style="CardIn.TFrame")
            row.pack(anchor="w", pady=(10, 0))
            for i, (num, word) in enumerate(stats):
                if i:
                    ttk.Frame(row, style="StatLine.TFrame", width=1).pack(side="left", fill="y", padx=16)
                box = ttk.Frame(row, style="CardIn.TFrame")
                box.pack(side="left")
                ttk.Label(box, text=num, style="StatNum.TLabel").pack(anchor="w")
                ttk.Label(box, text=word, style="CardHint.TLabel").pack(anchor="w")
        if note:
            ttk.Label(body, text=note, style="PromptNote.TLabel", wraplength=wrap, justify="left").pack(
                anchor="w", pady=(10, 0))
        btns = ttk.Frame(body, style="CardIn.TFrame")
        btns.pack(fill="x", pady=(16, 0))
        for i, (text, value) in enumerate(reversed(buttons)):  # the last one is the main button, at the right
            ttk.Button(btns, text=text, style="CardAccent.TButton" if i == 0 else "Card.TButton",
                       command=lambda v=value: self.close(v)).pack(side="right", padx=(0 if i == 0 else 0, 0 if i == 0 else 8))
        self.main_value = buttons[-1][1]
        self.bind("<Escape>", lambda _e: self.close(self.cancel_value))
        self.bind("<Return>", lambda _e: self.close(self.main_value))
        self._follow = app.bind("<Configure>", lambda _e: self.place_over_app(), add="+")
        self.place_over_app()
        self.scrim.deiconify()
        self.deiconify()
        round_corners(self)
        app.keep_on_top(self.scrim, self)  # never hidden behind tidy, until ✕ or a button closes it
        self.lift()
        self.focus_force()
        if IS_MAC:  # never grab a borderless window on a Mac (it can slip behind tidy and freeze it)
            app.close_on_outside_click(self, None, self.place_over_app)  # a click outside brings it back up
        else:
            self.grab_set()

    def place_over_app(self):
        app = self.app
        x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
        self.scrim.geometry(f"{w}x{h}+{x}+{y}")
        self.update_idletasks()
        pw, ph = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"{pw}x{ph}+{x + (w - pw) // 2}+{y + max(0, (h - ph) // 3)}")
        self.scrim.lift()
        self.lift()

    def close(self, value):
        if not self.winfo_exists():
            return
        self.result = value
        try:
            self.app.unbind("<Configure>", self._follow)
            self.grab_release()
        except tk.TclError:
            pass
        if IS_MAC and (self.app._outside or (None,))[0] is self:
            self.app._outside = None
        self.scrim.destroy()
        self.destroy()

    def ask(self):
        self.wait_window(self)
        return self.result


def ask_prompt(app, *args, **kw):
    return Prompt(app, *args, **kw).ask()


def tell(app, badge, title, note=""):
    """A short message with an OK button, in tidy's own style."""
    ask_prompt(app, badge, title, (), note, (("OK", True),))


def ask_yes(app, badge, title, note="", yes="Yes", no="Not now"):
    """A yes/no question in tidy's own style. True only if the main (right) button was pressed."""
    return bool(ask_prompt(app, badge, title, (), note, ((no, False), (yes, True)), cancel_value=False))


def done_prompt(app, headline, errors):
    """The message after a job: what was done, and the files that couldn't be (the first 15)."""
    if not errors:
        return tell(app, "✓  Done", headline)
    more = f"\n...and {len(errors) - 15:,} more" if len(errors) > 15 else ""
    tell(app, "⚠  Done, with problems", headline,
         f"{len(errors):,} couldn't be done:\n" + "\n".join(errors[:15]) + more)


class AboutDialog(Dialog):
    """Small themed 'About tidy' window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("About tidy")
        self.configure(bg=C["card"])
        self.resizable(False, False)
        self.transient(parent)
        body = ttk.Frame(self, style="CardIn.TFrame", padding=(28, 24))
        body.pack(fill="both", expand=True)

        top = ttk.Frame(body, style="CardIn.TFrame")
        top.pack(fill="x")
        ttk.Label(top, image=parent.logo_imgs["64"], style="Card.TLabel").pack(side="left")
        names = ttk.Frame(top, style="CardIn.TFrame")
        names.pack(side="left", padx=14)
        ttk.Label(names, text="tidy", style="AboutTitle.TLabel").pack(anchor="w")
        ttk.Label(names, text=TAGLINE, style="AboutTagline.TLabel").pack(anchor="w")
        ttk.Label(names, text=f"Version {APP_VERSION}", style="CardHint.TLabel").pack(anchor="w")

        for para in ABOUT_TEXT:
            ttk.Label(body, text=para, style="AboutBody.TLabel", wraplength=400, justify="left").pack(
                anchor="w", pady=(16, 0))
        ttk.Label(body, text="✦  Free to use", style="AboutFree.TLabel").pack(anchor="w", pady=(16, 0))
        made = ttk.Frame(body, style="CardIn.TFrame")
        made.pack(anchor="w", pady=(10, 0))
        ttk.Label(made, text="Made by Mimi:", style="CardHint.TLabel").pack(side="left", padx=(0, 6))
        link = ttk.Label(made, text="github.com/imi-imi", style="AboutLink.TLabel", cursor="hand2")
        link.pack(side="left")
        link.bind("<Button-1>", lambda _e: webbrowser.open(PROFILE_URL))
        link.bind("<Enter>", lambda _e: link.configure(style="AboutLinkHover.TLabel"))
        link.bind("<Leave>", lambda _e: link.configure(style="AboutLink.TLabel"))

        self.check_updates = tk.BooleanVar(value=bool(parent.settings.get("check_updates", True)))
        ttk.Checkbutton(body, text="Check for updates when tidy opens", variable=self.check_updates,
                        command=lambda: update_settings(
                            parent.settings, lambda s: s.update(check_updates=self.check_updates.get()))
                        ).pack(anchor="w", pady=(16, 0))
        btns = ttk.Frame(body, style="CardIn.TFrame")
        btns.pack(fill="x", pady=(22, 0))
        ttk.Button(btns, text="View on GitHub", style="Card.TButton",
                   command=lambda: webbrowser.open(REPO_URL)).pack(side="left")
        ttk.Button(btns, text="Close", style="CardAccent.TButton", command=self.destroy).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.hold()


def files_in_folder(folder, recursive=False):
    """Every file in a folder (and its subfolders if recursive), skipping hidden and junk files."""
    paths = []
    if recursive:
        for root, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            paths += [os.path.join(root, n) for n in names]
    else:
        paths = [os.path.join(folder, n) for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n))]
    return sorted(p for p in paths
                  if not os.path.basename(p).startswith(".") and os.path.basename(p).lower() not in JUNK)


def enable_drop(widget, on_drop):
    """Let files and folders be dragged onto the window from File Explorer or Finder.
    on_drop gets the list of dropped paths. Windows uses the plain Windows API (nothing extra to install);
    the Mac app uses tkinterdnd2, which the Mac build bundles. Returns True if drag and drop is on."""
    if IS_MAC:
        return enable_drop_mac(widget, on_drop)
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p)
        user32.CallWindowProcW.restype = LRESULT
        user32.CallWindowProcW.argtypes = (ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        shell32.DragQueryFileW.argtypes = (ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT)
        shell32.DragFinish.argtypes = (ctypes.c_void_p,)
        shell32.DragAcceptFiles.argtypes = (wintypes.HWND, wintypes.BOOL)
        WM_DROPFILES, GWLP_WNDPROC = 0x0233, -4

        hwnd = widget.winfo_id()
        dropped = []

        def poll():
            while dropped:
                on_drop(dropped.pop(0))
            widget.after(150, poll)

        def proc(h, msg, wparam, lparam):
            if msg == WM_DROPFILES:
                paths = []
                for i in range(shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)):
                    n = shell32.DragQueryFileW(wparam, i, None, 0) + 1
                    buf = ctypes.create_unicode_buffer(n)
                    shell32.DragQueryFileW(wparam, i, buf, n)
                    paths.append(buf.value)
                shell32.DragFinish(wparam)
                dropped.append(paths)  # picked up by poll(): calling Tk from in here would crash Python
                return 0
            return user32.CallWindowProcW(old, h, msg, wparam, lparam)

        widget._drop_proc = WNDPROC(proc)  # keep a reference so it isn't garbage collected
        old = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(widget._drop_proc, ctypes.c_void_p))
        shell32.DragAcceptFiles(hwnd, True)
        poll()
        return True
    except Exception:
        return False  # drag and drop is a convenience: the buttons still work


def enable_drop_mac(widget, on_drop):
    """Mac: accept files dropped from Finder anywhere on the window, using tkinterdnd2 if it's there."""
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        TkinterDnD._require(widget)

        def dropped(e):
            paths = list(widget.tk.splitlist(e.data))
            if paths:
                widget.after_idle(on_drop, paths)
            return e.action

        def register(w):  # Tk only sends a drop to the exact widget under the pointer
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", dropped)
            except Exception:
                pass
            for child in w.winfo_children():
                if not isinstance(child, tk.Toplevel):
                    register(child)

        register(widget)
        return True
    except Exception:
        return False  # drag and drop is a convenience: the buttons still work


class FilePicker:
    """Select Files / Select Folder / Add More / Clear row."""

    def __init__(self, parent, on_load):
        self.on_load = on_load
        row = self.row = ttk.Frame(parent)
        row.pack(fill="x", pady=(0, 10))
        ttk.Button(row, text="＋  Select Files", style="Accent.TButton", command=self.pick_files).pack(side="left")
        ttk.Button(row, text="Select Folder", command=self.pick_folder).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Add More", command=lambda: self.pick_files(add=True)).pack(side="left", padx=(8, 0))
        self.recursive = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="include subfolders", variable=self.recursive,
                        style="Bar.TCheckbutton").pack(side="left", padx=(14, 0))
        self.count = ttk.Label(row, text="No files", style="Pill.TLabel")
        self.count.pack(side="right")
        ttk.Button(row, text="Clear List", command=lambda: on_load([], False)).pack(side="right", padx=(0, 10))

    def pick_files(self, add=False):
        paths = ask_files()
        if paths:
            self.on_load(paths, add)

    def pick_folder(self):
        folder = filedialog.askdirectory(title="Pick a folder - every file inside will be loaded")
        if not folder:
            return
        paths = files_in_folder(folder, self.recursive.get())
        if not paths:
            tell(self.row.winfo_toplevel(), "📁  Empty folder", "No files found in that folder",
                 "" if self.recursive.get() else "Tick \"include subfolders\" to look inside its folders too.")
            return
        self.on_load(paths, False)

    def set_count(self, n, word="file"):
        self.count.config(text=f"{n} {word}{'s' if n != 1 else ''}" if n else f"No {word}s")


# ---------------------------------------------------------------- tab base
class Tab(ttk.Frame):
    go_text = "Go"
    empty_text = "Nothing here yet."

    def __init__(self, notebook, app):
        super().__init__(notebook, padding=(0, 14, 0, 10))
        self.app = app
        self.items = []
        self.plan = []
        # bottom bar is packed first so it always stays visible
        bottom = ttk.Frame(self)
        bottom.pack(side="bottom", fill="x", pady=(10, 0))
        self.summary = ttk.Label(bottom, text="", style="Summary.TLabel")
        self.summary.pack(side="left")
        self.go_btn = ttk.Button(bottom, text=self.go_text, style="Accent.TButton", command=self.go)
        self.go_btn.pack(side="right")
        self.missing_btn = ttk.Button(bottom, text="Remove missing", command=self.remove_missing)
        # holders for the Columns layout. Made before the cards so the cards draw on top of them.
        self.cols = ttk.Frame(self)
        self.side = ttk.Frame(self, width=360)
        self.side.pack_propagate(False)
        self.top = []  # rows that always go full width at the top (like Select Files)
        self.build()
        self.columns = None
        self.arrange(app.layout_mode)
        self.refresh()

    # ---- layout: Columns (rules left, list right) or Stacked (everything top to bottom)
    def arrange(self, layout):
        """Swap layouts. Both copies of the rules card are already built, so this only moves
        two cards: no rebuilding, so the page doesn't redraw piece by piece."""
        columns = layout == "columns"
        if columns == self.columns:
            return
        if self.columns is None:  # first time: the full-width rows at the top go in once and stay put
            for w in self.top:
                w.pack(in_=self, fill="x", pady=(0, 10))
            # the Columns holders and the narrow rules card go in once, and stay inside their holders
            self.side.pack(in_=self.cols, side="left", fill="y", padx=(0, 10))
            self.rules.cards[True]["outer"].pack(in_=self.side, fill="x")
            self.side.lift()
            self.rules.cards[True]["outer"].lift()
            self.main.lift()
        self.columns = columns
        self.rules.layout(columns)
        self.main.pack_forget()
        if columns:
            self.rules.cards[False]["outer"].pack_forget()
            self.cols.pack(fill="both", expand=True)
            self.main.pack(in_=self.cols, side="left", fill="both", expand=True, pady=(0, 10))
        else:
            self.cols.pack_forget()
            self.rules.cards[False]["outer"].pack(in_=self, fill="x", pady=(0, 10))
            self.main.pack(in_=self, fill="both", expand=True, pady=(0, 10))
        if self.head_hint:  # the long hint doesn't fit next to the title in the narrower list
            self.head_hint.config(text=self.short_hint if columns else self.long_hint)

    def preview_card(self, hint, columns, headings, widths, folder_bar=True):
        """The Preview card with its list and, under it, the folder bar."""
        body = card(self, "Preview", hint, fill="both", expand=True)
        self.main = body.master
        self.head_hint = self.main.winfo_children()[0].winfo_children()[-1]
        self.long_hint = hint
        self.short_hint = hint.split(".  Right-click")[0].split(".  Select")[0].rstrip(".") + "."
        self.col_widths = dict(zip(("#0",) + columns, widths))
        frame, self.tree = make_tree(body, columns, headings, widths)
        self.tree.bind("<Configure>", lambda _e: self.fit_columns())
        if not folder_bar:
            frame.pack(fill="both", expand=True)
            return
        bar = ttk.Frame(body, style="CardIn.TFrame")
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        frame.pack(fill="both", expand=True)
        self.folder_word = ttk.Label(bar, text="Location", style="CardHint.TLabel")
        self.folder_word.pack(side="left", padx=(0, 8))
        self.folder_lbl = ttk.Label(bar, text="", style="FolderBar.TLabel")
        self.folder_lbl.pack(side="left", fill="x", expand=True)
        self.folder_btn = ttk.Button(bar, text="Open", width=6, style="Card.TButton", takefocus=False,
                                     command=lambda: self._folder and open_folder(self._folder))
        self.folder_btn.pack(side="left", padx=(8, 0))
        self.folder_bar = bar
        self._folder = None

    def folder_paths(self):
        return self.items

    def fit_columns(self):
        """Share the list's width between the columns that show, keeping their proportions, so none gets cut off."""
        shown = self.tree["displaycolumns"]
        shown = list(self.tree["columns"]) if shown in ("#all", ("#all",)) else list(shown)
        cols = ["#0"] + shown
        width = self.tree.winfo_width()
        if width < 50:
            return
        total = sum(self.col_widths[c] for c in cols)
        for c in cols:
            self.tree.column(c, width=max(40, int(width * self.col_widths[c] / total)), stretch=False)
        place_heads(self.tree)

    def update_folder_bar(self):
        text, self._folder = folder_summary(self.folder_paths())
        if "where" in self.tree["columns"]:  # the Location column only earns its space when items come from several folders
            several = len({os.path.dirname(p) for p in self.items}) > 1
            shown = ("new", "where") if several else ("new",)
            if tuple(self.tree["displaycolumns"]) != shown:
                self.tree["displaycolumns"] = shown
                self.fit_columns()
        self.folder_lbl.config(text=f"📁   {text}" if text else "📁   Nothing loaded yet")
        self.folder_btn.state(["!disabled"] if self._folder and os.path.isdir(self._folder) else ["disabled"])

    def load(self, paths, add):
        if self.app.busy():
            return
        paths = [os.path.normpath(p) for p in paths]
        self.items = (self.items + [p for p in paths if p not in self.items]) if add else paths
        self.after_load()
        self.refresh()

    def after_load(self):
        pass

    def remap(self, mapping):
        self.items = [remap_path(p, mapping) for p in self.items]
        self.refresh()

    def bind_list_keys(self):
        """Delete/Backspace and a right-click menu take rows off the list (the files themselves stay put)."""
        for seq in ("<Delete>", "<BackSpace>"):  # BackSpace is the Mac "delete" key
            self.tree.bind(seq, self.drop_selected)
        for seq in RIGHT_CLICK:
            self.tree.bind(seq, self.list_menu)

    def selected_paths(self):
        """The loaded paths behind the selected rows. A folder row stands for every file in it."""
        out = []

        def add(iid):
            path = iid.split("::", 1)[-1]
            if path in self.items and path not in out:
                out.append(path)
            for kid in self.tree.get_children(iid):
                add(kid)
        for iid in self.tree.selection():
            add(iid)
        return out

    def drop_selected(self, _event=None):
        self.remove_items(self.selected_paths())
        return "break"

    def remove_items(self, paths):
        if not paths:
            return
        gone = set(paths)
        self.items = [p for p in self.items if p not in gone]
        self.after_load()
        self.refresh()
        n = len(paths)
        self.app.status.config(text=f"Removed {n} {'item' if n == 1 else 'items'} from the list. "
                                    "Nothing was deleted.", style="Muted.TLabel")

    def list_menu(self, e):
        """Right-click a row: a small menu in tidy's own style to take it off the list."""
        iid = self.tree.identify_row(e.y)
        if not iid or iid == "EMPTY":
            return
        if iid not in self.tree.selection():  # right-clicking an unselected row picks just that row
            self.tree.selection_set(iid)
        self.tree.focus(iid)
        paths = self.selected_paths()
        if not paths:
            return
        n = len(paths)
        label = "Remove from list" if n == 1 else f"Remove {n} from list"
        items = []
        if n == 1 and os.path.exists(paths[0]):  # look at it first, e.g. before cleaning up a duplicate
            p = paths[0]
            items += [("Open", lambda: self.open_item(open_file, p), None),
                      (SHOW_IN, lambda: self.open_item(show_in_folder, p), None)]
        items.append((label, lambda: self.remove_items(paths), None))
        PopupMenu(self.tree, items, footer=("Files stay where they are", None), width=230, at=(e.x_root, e.y_root))
        return "break"

    def open_item(self, how, path):
        try:
            how(path)
        except OSError as err:
            self.app.status.config(text=f"Couldn't open {os.path.basename(path)}: {err}", style="Warn.TLabel")

    def state_key(self):
        """What the preview depends on from outside this tab: the files and whether they still exist."""
        return (tuple(self.items), tuple(os.path.exists(p) for p in self.items))

    def refresh_if_changed(self):
        key = self.state_key()
        if key != getattr(self, "_last_key", None):
            self.refresh()
        self._last_key = key

    def set_summary(self, text, missing=0, clashes=0, no_taken=0, long=0):
        self.clashes = clashes
        if no_taken:
            text += (f"   ·   {no_taken} {'file has' if no_taken == 1 else 'files have'} no date taken, "
                     "so {date} and {time} use date modified")
        if clashes:
            text += f"   ·   {clashes} {'name' if clashes == 1 else 'names'} already taken (shown in yellow)"
        if long:
            text += (f"   ·   {long} new {'name is' if long == 1 else 'names are'} too long "
                     "(shown in yellow, will be skipped)")
        if missing:
            text += f"   ·   {missing} not found (shown in red, will be skipped)"
            self.missing_btn.pack(side="right", padx=(0, 10))
        else:
            self.missing_btn.pack_forget()
        self.summary.config(text=text, style="Warn.TLabel" if (missing or clashes or no_taken or long) else "Summary.TLabel")

    def remove_missing(self):
        self.items = [p for p in self.items if os.path.exists(p)]
        self.after_load()
        self.refresh()

    def show_empty(self, t):
        t.insert("", "end", iid="EMPTY", text="   " + self.empty_text, tags=("empty",))

    def refresh(self):
        if not hasattr(self, "tree"):
            return
        self._pending = None
        t = RowBuffer()
        self._build(t)
        commit_rows(self.tree, t)
        if hasattr(self, "folder_bar"):
            self.update_folder_bar()

    def add_items(self):
        """Ctrl+O / Cmd+O: add files to this tab's list (Rename Folders adds a folder instead)."""
        self.picker.pick_files(add=True)

    def schedule_refresh(self):
        """While typing, wait a moment and refresh once instead of on every key."""
        if getattr(self, "_pending", None):
            self.after_cancel(self._pending)
        self._pending = self.after(120, self.refresh)

    def go(self):
        if getattr(self, "_pending", None):  # finish any update still waiting from typing
            self.after_cancel(self._pending)
            self.refresh()
        if not self.plan:
            tell(self.app, "✦  Nothing to do", "Nothing would change", "Load items and set some rules first.")
            return
        if self.app.busy() or not self.confirm():
            return
        self.app.execute(self.plan, copying=self.copying(), verb=self.run_verb, on_done=self.after_run)

    def after_run(self, finished, kept):
        if finished:
            if kept:
                self.clear_after_run()
            return
        # stopped partway: take what's done off the list and leave the rest, so Go carries on from there
        if kept:  # (a moved item is listed under its new path by now; a copied one under its old path)
            done = {s if self.copying() else d for s, d in kept}
            self.items = [p for p in self.items if p not in done]
            self.after_load()
            self.refresh()

    def clear_after_run(self):
        """The files are done, so empty this tab's list."""
        self.items = []
        self.after_load()
        self.refresh()

    run_verb = "Renaming"
    item_word = "files"

    def confirm(self):
        n = len(self.plan)
        return self.ask(f"Rename {n:,} {self.item_word[:-1] if n == 1 else self.item_word}?" + clash_note(self.clashes), "rename")

    def ask(self, text, verb):
        """The Confirm box. A big job gets a warning with how many files and gigabytes it goes through."""
        count, size = job_size([src for src, _dst in self.plan])
        if not is_big_job(count, size):
            title, _gap, note = text.partition("\n")
            return ask_yes(self.app, "✦  Confirm", title, note.strip(), yes=f"{verb.capitalize()} {self.item_word}")
        return big_job_prompt(self.app, text.split("\n")[0], count, size, self.item_word, f"{verb.capitalize()} {self.item_word}",
                              extra=clash_note(self.clashes).strip())

    def copying(self):
        return False


# ---------------------------------------------------------------- tab 1: rename files
class RenameFilesTab(Tab):
    go_text = "Rename Files"
    empty_text = "Click  ＋ Select Files  to start"

    def build(self):
        self.picker = FilePicker(self, self.load)
        self.top = [self.picker.row]
        self.rules = RuleBox(self, "Rename", self.schedule_refresh, show_types=True, remember=True, show_all=True,
                             hint="Type {date}, {time} or {folder} in any box for the file's date, time or folder.",
                             notes={"suf": "Goes before the extension:\nBarrel + _LOD0 = Barrel_LOD0.fbx"})
        self.preview_card("Green = will change.  Yellow = name already taken.  Right-click or Delete to take rows off the list.",
                          ("new", "where"), ("Current name", "New name", "Location"), (250, 250, 260))
        self.bind_list_keys()

    def after_load(self):
        self.picker.set_count(len(self.items))

    def _build(self, t):
        self.plan = []
        if not self.items:
            self.show_empty(t)
            self.set_summary("")
            return
        r = self.rules.get()
        date_from = self.rules.date_from()
        missing = long = 0
        items, nums = numbering(self.items, r)  # Rename all: shown in the order they get numbered
        for i, p in enumerate(items):
            old = os.path.basename(p)
            if not os.path.exists(p):
                missing += 1
                t.insert("", "end", iid="F::" + p, text="  " + old, values=(MISSING, os.path.dirname(p)),
                                 tags=tags_for(i, missing=True))
                continue
            new = rename_file(old, r, p, date_from, *nums.get(p, (None, 1, True)))
            if new != old and too_long(new):  # the computer would refuse it, so it's left out and pointed out
                long += 1
                t.insert("", "end", iid="F::" + p, text="  " + old, values=(TOO_LONG, os.path.dirname(p)),
                                 tags=tags_for(i, extra=("clash",)))
                continue
            if new != old:
                self.plan.append((p, os.path.join(os.path.dirname(p), new)))
            t.insert("", "end", iid="F::" + p, text="  " + old,
                             values=(new if new != old else "—", os.path.dirname(p)),
                             tags=tags_for(i, new != old))
        clashes = find_clashes(self.plan)
        mark_clashes(t, "F::", clashes)
        no_taken = missing_date_taken(self.items, r, date_from)
        self.set_summary(f"{len(self.plan)} of {len(self.items)} files will be renamed", missing, len(clashes), no_taken, long)


# ---------------------------------------------------------------- tab 2: rename folders
class RenameFoldersTab(Tab):
    go_text = "Rename Folders"
    item_word = "folders"
    empty_text = "Click  ＋ Add Folder  to start"

    def build(self):
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(0, 10))
        self.top = [row]
        ttk.Button(row, text="＋  Add Folder", style="Accent.TButton", command=self.add_folder).pack(side="left")
        ttk.Button(row, text="Add All Folders Inside...", command=self.add_children).pack(side="left", padx=(8, 0))
        self.count = ttk.Label(row, text="No folders", style="Pill.TLabel")
        self.count.pack(side="right")
        ttk.Button(row, text="Clear List", command=lambda: self.load([], False)).pack(side="right", padx=(0, 10))
        self.rules = RuleBox(self, "Rename", self.schedule_refresh, show_all=True)
        self.preview_card("Green = will change.  Yellow = name already taken.  Right-click or Delete to take rows off the list.",
                          ("new", "where"), ("Current folder name", "New name", "Location"), (250, 250, 260))
        self.bind_list_keys()

    def add_folder(self):
        d = filedialog.askdirectory(title="Pick a folder to rename")
        if d:
            self.load([d], add=True)

    add_items = add_folder  # Ctrl+O / Cmd+O

    def add_children(self):
        d = filedialog.askdirectory(title="Pick a parent folder - every folder inside it will be added")
        if not d:
            return
        kids = sorted(os.path.join(d, n) for n in os.listdir(d)
                      if os.path.isdir(os.path.join(d, n)) and not n.startswith("."))
        if not kids:
            tell(self.app, "📁  Empty folder", "That folder has no folders inside it")
            return
        self.load(kids, add=True)

    def after_load(self):
        n = len(self.items)
        self.count.config(text=f"{n} folder{'s' if n != 1 else ''}" if n else "No folders")

    def _build(self, t):
        self.plan = []
        if not self.items:
            self.show_empty(t)
            self.set_summary("")
            return
        r = self.rules.get()
        missing = long = 0
        items, nums = numbering(self.items, r)  # Rename all: shown in the order they get numbered
        for i, p in enumerate(items):
            old = os.path.basename(p)
            if not os.path.isdir(p):
                missing += 1
                t.insert("", "end", iid="D::" + p, text="  📁  " + old, values=(MISSING, os.path.dirname(p)),
                                 tags=tags_for(i, missing=True))
                continue
            new = safe_folder_name(apply_rename(old, r, file_date(p), "", *nums.get(p, (None, 1, True))[:2],
                                                folder=os.path.basename(os.path.dirname(p)),
                                                clock=time_for(p, "modified")) or old)
            if new != old and too_long(new):
                long += 1
                t.insert("", "end", iid="D::" + p, text="  📁  " + old, values=(TOO_LONG, os.path.dirname(p)),
                                 tags=tags_for(i, extra=("clash",)))
                continue
            if new != old:
                self.plan.append((p, os.path.join(os.path.dirname(p), new)))
            t.insert("", "end", iid="D::" + p, text="  📁  " + old,
                             values=(new if new != old else "—", os.path.dirname(p)),
                             tags=tags_for(i, new != old))
        # deepest folders first so a parent rename doesn't break a child's path
        self.plan.sort(key=lambda sd: sd[0].count(os.sep), reverse=True)
        clashes = find_clashes(self.plan)
        mark_clashes(t, "D::", clashes)
        self.set_summary(f"{len(self.plan)} of {len(self.items)} folders will be renamed", missing, len(clashes), long=long)


# ---------------------------------------------------------------- tab 3: create folders
class CreateFoldersTab(Tab):
    go_text = "Create Folders"
    empty_text = "Click  ＋ Select Files  to start"

    def build(self):
        self.renames = {}
        self.dest_dir = None
        self.picker = FilePicker(self, self.load)

        # Group by and Output sit side by side under the file buttons, in both layouts
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(0, 10))
        self.top = [self.picker.row, row]

        # grouping card
        g = card(row, "Group by", side="left", fill="both", expand=True, padx=(0, 5), pady=0)
        self.mode = tk.StringVar(value="similar")
        # the four ways to group, two per line (so the card stays as short as it was with two)
        def choices(row, pady=0):
            line = ttk.Frame(g, style="CardIn.TFrame")
            line.grid(row=row, column=0, columnspan=2, sticky="we", pady=pady)
            for col in (0, 1):
                line.columnconfigure(col, weight=1, uniform="half")
            return line
        line = choices(0)
        ttk.Radiobutton(line, text="Name similarity", variable=self.mode, value="similar",
                        command=self.refresh).grid(row=0, column=0, sticky="w")
        by_date = ttk.Frame(line, style="CardIn.TFrame")
        by_date.grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(by_date, text="Date", variable=self.mode, value="date", command=self.refresh).pack(side="left")
        self.date_by = tk.StringVar(value=DATE_FOLDERS[0][0])
        self.date_btn = ttk.Button(by_date, style="Ghost.TButton", command=self.show_date_by)
        self.date_btn.pack(side="left", padx=(4, 0))
        ttk.Label(g, text="Shared name parts", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(26, 8), pady=2)
        self.min_tokens = tk.IntVar(value=1)
        step = ttk.Frame(g, style="CardIn.TFrame")
        step.grid(row=1, column=1, sticky="w", pady=3)
        ttk.Button(step, text="−", width=2, style="Card.TButton", command=lambda: self.step(-1)).pack(side="left")
        ttk.Label(step, textvariable=self.min_tokens, width=3, anchor="center", style="Card.TLabel").pack(side="left")
        ttk.Button(step, text="+", width=2, style="Card.TButton", command=lambda: self.step(1)).pack(side="left")
        ttk.Label(g, text="Ignore prefixes", style="Card.TLabel").grid(row=2, column=0, sticky="w", padx=(26, 8), pady=2)
        self.strip_var = tk.StringVar()
        ttk.Entry(g, textvariable=self.strip_var).grid(row=2, column=1, sticky="we", pady=3)
        line = choices(3, pady=(8, 0))
        ttk.Radiobutton(line, text="Prefixes I choose", variable=self.mode, value="prefix",
                        command=self.refresh).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(line, text="File type", variable=self.mode, value="type",
                        command=self.refresh).grid(row=0, column=1, sticky="w")
        ttk.Label(g, text="Prefixes", style="Card.TLabel").grid(row=4, column=0, sticky="w", padx=(26, 8), pady=2)
        self.prefix_list_var = tk.StringVar()
        ttk.Entry(g, textvariable=self.prefix_list_var).grid(row=4, column=1, sticky="we", pady=3)
        self.mark_date_by()
        g.columnconfigure(1, weight=1)
        self.apply_workflow(get_workflow(self.app.workflow))
        for v in (self.strip_var, self.prefix_list_var):
            v.trace_add("write", lambda *_: self.schedule_refresh())

        # output card
        o = card(row, "Output", side="left", fill="both", expand=True, padx=(5, 0), pady=0)
        self.action = tk.StringVar(value="move")
        rb = ttk.Frame(o, style="CardIn.TFrame")
        rb.grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(rb, text="Move files", variable=self.action, value="move",
                        command=self.refresh).pack(side="left")
        ttk.Radiobutton(rb, text="Copy files", variable=self.action, value="copy",
                        command=self.refresh).pack(side="left", padx=(16, 0))
        self.skip_singles = tk.BooleanVar(value=False)
        ttk.Checkbutton(o, text="Leave single files out of folders", variable=self.skip_singles,
                        command=self.refresh).grid(row=1, column=0, columnspan=3, sticky="w")
        self.use_file_rules = tk.BooleanVar(value=False)
        ttk.Checkbutton(o, text="Also rename files with the Rename Files tab", variable=self.use_file_rules,
                        command=self.refresh).grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Label(o, text="Put folders in", style="Card.TLabel").grid(row=3, column=0, sticky="w", pady=(8, 0), padx=(0, 8))
        self.dest_var = tk.StringVar(value="Same folder as the files")
        ttk.Entry(o, textvariable=self.dest_var, state="readonly").grid(row=3, column=1, sticky="we", pady=(8, 0))
        bb = ttk.Frame(o, style="CardIn.TFrame")
        bb.grid(row=3, column=2, sticky="e", pady=(8, 0), padx=(6, 0))
        ttk.Button(bb, text="Change", width=7, style="Card.TButton", command=self.pick_dest).pack(side="left")
        ttk.Button(bb, text="Reset", width=6, style="Ghost.TButton", command=self.reset_dest).pack(side="left", padx=(4, 0))
        o.columnconfigure(1, weight=1)

        self.rules = RuleBox(self, "Folder names", self.schedule_refresh, hint="Example: Add prefix  Props_  →  Props_Barrel")
        self.preview_card("Double-click a folder to rename it.  Right-click to take files off the list.",
                          ("new", "count"), ("Folder / File", "New name", "Files"), (300, 300, 60), folder_bar=False)
        self.tree.bind("<Double-1>", self.rename_folder)
        self.bind_list_keys()

    def apply_workflow(self, wf):
        """Fill the Group by box with the Workflow's starting values."""
        f = wf["folders"]
        self.mode.set(f.get("group_by", "similar"))
        self.min_tokens.set(f.get("parts", 1))
        self.strip_var.set(f.get("ignore", ""))
        self.prefix_list_var.set(f.get("prefixes", ""))
        self.refresh()

    def step(self, d):
        self.min_tokens.set(min(6, max(1, self.min_tokens.get() + d)))
        self.refresh()

    # ---- Group by Date: a folder per month, day or year
    def mark_date_by(self):
        label = next((f"by {name.lower()}" for key, name, _example in DATE_FOLDERS if key == self.date_by.get()), "")
        self.date_btn.config(text=f"{label}  ▾")

    def show_date_by(self):
        def pick(key):
            self.date_by.set(key)
            self.mode.set("date")
            self.mark_date_by()
            self.refresh()
        items = [("One folder per", None, None)]
        items += [(f"{name}   ·   {example}", lambda k=key: pick(k), None, None, key == self.date_by.get())
                  for key, name, example in DATE_FOLDERS]
        PopupMenu(self.date_btn, items, footer=("Date taken for photos, else date modified", None), width=250)

    def after_load(self):
        self.picker.set_count(len(self.items))
        if not self.items:
            self.renames.clear()

    def pick_dest(self):
        d = filedialog.askdirectory(title="Where should the folders go?")
        if d:
            self.dest_dir = d
            self.dest_var.set(d)
            self.refresh()

    def reset_dest(self):
        self.dest_dir = None
        self.dest_var.set("Same folder as the files")
        self.refresh()

    def folder_name(self, auto):
        base = self.renames.get(auto, auto)
        return safe_folder_name(apply_rename(base, self.rules.get()) or base)

    def _build(self, t):
        self.plan = []
        if not self.items:
            self.show_empty(t)
            self.set_summary("")
            return
        try:
            min_t = max(1, int(self.min_tokens.get()))
        except (tk.TclError, ValueError):
            min_t = 1
        if self.mode.get() == "similar":
            strip = [s.strip() for s in self.strip_var.get().split(",")]
            groups, left = group_similar(self.items, min_t, strip), []
        elif self.mode.get() == "date":
            groups, left = group_by_date(self.items, self.date_by.get())
        elif self.mode.get() == "type":
            groups, left = group_by_type(self.items), []
        else:
            groups, left = group_by_prefix_list(self.items, [s.strip() for s in self.prefix_list_var.get().split(",")])
        if self.skip_singles.get():
            for k in [k for k, v in groups.items() if len(v) == 1]:
                left.extend(groups.pop(k))

        frules = self.app.files_tab.rules.get() if self.use_file_rules.get() else None
        _order, nums = numbering(self.items, frules)  # Rename all numbers the files across all folders
        missing = 0
        for auto in sorted(groups, key=str.lower):
            members = groups[auto]
            fname = self.folder_name(auto)
            node = t.insert("", "end", iid="G::" + auto, text="  📁  " + self.renames.get(auto, auto),
                                    values=(fname, len(members)), open=True,
                                    tags=("folder", "changed") if fname != auto else ("folder",))
            for i, p in enumerate(members):
                old = os.path.basename(p)
                if not os.path.exists(p):
                    missing += 1
                    t.insert(node, "end", iid="F::" + p, text=old, values=(MISSING, ""),
                                     tags=tags_for(i, missing=True))
                    continue
                new = (rename_file(old, frules, p, self.app.files_tab.rules.date_from(), *nums.get(p, (None, 1, True)))
                       if frules else old)
                dst = os.path.join(self.dest_dir or os.path.dirname(p), fname, new)
                self.plan.append((p, dst))
                t.insert(node, "end", iid="F::" + p, text=old, values=(new if new != old else "", ""),
                                 tags=tags_for(i, new != old))
        if left:
            node = t.insert("", "end", iid="LEFT", text="  Not put in a folder", values=("", len(left)),
                                    tags=("empty",))
            for i, p in enumerate(left):
                t.insert(node, "end", iid="L::" + p, text=os.path.basename(p), tags=tags_for(i))
        clashes = find_clashes(self.plan, copying=self.copying())
        mark_clashes(t, "F::", clashes)
        self.set_summary(f"{len(self.plan)} files into {len(groups)} folders", missing, len(clashes))

    def rename_folder(self, _event):
        iid = self.tree.focus()
        if not iid.startswith("G::"):
            return
        auto = iid[3:]
        d = TextDialog(self.app, "Rename folder", "Folder name (the Folder names rules still apply after this):",
                       self.renames.get(auto, auto))
        if d.result:
            self.renames[auto] = d.result
            self.refresh()

    def state_key(self):
        # this tab can also use the Rename Files tab's rules
        extra = tuple(self.app.files_tab.rules.get().items()) if self.use_file_rules.get() else ()
        return super().state_key() + (extra,)

    def copying(self):
        return self.action.get() == "copy"

    @property
    def run_verb(self):
        return "Copying" if self.copying() else "Moving"

    def confirm(self):
        verb = "Copy" if self.copying() else "Move"
        folders = len({os.path.dirname(d) for _, d in self.plan})
        n = len(self.plan)
        return self.ask(f"{verb} {n:,} {'file' if n == 1 else 'files'} into {folders} {'folder' if folders == 1 else 'folders'}?"
                        + clash_note(self.clashes), verb.lower())


# ---------------------------------------------------------------- tab 4: find duplicates
class DuplicateOptions:
    """The "Find copies by" card: what files must share to count as copies, and where the extra copies go.
    Built twice like RuleBox (one copy per layout, sharing the same choices), so it plugs into Tab.arrange the
    same way."""

    def __init__(self, parent, on_change, settings=None):
        self.settings = settings
        self.on_change = on_change
        self.where = tk.StringVar(value="trash")
        chosen = clean_match((settings or {}).get("duplicates_by", DEFAULT_MATCH))
        self.by = {key: tk.BooleanVar(value=key in chosen) for key, _label in MATCH_BY}
        self.cards, self.notes = {}, []
        for columns in (True, False):
            # Columns: one tall card, everything top to bottom. Stacked: the two parts side by side, so the
            # list below keeps its room even at the smallest window size.
            body = card(parent)
            body.master.pack_forget()
            if columns:
                find = keep = body
            else:
                find = ttk.Frame(body, style="CardIn.TFrame")
                find.pack(side="left", fill="both", expand=True, padx=(0, 24))
                keep = ttk.Frame(body, style="CardIn.TFrame")
                keep.pack(side="left", fill="y")
            ttk.Label(find, text="Find copies by", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))
            ticks = ttk.Frame(find, style="CardIn.TFrame")
            ticks.pack(fill="x")
            for i, (key, label) in enumerate(MATCH_BY):
                box = ttk.Checkbutton(ticks, text=label, variable=self.by[key], command=lambda k=key: self.ticked(k))
                if columns:
                    box.pack(anchor="w", pady=(0, 4))
                else:  # two by two
                    box.grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 24), pady=(0, 4))
            note = wrap_to_width(ttk.Label(find, text="", style="CardHint.TLabel", wraplength=300 if columns else 480,
                                           justify="left"))
            note.pack(anchor="w", fill="x", pady=(4 if columns else 0, 0))
            self.notes.append(note)
            ttk.Label(keep, text="Extra copies", style="CardTitle.TLabel").pack(anchor="w",
                                                                              pady=(14 if columns else 0, 8))
            for value, label in (("trash", f"Move to the {TRASH_NAME}"), ("folder", "Move into a Duplicates folder")):
                ttk.Radiobutton(keep, text=label, variable=self.where, value=value, command=on_change).pack(
                    anchor="w", pady=(0, 4))
            if columns:  # (Stacked: the Preview hint already says how to pick another copy)
                hint = ("Which copy stays: the one without \"copy\" or \"(1)\" in its name, then the oldest. "
                        "Double-click a file in the list to keep that one instead.")
                wrap_to_width(ttk.Label(keep, text=hint, style="CardHint.TLabel", wraplength=300,
                                        justify="left")).pack(anchor="w", fill="x", pady=(4, 0))
            self.cards[columns] = {"outer": body.master}
        self.show_note()

    def chosen(self):
        return clean_match([k for k, v in self.by.items() if v.get()])

    def exact(self):
        return "contents" in self.chosen()

    def ticked(self, key):
        if not any(v.get() for v in self.by.values()):  # one box always stays ticked
            self.by[key].set(True)
            return
        by = self.chosen()
        if self.settings is not None:
            update_settings(self.settings, lambda s: s.update(duplicates_by=list(by)))
        self.show_note()
        self.on_change(rescan=True)

    def show_note(self):
        """A plain word under the boxes on how sure a match is."""
        by = self.chosen()
        if "contents" in by:
            text = "Exact copies only: tidy compares every byte, so two different files never match."
            style = "CardHint.TLabel"
        else:
            text = ("⚠  These may not be exact copies. Right-click a file and pick Open to check it "
                    "before cleaning up.")
            style = "CardWarn.TLabel"
        if "taken" in by:
            text += "  Files without a date taken are left out."
        for note in self.notes:
            note.config(text=text, style=style)

    def layout(self, columns):
        pass


class DuplicatesTab(Tab):
    go_text = "Clean Up Duplicates"
    empty_text = "Click  ＋ Select Files  or  Select Folder  to look for duplicates"

    def build(self):
        self.groups = []      # [(key, [paths])], the copy tidy keeps first
        self.groups_exact = True  # False when the groups only share a name, size or date taken
        self.keep = {}        # key -> path picked by double-click
        self.scanning = None  # (done, total) while a scan runs
        self._scan_id = 0
        self.picker = FilePicker(self, self.load)
        self.picker.recursive.set(True)  # copies are often in different subfolders
        self.top = [self.picker.row]
        # Tab.arrange lays it out like the rules card
        self.rules = DuplicateOptions(self, self.options_changed, self.app.settings)
        self.preview_card("Green = the copy that stays.  Double-click a file to keep that one instead.",
                          ("what", "place"), ("File", "What happens", "Location"), (280, 220, 260))
        self.short_hint = self.long_hint  # (the base class shortens hints that mention Select)
        self.tree.bind("<Double-1>", self.pick_keeper)
        self.held = None      # a scan that's waiting: too big to start without asking, or stopped
        self.scan_btn = ttk.Button(self.go_btn.master, takefocus=False)
        self.bind_list_keys()

    def after_load(self):
        self.picker.set_count(len(self.items))
        self.keep = {k: v for k, v in self.keep.items() if v in self.items}
        self.start_scan()

    def options_changed(self, rescan=False):
        """A new "Find copies by" choice means new groups, so look again. Extra copies only needs a new preview."""
        if rescan and self.items:
            self.keep = {}
            self.start_scan()
        self.refresh()

    def start_scan(self, confirmed=False):
        """Look for copies in the background, so the window stays usable on big folders. First a quick pass that
        only looks at sizes; if the files that need reading come to a big job, ask before reading them."""
        self._scan_id += 1
        scan_id, items, by = self._scan_id, list(self.items), self.rules.chosen()
        self.groups = []
        self.held = None
        self.show_scan_btn(None)
        if not items:
            self.scanning = None
            return
        self.scanning = (0, 0)
        result = {"by": by}

        def work():
            if "contents" in by:
                result["todo"] = match_groups(items, by)
            else:  # nothing to read through: the first pass is the answer
                result["groups"] = find_duplicates(items, by=by, stop=lambda: scan_id != self._scan_id)
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll_scan, scan_id, result, confirmed)

    def _read(self, scan_id, todo, result):
        self.show_scan_btn("stop")

        def work():
            result["groups"] = read_duplicates(todo, progress=lambda d, t: setattr(self, "scanning", (d, t)),
                                               stop=lambda: scan_id != self._scan_id)
        threading.Thread(target=work, daemon=True).start()

    def _poll_scan(self, scan_id, result, confirmed=False):
        if scan_id != self._scan_id:  # a newer scan took over, or Stop scan was pressed
            return
        if "todo" in result and "reading" not in result:
            todo = result["todo"]
            files, size = scan_size(todo)
            if is_big_job(files, size) and not confirmed:
                self.scanning = None
                self.held = {"files": files, "size": size, "why": "big"}
                self.refresh()
                self.show_scan_btn("start")
                n = len(self.items)
                if not ask_prompt(self.app, "⚠  Big scan", f"Read through {files:,} files to find copies?",
                                  [(f"{files:,}", "files to read"), (gigabytes(size), "in total")],
                                  f"Of the {n:,} files loaded, these share a size with another file, so tidy reads "
                                  "them to compare. It may take a while. Nothing changes while it looks, and Stop scan "
                                  "ends it any time.", (("Not now", False), ("Start scan", True)),
                                  cancel_value=False):
                    return  # stays paused: Start scan at the bottom starts it later
                if scan_id != self._scan_id:
                    return
                self.held = None
                self.scanning = (0, files)
            result["reading"] = True
            self._read(scan_id, todo, result)
        if "groups" not in result:
            self.refresh()
            self.after(150, self._poll_scan, scan_id, result, confirmed)
            return
        self.groups = result["groups"]
        self.groups_exact = "contents" in result["by"]
        self.scanning = None
        self.show_scan_btn(None)
        self.refresh()

    def remove_items(self, paths):
        """Take files off the list without scanning again: the groups only lose those files."""
        if not paths or self.scanning is not None:
            return
        gone = set(paths)
        self.items = [p for p in self.items if p not in gone]
        self.groups = [(k, [p for p in ps if p not in gone]) for k, ps in self.groups]
        self.groups = [(k, ps) for k, ps in self.groups if len(ps) > 1]
        self.keep = {k: v for k, v in self.keep.items() if v in self.items}
        self.picker.set_count(len(self.items))
        self.refresh()
        n = len(paths)
        self.app.status.config(text=f"Removed {n} {'file' if n == 1 else 'files'} from the list. "
                                    "Nothing was deleted.", style="Muted.TLabel")

    def stop_scan(self):
        """Stop looking. Nothing has been changed by a scan, so stopping is always safe."""
        if self.scanning is None:
            return
        done, total = self.scanning
        self._scan_id += 1  # the scan checks this between files (and inside big ones) and gives up
        self.scanning = None
        self.groups = []
        self.held = {"why": "stopped", "done": done, "files": total}
        self.show_scan_btn("start")
        self.refresh()

    def show_scan_btn(self, what):
        """Stop scan while scanning, Start scan when a big scan is waiting or was stopped, else hidden."""
        if what is None:
            self.scan_btn.pack_forget()
            return
        if what == "stop":
            self.scan_btn.config(text="Stop scan", command=self.stop_scan)
        else:
            self.scan_btn.config(text="Start scan", command=lambda: self.start_scan(confirmed=True))
        self.scan_btn.pack(side="right", padx=(0, 10), after=self.go_btn)

    def keeper(self, key, paths):
        k = self.keep.get(key)
        return k if k in paths else paths[0]

    def _build(self, t):
        self.plan = []
        self.extras = []
        if self.scanning is not None:
            done, total = self.scanning
            t.insert("", "end", iid="EMPTY", text="   Looking for copies...", tags=("empty",))
            self.set_summary(f"Checking {done} of {total} files with the same size..." if total
                             else f"Checking {len(self.items)} files...")
            return
        if not self.items:
            self.show_empty(t)
            self.set_summary("")
            return
        if self.held:
            h = self.held
            if h["why"] == "big":
                lines = ("Big scan: not started yet.", "Press Start scan when ready.")
                self.set_summary(f"{h['files']:,} files  ·  {gigabytes(h['size'])} to read")
            else:
                lines = ("Scan stopped.", "Nothing was changed.")
                self.set_summary(f"Stopped after checking {h['done']:,} of {h['files']:,} files")
            for i, line in enumerate(lines):  # short lines: the first column is narrow
                t.insert("", "end", iid=f"EMPTY{i or ''}", text="   " + line, tags=("empty",))
            return
        if not self.groups:
            t.insert("", "end", iid="EMPTY", text="   No duplicates. Every file here is one of a kind.", tags=("empty",))
            self.set_summary(f"No duplicates in {len(self.items)} files")
            return
        to_folder = self.rules.where.get() == "folder"
        exact = self.groups_exact
        dest = self.duplicates_folder() if to_folder else None
        freed = shown = 0
        for key, paths in self.groups:
            paths = [p for p in paths if os.path.exists(p)]
            if len(paths) < 2:
                continue
            shown += 1
            keep = self.keeper(key, paths)
            sizes = {p: os.path.getsize(p) for p in paths}
            low, high = min(sizes.values()), max(sizes.values())
            if exact:
                info = f"{len(paths)} copies  ·  {human_size(low)} each"
            elif low == high:
                info = f"{len(paths)} files  ·  {human_size(low)} each"
            else:
                info = f"{len(paths)} files  ·  {human_size(low)} to {human_size(high)}"
            node = t.insert("", "end", iid="G::" + key, open=True, tags=("folder",), text="  " + os.path.basename(keep),
                            values=(info, ""))
            for i, p in enumerate([keep] + [p for p in paths if p != keep]):
                if p == keep:
                    what = "✓  Keep"
                else:
                    what = "→  Duplicates folder" if to_folder else f"→  {TRASH_NAME}"
                    self.extras.append(p)
                    freed += sizes[p]
                    if to_folder:
                        self.plan.append((p, os.path.join(dest(p), os.path.basename(p))))
                t.insert(node, "end", iid="F::" + p, text=os.path.basename(p), values=(what, os.path.dirname(p)),
                         tags=tags_for(i, p == keep))
        if not self.extras:
            self.set_summary("No duplicates left")
            return
        n = len(self.extras)
        self.set_summary(f"{n} extra {'copy' if n == 1 else 'copies'} of {shown} "
                         f"{'file' if shown == 1 else 'files'}  ·  {human_size(freed)} to free up"
                         + ("" if exact else "   ·   may not be exact copies, so check them first"))
        if not exact:
            self.summary.config(style="Warn.TLabel")

    def duplicates_folder(self):
        """One Duplicates folder in the folder that holds everything loaded (or beside each file if
        they're on different drives)."""
        try:
            common = os.path.commonpath([os.path.dirname(p) for p in self.items])
        except ValueError:
            common = ""
        return lambda p: os.path.join(common or os.path.dirname(p), "Duplicates")

    def pick_keeper(self, _event):
        iid = self.tree.focus()
        if not iid.startswith("F::"):
            return
        node = self.tree.parent(iid)
        if node.startswith("G::"):
            self.keep[node[3:]] = iid[3:]
            self.refresh()

    def state_key(self):
        return super().state_key() + (self.scanning is None,)

    def go(self):
        if self.scanning is not None:
            return
        self.refresh()
        if self.held:
            tell(self.app, "✦  Scan first", "Press Start scan first", "Then tidy can find the duplicates.")
            return
        if not self.extras:
            tell(self.app, "✦  Nothing to do", "No duplicates to clean up", "Load files or a folder first.")
            return
        if self.app.busy():
            return
        n = len(self.extras)
        copies = f"{n} extra {'copy' if n == 1 else 'copies'}"
        count, size = job_size(self.extras)
        big = is_big_job(count, size)
        check = ("" if self.groups_exact else
                 "These only share what you ticked under Find copies by, so they may not be exact copies.")
        if self.rules.where.get() == "folder":
            title = f"Move {copies} into a Duplicates folder?"
            if (big_job_prompt(self.app, title, count, size, "copies", "Move copies", extra=check or None) if big
                    else ask_yes(self.app, "✦  Confirm", title, check, yes="Move copies")):
                self.app.execute(self.plan, on_done=self.after_run)
            return
        title = f"Move {copies} to the {TRASH_NAME}?"
        back = f"You can put them back from the {TRASH_NAME} if you need them." + (f"\n\n{check}" if check else "")
        if not (big_job_prompt(self.app, title, count, size, "copies", f"Move to {TRASH_NAME}", extra=back) if big
                else ask_yes(self.app, "✦  Confirm", title, back, yes=f"Move to {TRASH_NAME}")):
            return
        extras = list(self.extras)

        def work(stop, progress):
            done, errors = [], []
            for i, p in enumerate(extras):
                if stop():  # one file at a time, so Cancel never leaves one half moved
                    break
                progress(i, len(extras))
                try:
                    move_to_trash(p)
                    done.append(p)
                except Exception as e:
                    errors.append(f"{os.path.basename(p)}: {e}")
            return done, errors, stop()

        self.app.start_job(f"Moving to the {TRASH_NAME}", len(extras), work, self._trashed)

    def _trashed(self, result):
        done, errors, stopped = result
        self.app.forget_undo()
        if self.app._closing:
            return
        word = lambda k: "copy" if k == 1 else "copies"
        if stopped:
            msg = (f"Stopped. {len(done)} {word(len(done))} moved to the {TRASH_NAME}. "
                   f"The other {len(self.extras) - len(done)} weren't touched.")
            left = len(self.extras) - len(done)
            ask_prompt(self.app, "■  Stopped", "Stopped safely", [(f"{len(done):,}", f"moved to the {TRASH_NAME}"),
                                                                    (f"{left:,}", "not touched")],
                       f"Nothing was left half done. You can get the moved ones back from the {TRASH_NAME}."
                       + (f"\n\n{len(errors)} couldn't be moved." if errors else ""), (("OK", True),))
        else:
            msg = f"Done. {len(done)} {word(len(done))} moved to the {TRASH_NAME}."
            done_prompt(self.app, f"{len(done):,} {word(len(done))} moved to the {TRASH_NAME}", errors)
        self.app.status.config(text=("■  " if stopped else "✓  ") + msg.splitlines()[0],
                               style="Done.TLabel" if done and not stopped else "Muted.TLabel")
        if stopped:  # what's gone from its spot drops off the list; the rest stays for another go
            self.refresh()
        elif done:
            self.clear_after_run()


# ---------------------------------------------------------------- home page
HOME_TOOLS = [  # (name, what it does, tab index)
    ("Rename Files", "Prefixes, suffixes, find & replace, or one new name for all of them.", 0),
    ("Rename Folders", "Rename a set of folders, or every folder inside one.", 1),
    ("Create Folders", "Sort files into folders by shared name, by date or by file type.", 2),
    ("Find Duplicates", "Find copies of the same file, even with different names, and clear them out.", 3),
]
TAB_NAMES = ("Rename Files", "Rename Folders", "Create Folders", "Duplicates")  # short, so every tab fits


class HomePage(ttk.Frame):
    """What tidy opens on: the three tools as cards, and a place to drop files. Built from the same
    rounded cards, buttons and text styles as the tool pages, so it follows the theme like they do."""

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 14, 0, 10))
        self.app = app
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(0, 10))
        ttk.Label(head, text="What do you want to tidy?", style="Section.TLabel").pack(side="left", padx=(2, 0))
        ttk.Label(head, text="Pick a tool, or drop files or a project folder anywhere on this window.",
                  style="Muted.TLabel").pack(side="left", padx=10, pady=(3, 0))
        row = ttk.Frame(self)
        row.pack(fill="x")
        for i, (name, what, tab) in enumerate(HOME_TOOLS):
            outer = ttk.Frame(row, style="Card.TFrame", padding=(16, 12))
            outer.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 5, 0 if i == len(HOME_TOOLS) - 1 else 5))
            row.columnconfigure(i, weight=1, uniform="tools")
            inner = ttk.Frame(outer, style="CardIn.TFrame")
            inner.pack(fill="both", expand=True)
            title = ttk.Label(inner, text=name, style="CardTitle.TLabel")
            title.pack(anchor="w")
            desc = wrap_to_width(ttk.Label(inner, text=what, style="CardHint.TLabel", wraplength=200, justify="left"))
            desc.pack(anchor="w", fill="x", pady=(4, 12))
            ttk.Button(inner, text="Open", width=8, takefocus=False,
                       style="CardAccent.TButton" if i == 0 else "Card.TButton",
                       command=lambda t=tab: app.show_tab(t)).pack(anchor="w", side="bottom")
            for w in (outer, inner, title, desc):  # the whole card opens the tool, not just the button
                w.configure(cursor="hand2")
                w.bind("<Button-1>", lambda _e, t=tab: app.show_tab(t))
        # drop zone: a card like Preview, with the message in the middle
        body = card(self, "Drop files here", "tidy will ask what to do with them.", fill="both", expand=True, pady=(10, 0))
        mid = ttk.Frame(body, style="CardIn.TFrame")
        mid.place(relx=0.5, rely=0.45, anchor="center")
        ttk.Label(mid, text="Drop files or a project folder here", style="CardTitle.TLabel").pack()
        ttk.Label(mid, text="or", style="CardHint.TLabel").pack(pady=(4, 8))
        self.drop_btn = ttk.Button(mid, text="＋  Select Files", style="CardAccent.TButton", command=self.pick_files)
        self.drop_btn.pack()

    def pick_files(self):
        paths = ask_files()
        if paths:
            self.app.show_tab(0)
            self.app.files_tab.load(paths, False)

    def ask(self, paths):
        """Files were dropped on Home: ask which tool they're for."""
        app = self.app
        items = [("WHAT SHOULD TIDY DO?", None, None),
                 ("Rename these files", lambda: app.open_with(0, paths), None)]
        if any(os.path.isdir(p) for p in paths):
            items.append(("Rename these folders", lambda: app.open_with(1, paths), None))
        items.append(("Sort the files into folders", lambda: app.open_with(2, paths), None))
        items.append(("Find duplicates", lambda: app.open_with(3, paths), None))
        self.menu = PopupMenu(self.drop_btn, items, width=260)


# ---------------------------------------------------------------- settings
def settings_path():
    if IS_MAC:
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "tidy", "settings.json")


def _read_settings(path):
    """The settings saved in path, or None if the file is missing, damaged or not tidy's."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    # drop presets that can't be used (e.g. a hand-edited file) instead of crashing on them
    data["presets"] = [p for p in data.get("presets", []) if isinstance(p, dict) and isinstance(p.get("name"), str)]
    return data


def load_settings():
    """Your saved settings. If the file is damaged (say the PC lost power while tidy was saving),
    the backup from the save before is used, and the damaged file is kept as settings.damaged.json."""
    path = settings_path()
    data = _read_settings(path)
    if data is not None:
        return data
    if os.path.exists(path):
        try:
            os.replace(path, os.path.join(os.path.dirname(path), "settings.damaged.json"))
        except OSError:
            pass
    return _read_settings(path + ".bak") or {}


def preset_names(settings):
    return [p["name"] for p in settings.get("presets", [])]


def save_preset(settings, name, rules, workflow=None):
    """Add a preset, or replace the one with the same name (ignoring case). Kept in name order.
    Each preset is {"name": ..., "rules": {pre, suf, find, repl, types}, "workflow": id}.
    Presets saved before Workflows existed have no "workflow" and show up in every Workflow."""
    presets = [p for p in settings.get("presets", []) if p["name"].lower() != name.lower()]
    entry = {"name": name, "rules": {k: rules.get(k, "") for k in RULE_KEYS}}
    if workflow:
        entry["workflow"] = workflow
    presets.append(entry)
    settings["presets"] = sorted(presets, key=lambda p: p["name"].lower())


def presets_for(settings, workflow, show_all=False):
    """What the Presets menu lists: the Workflow's built-in starter first, then your own presets saved in
    this Workflow (plus older ones saved before Workflows existed). show_all lists every Workflow's."""
    current = get_workflow(workflow)
    flows = [current] + [w for w in WORKFLOWS if w is not current] if show_all else [current]
    out = [dict(w["starter"], starter=True, workflow=w["id"]) for w in flows if w.get("starter")]
    out += [p for p in settings.get("presets", []) if show_all or p.get("workflow") in (None, current["id"])]
    return out


PRESETS_FILE_KIND = "tidy presets"  # written into a shared presets file, so tidy can tell it's one of its own
PRESETS_FILE_NAME = "tidy presets.json"


def export_presets(settings, path):
    """Write your own presets (from every Workflow) to a file someone else can import. Returns how many.
    Only the rename boxes and each preset's name and Workflow go in: nothing about you or your files."""
    presets = [{k: p[k] for k in ("name", "rules", "workflow") if k in p} for p in settings.get("presets", [])]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"kind": PRESETS_FILE_KIND, "version": 1, "presets": presets}, f, indent=2)
    return len(presets)


def read_presets_file(path):
    """The presets in a shared presets file, cleaned up: only known boxes, only text, only Workflows this tidy
    has (a preset from an unknown Workflow shows in every Workflow). ValueError if it isn't a tidy presets file."""
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            raise ValueError("too big to be a presets file")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeError, json.JSONDecodeError) as e:
        raise ValueError(str(e))
    if not isinstance(data, dict) or data.get("kind") != PRESETS_FILE_KIND or not isinstance(data.get("presets"), list):
        raise ValueError("not a tidy presets file")
    known = {w["id"] for w in WORKFLOWS}
    out = []
    for p in data["presets"]:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip():
            continue
        rules = p.get("rules") if isinstance(p.get("rules"), dict) else {}
        entry = {"name": p["name"].strip()[:80],
                 "rules": {k: rules[k] if isinstance(rules.get(k), str) else "" for k in RULE_KEYS}}
        if p.get("workflow") in known:
            entry["workflow"] = p["workflow"]
        out.append(entry)
    return out


def import_presets(settings, presets, replace=True):
    """Add presets read by read_presets_file to your own. One with a name you already have replaces yours
    (replace=True) or is left out. Returns (how many were added, how many replaced one of yours)."""
    have = {n.lower() for n in preset_names(settings)}
    added = replaced = 0
    for p in presets:
        if p["name"].lower() in have:
            if not replace:
                continue
            replaced += 1
        else:
            added += 1
        have.add(p["name"].lower())
        save_preset(settings, p["name"], p["rules"], p.get("workflow"))
    return added, replaced


def delete_preset(settings, name):
    settings["presets"] = [p for p in settings.get("presets", []) if p["name"] != name]


def save_settings(data):
    """Save in one safe step: write a new file, then swap it in, so a crash never leaves half a file.
    The previous file is kept as settings.json.bak."""
    path = settings_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        if _read_settings(path) is not None:
            shutil.copy2(path, path + ".bak")
        os.replace(tmp, path)
    except Exception:
        pass  # not being able to save a setting should never stop the app


def update_settings(settings, change):
    """Change the saved settings without losing what another open tidy window saved meanwhile:
    read the file again, make the change, save it, and bring `settings` (this window's copy) up to date."""
    fresh = load_settings()
    change(fresh)
    save_settings(fresh)
    settings.clear()
    settings.update(fresh)


# Keyboard shortcuts: (key, what it does). With Ctrl on Windows and Cmd on a Mac, except Escape.
SHORTCUTS = (("z", "undo"), ("Return", "go"), ("o", "open"), ("Escape", "cancel"))


# ---------------------------------------------------------------- window size and place
WINDOW_MIN = (960, 720)      # everything still fits at this size
WINDOW_DEFAULT = (1000, 760)  # the first time tidy opens; after that it opens the way you left it


def _windows_screen_areas():
    """Every screen's usable area (without the taskbar) on Windows, the main screen first."""
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.windll.user32
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    areas = []

    def each(mon, _dc, _rect, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            r = info.rcWork
            area = (r.left, r.top, r.right - r.left, r.bottom - r.top)
            areas.insert(0, area) if info.dwFlags & 1 else areas.append(area)  # 1 = the main screen
        return True

    callback = proc_type(each)
    user32.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, proc_type, wintypes.LPARAM]
    user32.EnumDisplayMonitors(None, None, callback, 0)
    return areas


def _mac_screen_areas():
    """Every display on a Mac in points, the main one first, without the menu bar at the top."""
    import ctypes

    class CGRect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                    ("w", ctypes.c_double), ("h", ctypes.c_double)]

    cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGDisplayBounds.restype = CGRect
    cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    ids, n = (ctypes.c_uint32 * 16)(), ctypes.c_uint32()
    if cg.CGGetActiveDisplayList(16, ids, ctypes.byref(n)):
        return []
    main, areas = cg.CGMainDisplayID(), []
    for d in ids[:n.value]:
        b = cg.CGDisplayBounds(d)
        area = (int(b.x), int(b.y) + 25, int(b.w), int(b.h) - 25)
        areas.insert(0, area) if d == main else areas.append(area)
    return areas


def screen_areas(root):
    """The usable area (x, y, width, height) of every screen, in the units tidy's window uses, main screen first.
    If the screens can't be read, just the main screen."""
    try:
        areas = _windows_screen_areas() if os.name == "nt" else _mac_screen_areas() if IS_MAC else []
        areas = [a for a in areas if a[2] > 0 and a[3] > 0]
        if areas:
            return areas
    except Exception:
        pass
    return [(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())]


def place_window(saved, areas, frame=(0, 40)):
    """Where tidy's window opens and how big: (width, height, x, y).
    saved: {"w", "h", "x", "y"} from last time, or nothing. areas: from screen_areas().
    frame: the room the title bar and borders take beside the size (Windows counts only the inside).
    The window always ends up on a screen that's connected now, fully visible, and no bigger than that screen."""
    fw, fh = frame

    def fit(w, h, area):  # no bigger than the screen (on a small screen, even below WINDOW_MIN)
        return max(1, min(w, area[2] - fw)), max(1, min(h, area[3] - fh))

    def centred(w, h, area):
        ax, ay, aw, ah = area
        w, h = fit(w, h, area)
        return w, h, ax + max(0, (aw - w - fw) // 2), ay + max(0, (ah - h - fh) // 3)

    try:
        w, h, x, y = (int(saved[k]) for k in ("w", "h", "x", "y"))
    except (TypeError, KeyError, ValueError):
        return centred(*WINDOW_DEFAULT, areas[0])
    w, h = max(w, WINDOW_MIN[0]), max(h, WINDOW_MIN[1])

    # the screen holding the most of the window's top strip (where you grab it); none = that screen is gone
    def overlap(area):
        ax, ay, aw, ah = area
        across = min(x + w, ax + aw) - max(x, ax)
        return across if across > 0 and ay - 10 <= y < ay + ah - 40 else 0

    best = max(areas, key=overlap)
    if overlap(best) < 100:
        return centred(w, h, areas[0])
    w, h = fit(w, h, best)
    ax, ay, aw, ah = best
    x = max(ax, min(x, ax + aw - w - fw))  # slide it back if part of it hangs off the screen
    y = max(ay, min(y, ay + ah - h - fh))
    return w, h, x, y


# ---------------------------------------------------------------- main window
RESIZE_FRAME_MS = 33  # while you drag the window edge, tidy lays itself out at most this often (about 30 times a second)


def stop_full_repaints(window):
    """Windows only. Tk's window classes ask Windows to repaint every widget whenever a window changes
    size, even widgets that didn't move, so each step of dragging the window edge repainted all of tidy.
    Tk already redraws the widgets whose size changes, so tidy turns that off (once, for its window classes)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetClassLongPtrW.restype = ctypes.c_size_t
        user32.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_size_t]
        GCL_STYLE, CS_VREDRAW, CS_HREDRAW = -26, 0x1, 0x2
        for hwnd in (int(window.wm_frame(), 16), window.winfo_id()):  # the frame class and the widget class
            style = user32.GetClassLongPtrW(hwnd, GCL_STYLE)
            user32.SetClassLongPtrW(hwnd, GCL_STYLE, style & ~(CS_VREDRAW | CS_HREDRAW))
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("tidy")
        self.settings = load_settings()
        TEXT["screen"] = windows_scale_ratio()  # 100% = the size Windows recommends for this screen
        self.text_size = text_percent(self.settings.get("text_size", DEFAULT_TEXT_PERCENT))
        set_text_percent(self.text_size)
        self.restore_window()
        setup_theme(self)
        self.view = self.settings.get("view", "system")
        if self.view not in ("system", "light", "grey", "dark"):  # e.g. a theme from a newer tidy
            self.view = "system"
        self.mode = self.resolved_mode()
        set_theme(self, self.mode)
        self.iconphoto(True, *[self.logo_imgs[k] for k in ("256", "64", "32", "16")])
        self.undo_log = []  # (src, dst, was_copy)
        self.workflow = get_workflow(self.settings.get("workflow", DEFAULT_WORKFLOW))["id"]
        self.layout_mode = self.settings.get("layout", DEFAULT_LAYOUT)
        if self.layout_mode not in LAYOUTS:
            self.layout_mode = DEFAULT_LAYOUT

        # Everything sits on one panel that follows the window edge as you drag it, at most RESIZE_FRAME_MS
        # apart (see on_window_resize). Laying the whole window out again on every step of the drag, which
        # Windows sends far more often than the screen can show, is what made resizing lag.
        self.body = ttk.Frame(self)
        self._fit_job = None
        self._fit_at = 0.0
        self.bind_class("TidyWindow", "<Configure>", self.on_window_resize, add="+")  # the window only, not every widget

        head = ttk.Frame(self, padding=(22, 16, 22, 6))
        head.pack(in_=self.body, fill="x")
        ttk.Label(head, image=self.logo_imgs["40"]).pack(side="left", padx=(0, 10))
        name = ttk.Frame(head)
        name.pack(side="left")
        ttk.Label(name, text="tidy", style="Title.TLabel").pack(anchor="w")
        ttk.Label(name, text=TAGLINE, style="Tagline.TLabel").pack(anchor="w")

        # Workflow switch at the far right: change it any time
        self.workflow_btn = ttk.Button(head, style="Accent.TButton", takefocus=False, command=self.show_workflows)
        self.workflow_btn.pack(side="right", padx=(10, 0))
        self.mark_workflow()
        # Theme: one icon button that opens System / Light / Dark (remembered between runs)
        self.theme_btn = ttk.Button(head, text="▾", compound="left", takefocus=False, width=2,
                                    command=self.show_theme_menu)
        self.theme_btn.pack(side="right")
        # Text size: Aa opens a slider from 80% to 150% (also Ctrl or Cmd with + and -)
        self.text_btn = ttk.Button(head, text="Aa ▾", takefocus=False, width=5, command=self.show_text_menu)
        self.text_btn.pack(side="right", padx=(0, 10))
        ttk.Button(head, text="About", style="Seg.TButton", takefocus=False, width=7,
                   command=self.show_about).pack(side="right", padx=(0, 10))
        self.mark_view()

        bar = ttk.Frame(self, padding=(22, 8, 22, 12))
        bar.pack(in_=self.body, side="bottom", fill="x")
        self.status = ttk.Label(bar, text="Ready", style="Muted.TLabel")
        self.status.pack(side="left")
        self.undo_btn = ttk.Button(bar, text="↶  Undo Last Action", command=self.undo, state="disabled")
        self.undo_btn.pack(side="right")
        # shown only while a long job runs (see start_job)
        self.cancel_btn = ttk.Button(bar, text="Cancel", command=self.cancel_job)
        self.job_bar = tk.Canvas(bar, width=200, height=10, highlightthickness=0, bd=0)
        self.bar = bar
        self.job = None
        self._closing = False
        self.update_link = ttk.Label(bar, style="Update.TLabel", cursor="hand2")  # shown only if there's a newer tidy
        # a quiet "Check for updates" link in the same spot, for anyone who wants to look right now
        self.check_link = ttk.Label(bar, text="↻  Check for updates", style="Check.TLabel", cursor="hand2")
        self.check_link.bind("<Button-1>", lambda _e: self.check_now())
        self.check_link.bind("<Enter>", lambda _e: self._checking is None and self.check_link.configure(style="CheckHover.TLabel"))
        self.check_link.bind("<Leave>", lambda _e: self._checking is None and self.check_link.configure(style="Check.TLabel"))
        self.check_link.pack(side="right", padx=(0, 16))
        self._checking = None
        # an update parks the previous version beside this one; tidy removes it once that copy has closed
        self.after(5000, lambda: threading.Thread(target=clean_up_old_copy, daemon=True).start())
        if self.settings.get("check_updates", True):
            self._update_found = None
            threading.Thread(target=self._check_for_update, daemon=True).start()
            self.after(1000, self._poll_update, 20)

        # Tabs: every page is built once. Switching just puts the finished page on screen, so nothing is rebuilt.
        tabbar = self.tabbar = ttk.Frame(self, padding=(16, 0, 16, 0))
        tabbar.pack(in_=self.body, fill="x")
        # Only the page you see is on screen; the others are taken off and catch up on the window size
        # when you open them. On Windows every page on screen, even one covered by another, costs time
        # on each step of dragging the window edge, so keeping all five there made resizing laggy.
        stack = self.stack = ttk.Frame(self)
        stack.pack(in_=self.body, fill="both", expand=True, padx=16)
        stack.bind("<Configure>", lambda _e: self.fit_page(self.shown_page()))

        self.files_tab = RenameFilesTab(stack, self)
        self.folders_tab = RenameFoldersTab(stack, self)
        self.create_tab = CreateFoldersTab(stack, self)
        self.dupes_tab = DuplicatesTab(stack, self)
        self.tabs = (self.files_tab, self.folders_tab, self.create_tab, self.dupes_tab)
        self.tab_btns = []
        # width=0: each tab is as wide as its name, so all five fit beside the Layout switch
        self.home_btn = ttk.Button(tabbar, text="Home", style="Tab.TButton", takefocus=False, width=0,
                                   command=self.show_home)
        self.home_btn.pack(side="left", padx=(0, 4))
        for i, (page, label) in enumerate(zip(self.tabs, TAB_NAMES)):
            b = ttk.Button(tabbar, text=label, style="Tab.TButton", takefocus=False, width=0,
                           command=lambda i=i: self.show_tab(i))
            b.pack(side="left", padx=(0, 4))
            self.tab_btns.append(b)
        # Layout switch at the right of the tabs: Columns (rules left, list right) or Stacked (the long layout)
        # (hidden on Home, where there's nothing to lay out)
        self.layout_box = ttk.Frame(tabbar)
        self.layout_btns = {}
        for key, label in (("stacked", "Stacked"), ("columns", "Columns")):
            b = ttk.Button(self.layout_box, text=label, style="Seg.TButton", takefocus=False, width=0,
                           command=lambda k=key: self.set_layout(k))
            b.pack(side="right", padx=(4, 0))
            self.layout_btns[key] = b
        ttk.Label(self.layout_box, text="Layout", style="Muted.TLabel").pack(side="right", padx=(0, 6))
        self.mark_layout()
        self.home = HomePage(stack, self)
        self.current = 0
        self.home_showing = False
        self.show_tab(0)
        self.show_home()  # tidy opens on Home
        # drag files or folders from File Explorer onto the window (Windows)
        if enable_drop(self, self.on_drop):
            self.status.config(text="Ready. Tip: you can drag files or folders onto this window")
        # re-check files whenever you come back to the window (e.g. after renaming in Explorer)
        self.bind("<Activate>", self.on_activate)
        if "workflow" not in self.settings:  # first time tidy opens: ask what you work on
            self.after(300, lambda: WorkflowDialog(self))
        else:  # put back the Rename Files boxes and preset from last time
            last = last_setup(self.settings)
            if last:
                rules, preset = last
                self.files_tab.rules.set(rules)
                self.status.config(text=f'Restored your last setup: preset "{preset}"' if preset
                                   else "Restored your last Rename boxes", style="Muted.TLabel")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        mod = "Command" if IS_MAC else "Control"
        for keys, d in ((("plus", "equal"), 1), (("minus",), -1)):
            for k in keys:
                self.bind_all(f"<{mod}-{k}>", lambda _e, d=d: self.step_text_size(d))
        for key, action in SHORTCUTS:
            for k in {key, key.upper()} if len(key) == 1 else {key}:  # also with Caps Lock on
                self.bind_all(f"<{mod}-{k}>" if key != "Escape" else "<Escape>",
                              lambda e, a=action: self.shortcut(a, e), add="+")
        self._outside = None  # the Mac popup that a click elsewhere should close (see close_on_outside_click)
        self.bind_all("<ButtonPress>", self._click_anywhere, add="+")
        self._on_top, self._on_top_watch = [], False  # popups kept in front of tidy (see keep_on_top)
        self.bind("<Activate>", self.bring_popups_up, add="+")
        if IS_MAC:
            self.after(500, self._watch_holds)
        if IS_MAC:  # the "About tidy" item in the Mac menu bar opens tidy's own About window
            self.createcommand("tkAboutDialog", self.show_about)

    # ---- borderless popups (menus, the update prompt) on a Mac
    # On Windows a popup grabs the mouse and closes itself when you click outside it. On a Mac that breaks:
    # clicking the main window pushes the borderless popup behind it, out of sight, while its grab stays,
    # so every click after that is ignored and tidy looks frozen. So on a Mac popups don't grab;
    # instead any click outside the open popup closes it.
    # close=None: a popup that stays open (the update prompt, questions): a click outside brings it back up.
    def close_on_outside_click(self, win, close, bring_front=None):
        self._outside = (win, close, bring_front or win.lift)

    # ---- popups that stay in front of tidy (the update prompt, questions, dialogs) until you close them
    # Clicking tidy's window, the update link or switching apps and back could leave a popup hidden behind
    # tidy, with no way to get it back. Windows keeps a popup it knows belongs to tidy in front of it
    # (own_window), and on both systems a quick check puts it back on top if it ever ends up behind.
    def keep_on_top(self, *wins):
        """Keep these windows in front of tidy's window, in this order (a dim layer first, then the popup)."""
        self._on_top = [w for w in self._on_top if w.winfo_exists()] + list(wins)
        for w in wins:
            if w.overrideredirect():
                own_window(w, self)
        if not self._on_top_watch:
            self._on_top_watch = True
            self.after(250, self._watch_on_top)

    def bring_popups_up(self, e=None, force=False):
        """Put any open popup back in front of tidy, just above tidy's window (never above other apps)."""
        if e is not None and e.widget is not self:
            return
        self._on_top = [w for w in self._on_top if w.winfo_exists()]
        below = self
        for w in self._on_top:
            try:
                if not w.winfo_viewable():
                    continue
                if force or self.tk.getboolean(self.tk.call("wm", "stackorder", str(w), "isbelow", str(below))):
                    w.lift(below)
                below = w
            except tk.TclError:  # tidy is minimized or a window is just closing
                pass
        if force and self._on_top:
            top = self._on_top[-1]
            try:
                (top.focus_lastfor() or top).focus_force()
            except tk.TclError:
                pass

    def _watch_on_top(self):
        self.bring_popups_up()
        if self._on_top:
            self.after(250, self._watch_on_top)
        else:
            self._on_top_watch = False

    def popup_open(self):
        """True while a menu or dialog holds the window (a grab, or a Mac popup waiting for an outside click)."""
        if self.grab_current() is not None:
            return True
        win = (self._outside or (None,))[0]
        return bool(win and win.winfo_exists())

    def _watch_holds(self):
        """Mac: frozen without a spinning wheel means some window holds every click. A hidden or closed
        window must never do that (a Mac drops the clicks before tidy even sees them), so let it go."""
        try:
            held = self.grab_current()
            if held is not None and held is not self and not held.winfo_viewable():
                held.grab_release()
        except (tk.TclError, KeyError):
            pass
        self.after(500, self._watch_holds)

    # ---- keyboard shortcuts (Ctrl on Windows, Cmd on a Mac): see SHORTCUTS
    def shortcut(self, action, event=None):
        """Run a keyboard shortcut, but only in the main window with no menu, prompt or dialog open."""
        widget = getattr(event, "widget", None)
        try:
            if self.popup_open() or (isinstance(widget, tk.Misc) and widget.winfo_toplevel() is not self):
                return None
        except (tk.TclError, KeyError):
            return None
        typing = isinstance(widget, (tk.Entry, ttk.Entry))
        tab = None if self.home_showing else self.current_tab()
        if action == "undo":
            if typing:  # in a text box Ctrl+Z belongs to the typing, never to the files
                return None
            self.undo()
        elif action == "cancel":
            if not self.job:
                return None
            self.cancel_job()
        elif action == "go":
            if tab is not None:
                tab.go_btn.invoke()
        elif action == "open":
            if self.job:
                return None
            if tab is None:
                self.home.pick_files()
            else:
                tab.add_items()
        return "break"

    def show_about(self):
        """Open About, or bring it to the front if it's already open (the Mac menu bar can ask twice)."""
        about = getattr(self, "_about", None)
        if about is not None and about.winfo_exists():
            about.to_front()
        else:
            self._about = AboutDialog(self)

    def _click_anywhere(self, e):
        held = self.grab_current()
        if IS_MAC and isinstance(held, Dialog):  # a click on tidy while a dialog waits: show the dialog again
            path, clicked = str(held), str(e.widget)
            if not (clicked == path or clicked.startswith(path + ".")):
                self.after_idle(held.to_front)
            return
        if not self._outside:
            return
        win, close, bring_front = self._outside
        try:
            if not win.winfo_exists():
                self._outside = None
                return
            path, clicked = str(win), str(e.widget)
            if clicked == path or clicked.startswith(path + "."):
                return  # a click inside the popup: its own buttons handle it
            if close is None:  # a popup that stays open until ✕ or a button: just bring it back up
                self.after_idle(bring_front)
                self.after_idle(lambda: self.bring_popups_up(force=True))
                return
            close()
            if win.winfo_exists():  # it stayed open (the update is busy): keep it in front
                self.after_idle(bring_front)
                return
        except tk.TclError:
            pass
        self._outside = None

    def remember_setup(self, preset_name):
        """Remember which preset was just loaded (or None) and what the Rename Files boxes hold."""
        rules = self.files_tab.rules.get()
        update_settings(self.settings, lambda s: s.update(last_preset=preset_name, last_rules=rules))

    def on_close(self):
        if self.job:  # never close in the middle of a file: stop safely first, then close
            if self._closing or not ask_prompt(
                    self, "■  Still working", "Stop and close tidy?", (),
                    f"tidy is still {self.job['verb'].lower()}. It stops between files: what's already done stays "
                    "done, and nothing is left half done.", (("Keep working", False), ("Stop and close", True)),
                    cancel_value=False):
                return
            self._closing = True
            self.cancel_job()
            return  # _poll_job calls on_close again once the job has stopped
        # keep any edits made after loading a preset; if the boxes changed, it's no longer that preset
        rules = self.files_tab.rules.get()
        changes = {"last_rules": rules}
        if rules != self.settings.get("last_rules"):
            changes["last_preset"] = None
        update_settings(self.settings, lambda s: s.update(changes))
        self.save_window()
        self.destroy()

    # ---- workflows
    def mark_workflow(self):
        self.workflow_btn.config(text=f"Workflow:  {get_workflow(self.workflow)['name']}   ▾")

    def show_workflows(self):
        items = []
        for group in WORKFLOW_GROUPS:
            flows = [w for w in WORKFLOWS if w["group"] == group]
            if flows:
                items.append((group.upper(), None, None))
                items += [(w["name"], lambda w=w: self.set_workflow(w["id"]), None, None, w["id"] == self.workflow)
                          for w in flows]
        show_all = self.settings.get("show_all_presets", False)
        box = self.round_imgs["menu_chk_on" if show_all else "menu_chk_off"]
        PopupMenu(self.workflow_btn, items, width=300,
                  footer=("Show presets from all Workflows", self.toggle_all_presets, None, box))

    def set_workflow(self, wid):
        wf = get_workflow(wid)
        self.workflow = wf["id"]
        update_settings(self.settings, lambda s: s.update(workflow=wf["id"]))
        self.mark_workflow()
        self.create_tab.apply_workflow(wf)
        # the Workflow's starter preset goes into the Rename Files boxes (General has none, so they're emptied)
        self.files_tab.rules.set(starter_rules(wf["id"]))
        self.remember_setup(wf["starter"]["name"] if wf.get("starter") else None)
        loaded = f"Loaded the ★ {wf['starter']['name']} preset." if wf.get("starter") else "Rename boxes cleared."
        self.status.config(text=f"Workflow: {wf['name']}.  {loaded}", style="Muted.TLabel")

    def set_layout(self, layout):
        self.layout_mode = layout
        self.mark_layout()
        # only the page you're looking at changes now; the others catch up when you open them,
        # so the window redraws once instead of three times
        if not self.home_showing:
            self.current_tab().arrange(layout)
        # remember it once the new layout is on screen (saving the settings file is slower than the switch)
        self.after(200, lambda: update_settings(self.settings, lambda s: s.update(layout=layout)))

    def mark_layout(self):
        for k, b in self.layout_btns.items():
            b.state(["selected"] if k == self.layout_mode else ["!selected"])

    def toggle_all_presets(self):
        show = not self.settings.get("show_all_presets", False)
        update_settings(self.settings, lambda s: s.update(show_all_presets=show))

    def on_drop(self, paths):
        """Files or folders were dropped on the window: add them to the tab that's showing."""
        paths = [os.path.normpath(p) for p in paths if os.path.exists(p)]
        if self.home_showing and paths:
            self.home.ask(paths)
            return
        tab = self.current_tab()
        if tab is self.folders_tab:
            items = [p for p in paths if os.path.isdir(p)]
            word = "folder"
        else:
            recursive = tab.picker.recursive.get()
            items = []
            for p in paths:
                items += files_in_folder(p, recursive) if os.path.isdir(p) else [p]
            items = [p for p in items if os.path.basename(p).lower() not in JUNK]
            word = "file"
        if not items:
            self.status.config(text=f"Nothing added: drop {word}s here", style="Muted.TLabel")
            return
        before = len(tab.items)
        tab.load(items, add=True)
        added = len(tab.items) - before
        self.status.config(text=f"Added {added} {word}{'s' if added != 1 else ''}", style="Muted.TLabel")

    def on_activate(self, e):
        if e.widget is not self:
            return
        if self.view == "system":  # follow the Windows/Mac setting if it changed while away
            mode = self.resolved_mode()
            if mode != getattr(self, "mode", None):
                self.apply_mode(mode)
        self.current_tab().refresh_if_changed()

    # ---- light / dark
    def resolved_mode(self):
        if self.view == "system":
            return "light" if system_prefers_light() else "dark"
        return self.view

    def apply_mode(self, mode):
        self.mode = mode
        set_theme(self, mode)
        for t in self.tabs:
            t.refresh()  # redraw rows with the new stripe/colors

    def set_view(self, view):
        self.view = view
        update_settings(self.settings, lambda s: s.update(view=view))
        self.mark_view()
        self.apply_mode(self.resolved_mode())

    def mark_view(self):
        self.theme_btn.configure(image=self.round_imgs["ico_" + self.view])

    # ---- window size and place: opens the way you left it (WINDOW_DEFAULT the first time)
    def restore_window(self):
        areas = screen_areas(self)
        main = areas[0]
        self.minsize(min(WINDOW_MIN[0], main[2]), min(WINDOW_MIN[1], main[3] - 40))
        saved = self.settings.get("window")
        w, h, x, y = place_window(saved, areas)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self._normal_size = (w, h, x, y)
        # maximized last time: maximize again (its normal size is kept for when you un-maximize). Not on a Mac,
        # where zooming a window as it opens leaves Tk unsure of its state; there it opens at its normal size.
        if isinstance(saved, dict) and saved.get("maximized") and not IS_MAC:
            self.set_maximized()
        # note the size whenever the window itself changes (not while maximized). Its own tag, because
        # a binding on the window would also run for every widget inside it on each step of a resize.
        self.bindtags(("TidyWindow",) + self.bindtags())
        self.bind_class("TidyWindow", "<Configure>", lambda _e: self._note_window())

    def is_maximized(self):
        try:
            if self.state() == "zoomed":
                return True
            return not IS_MAC and os.name != "nt" and bool(int(self.attributes("-zoomed")))
        except (tk.TclError, ValueError):
            return False

    def is_fullscreen(self):
        try:
            return bool(int(self.attributes("-fullscreen")))
        except (tk.TclError, ValueError):
            return False

    def set_maximized(self):
        try:
            if os.name == "nt" or IS_MAC:
                self.state("zoomed")
            else:
                self.attributes("-zoomed", True)
        except tk.TclError:
            pass

    def _note_window(self):
        if self.state() != "normal" or self.is_maximized() or self.is_fullscreen():
            return
        m = re.match(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", self.geometry())
        if m:
            self._normal_size = tuple(int(v) for v in m.groups())

    def save_window(self):
        """Remember the window's size and place for next time (its normal size, even if it's maximized now)."""
        self._note_window()
        w, h, x, y = self._normal_size
        maximized = self.is_maximized() or self.is_fullscreen()
        update_settings(self.settings, lambda s: s.update(window={"w": w, "h": h, "x": x, "y": y,
                                                                 "maximized": maximized}))

    def show_text_menu(self):
        PopupMenu(self.text_btn, [("TEXT SIZE", None, None)], width=pt(10) * 26,
                  build=lambda box: TextSizeSlider(box, self))

    def step_text_size(self, d):
        i = TEXT_STEPS.index(self.text_size) + d
        self.set_text_size(TEXT_STEPS[max(0, min(len(TEXT_STEPS) - 1, i))])

    def set_text_size(self, percent):
        if percent == self.text_size:
            return
        self.text_size = percent
        update_settings(self.settings, lambda s: s.update(text_size=percent))
        set_text_percent(percent)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                tkfont.nametofont(name).configure(size=fs(10))
            except tk.TclError:
                pass
        set_theme(self, self.mode)  # the text styles pick up the new size; the window and buttons stay as they are
        for t in self.tabs:
            t.refresh()
        note = " (recommended)" if percent == DEFAULT_TEXT_PERCENT else ""
        self.status.config(text=f"Text size: {percent}%{note}", style="Muted.TLabel")

    def show_theme_menu(self):
        items = [(label, lambda k=key: self.set_view(k), None, self.round_imgs["ico_" + key], key == self.view)
                 for key, label in (("system", "System"), ("light", "Light"), ("grey", "Deep Slate"), ("dark", "Dark"))]
        PopupMenu(self.theme_btn, items, width=170)

    def shown_page(self):
        return self.home if getattr(self, "home_showing", True) else self.current_tab()

    def on_window_resize(self, e):
        """Follow the window edge live, but lay out at most once per RESIZE_FRAME_MS; the last size of a
        drag always gets laid out."""
        if e.widget is not self:
            return
        if not self.body.place_info().get("width"):  # the first time the window shows
            stop_full_repaints(self)
        wait = RESIZE_FRAME_MS - (time.monotonic() - self._fit_at) * 1000
        if wait <= 0:
            self.fit_body()
        elif not self._fit_job:
            self._fit_job = self.after(int(wait) + 1, self.fit_body)

    def fit_body(self):
        if self._fit_job:
            self.after_cancel(self._fit_job)
            self._fit_job = None
        self._fit_at = time.monotonic()
        self.body.place(x=0, y=0, width=self.winfo_width(), height=self.winfo_height())

    def fit_page(self, page):
        """Make a page fill the space under the tabs."""
        w, h = self.stack.winfo_width(), self.stack.winfo_height()
        page.place(x=0, y=0, width=w, height=h) if w > 1 else page.place(x=0, y=0)

    def show_page(self, page):
        """Put one page on screen and take the others off."""
        self.fit_page(page)
        for p in (self.home, *self.tabs):
            if p is not page:
                p.place_forget()

    def show_home(self):
        self.home_showing = True
        self.show_page(self.home)
        self.layout_box.pack_forget()
        self.home_btn.state(["selected"])
        for b in self.tab_btns:
            b.state(["!selected"])
        self.update_idletasks()

    def open_with(self, i, paths):
        """Open a tool with files that were dropped on Home."""
        self.show_tab(i)
        self.on_drop(paths)

    def show_tab(self, i):
        self.home_showing = False
        if not self.layout_box.winfo_manager():
            self.layout_box.pack(side="right")
        self.home_btn.state(["!selected"])
        self.tabs[i].arrange(self.layout_mode)  # catch up on a layout switch made on another page
        self.current = i
        self.tabs[i].refresh_if_changed()  # update the list before the page is shown, not after
        self.show_page(self.tabs[i])
        for j, b in enumerate(self.tab_btns):
            b.state(["selected"] if j == i else ["!selected"])
        self.update_idletasks()  # draw the new page now, in one pass

    def current_tab(self):
        return self.tabs[self.current]

    def execute(self, plan, copying=False, on_done=None, verb=None):
        """Run (src, dst) moves/renames/copies in the background, with a Cancel button at the bottom.
        on_done(finished, kept) is called on the window's thread afterwards: finished is False if Cancel was
        pressed, kept is the (src, dst) pairs that were done and kept (empty if the user put them back)."""
        verb = verb or ("Copying" if copying else "Moving")

        def work(stop, progress):
            return run_plan(plan, copying, stop, progress)

        def finish(result):
            log, errors, stopped = result
            self.undo_log = log
            self.undo_btn.config(state="normal" if log else "disabled")
            if not copying:
                mapping = [(s, d) for s, d, _ in log]
                for t in self.tabs:
                    t.remap(mapping)
            if self._closing:
                return
            n, total = real_steps(log), len(plan)
            past = {"Copying": "copied", "Renaming": "renamed"}.get(verb, "moved")
            if stopped:
                head = f"Stopped. {n:,} of {total:,} items were {past}."
                self.status.config(text="■  " + head, style="Muted.TLabel")
                stats = [(f"{n:,}", past), (f"{total - n:,}", "not touched")]
                problems = f"\n\n{len(errors)} couldn't be done." if errors else ""
                if n and ask_prompt(self, "■  Stopped", f"Stopped safely after {n:,} of {total:,}", stats,
                                    f"Nothing was left half done. Put the {n:,} back the way they were, or keep them? "
                                    "(Undo Last Action still works later.)" + problems,
                                    (("Keep them", False), ("Put them back", True)), cancel_value=False):
                    self.undo()
                    log = []
                elif not n:
                    ask_prompt(self, "■  Stopped", "Stopped before anything changed", (),
                               "Every file is just as it was." + problems, (("OK", True),))
            else:
                msg = f"Done. {n:,} {'item' if n == 1 else 'items'} {past}."
                self.status.config(text="✓  " + msg, style="Done.TLabel" if log else "Muted.TLabel")
                done_prompt(self, f"{n:,} {'item' if n == 1 else 'items'} {past}", errors)
            if on_done:
                on_done(not stopped, [(s, d) for s, d, _c in log])
            try:
                self.focus_set()  # out of the text boxes, so Ctrl+Z (Undo Last Action) works straight away
            except tk.TclError:
                pass

        self.start_job(verb, len(plan), work, finish)

    # ---- long jobs: they run in the background so the window stays awake and Cancel can be pressed
    def start_job(self, verb, total, work, finish):
        """work(stop, progress) runs in a background thread and must not touch the window. finish(result) runs
        here afterwards. Cancel only asks work to stop; work checks between files, so nothing is left half done."""
        job = self.job = {"verb": verb, "progress": (0, total), "stop": threading.Event(), "result": None,
                          "done": threading.Event(), "finish": finish}

        def run():
            try:
                job["result"] = work(job["stop"].is_set, lambda d, t: job.update(progress=(d, t)))
            finally:
                job["done"].set()
        for t in self.tabs:
            t.go_btn.state(["disabled"])
        self.undo_btn.state(["disabled"])
        self.status.config(text=f"{verb}...", style="Muted.TLabel")
        threading.Thread(target=run, daemon=True).start()
        self.after(60, self._poll_job, job, True)

    def _poll_job(self, job, first=False):
        if not job["done"].is_set():
            if first:  # only jobs that take a moment get the bar and Cancel, so quick ones don't flicker
                self._hidden = [(w, w.pack_info()) for w in self.bar.pack_slaves() if w is not self.status]
                for w, _info in self._hidden:
                    w.pack_forget()
                self.cancel_btn.config(text="Cancel", state="normal")
                self.cancel_btn.pack(side="right")
                self.job_bar.pack(side="right", padx=(0, 16))
            done, total = job["progress"]
            self.draw_job_bar(done / total if total else 0)
            if not job["stop"].is_set():
                self.status.config(text=f"{job['verb']} {min(done + 1, total):,} of {total:,}", style="Muted.TLabel")
            self.after(100, self._poll_job, job)
            return
        if self.cancel_btn.winfo_ismapped():
            self.cancel_btn.pack_forget()
            self.job_bar.pack_forget()
            for w, info in getattr(self, "_hidden", ()):
                info.pop("in", None)
                w.pack(**info)
        self.job = None
        for t in self.tabs:
            t.go_btn.state(["!disabled"])
        if self.undo_log:
            self.undo_btn.state(["!disabled"])
        if job["result"] is not None:
            job["finish"](job["result"])
        if self._closing:
            self.on_close()

    def draw_job_bar(self, frac):
        """A slim rounded progress line, like the one in the update prompt."""
        bar = self.job_bar
        bar.configure(bg=C["bg"])
        w = int(bar["width"])
        bar.delete("all")
        bar.create_line(5, 5, w - 5, 5, width=6, capstyle="round", fill=C["border"])
        if frac > 0:
            bar.create_line(5, 5, 5 + max(1, (w - 10) * min(frac, 1)), 5, width=6, capstyle="round", fill=C["accent"])

    def cancel_job(self):
        job = self.job
        if job and not job["stop"].is_set():
            job["stop"].set()
            self.cancel_btn.config(text="Stopping...", state="disabled")
            self.status.config(text="Stopping safely after the current file", style="Muted.TLabel")

    def busy(self):
        """True (and says so) while a long job runs, so nothing new starts on top of it."""
        if self.job:
            self.status.config(text="Busy: wait for this to finish, or press Cancel", style="Warn.TLabel")
            return True
        return False

    # ---- update notice: one quiet check on launch, nothing shown unless there's a newer version
    def _check_for_update(self):
        self._update_found = newer_release(fetch_latest()) or False  # runs in the background, never touches the window

    def _poll_update(self, tries):
        found = self._update_found
        if found is None and tries > 0:
            self.after(1000, self._poll_update, tries - 1)
        elif found:
            self.show_update(*found)

    def show_update(self, version, url, files=None, ask=True):
        self.check_link.pack_forget()  # the "tidy X is out" link takes its place
        link = self.update_link
        link.configure(text=f"⬆  tidy {version} is out. Get it")
        link.bind("<Button-1>", lambda _e: self.open_update(version, url, files))
        link.bind("<Enter>", lambda _e: link.configure(style="UpdateHover.TLabel"))
        link.bind("<Leave>", lambda _e: link.configure(style="Update.TLabel"))
        link.pack(side="right", padx=(0, 16))
        if ask and self.settings.get("skipped_version") != version:
            self.after(1500, self.ask_update, version, url, 20, files)

    # ---- "Check for updates" link: asks GitHub now (also when the check on launch is turned off)
    def check_now(self):
        if self._checking is not None:
            return  # already looking
        check = self._checking = {"latest": None}  # filled in by the background thread
        self.check_link.configure(text="Checking for updates…", style="CheckBusy.TLabel", cursor="")
        threading.Thread(target=lambda: check.update(latest=fetch_latest() or False), daemon=True).start()
        self.after(300, self._poll_check, check, 50)  # gives up after about 15 seconds

    def _poll_check(self, check, tries):
        latest = check["latest"]
        if latest is None and tries > 0:
            self.after(300, self._poll_check, check, tries - 1)
            return
        newer = newer_release(latest) if latest else None
        if newer:  # same as the check on launch: the link, and the prompt (even for a version skipped before)
            self._checking = None
            self.show_update(*newer, ask=False)
            self.open_update(*newer)
            return
        if latest:
            text, style = f"✓  You're on the latest version ({APP_VERSION})", "CheckOk.TLabel"
        else:
            text, style = "Couldn't connect. Check your internet and try again", "CheckFail.TLabel"
        self.check_link.configure(text=text, style=style)
        self.after(6000, self._reset_check_link, check)

    def _reset_check_link(self, check):
        if self._checking is check:
            self._checking = None
            self.check_link.configure(text="↻  Check for updates", style="Check.TLabel", cursor="hand2")

    def ask_update(self, version, url, tries, files=None):
        """Show the update prompt, but not on top of another window (like Choose your Workflow) or menu."""
        if self.popup_open() or "workflow" not in self.settings:
            if tries > 0:
                self.after(3000, self.ask_update, version, url, tries - 1, files)
            return
        self.open_update(version, url, files)

    def open_update(self, version, url, files=None):
        """Open the update prompt. If it (or another popup) is already open, bring that to the front instead,
        so a click on the update link never opens a second one or hides the first behind tidy."""
        if self.popup_open() or any(w.winfo_exists() for w in self._on_top):
            self.bring_popups_up(force=True)
            return
        UpdateDialog(self, version, url, files)

    def forget_undo(self):
        """After something Undo can't take back (like emptying copies into the Recycle Bin / Trash)."""
        self.undo_log = []
        self.undo_btn.config(state="disabled")

    def undo(self):
        """Put the last action back, in the background with a progress bar and Cancel, like any long job.
        Moved and renamed items go back to their old names; copies go to the Recycle Bin / Trash."""
        if not self.undo_log or self.busy():
            return
        log = list(self.undo_log)

        def work(stop, progress):
            return undo_steps(log, stop, progress)

        def finish(result):
            restored, left, errors, stopped = result
            for t in self.tabs:
                t.remap(restored)  # only what really went back
            self.undo_log = left  # after Cancel, Undo can put back the rest later
            self.undo_btn.config(state="normal" if left else "disabled")
            if self._closing:
                return
            done = real_steps(log) - real_steps(left) - len(errors)
            stats = [(f"{done:,}", "undone")]
            problems = ""
            if errors:
                stats.append((f"{len(errors):,}", "couldn't be"))
                more = f"\n...and {len(errors) - 8:,} more" if len(errors) > 8 else ""
                problems = "\n\nThese stayed as they are:\n" + "\n".join(errors[:8]) + more
            if stopped:
                stats.append((f"{len(left):,}", "not yet"))
                self.status.config(text=f"■  Undo stopped. {done:,} of {real_steps(log):,} undone.", style="Muted.TLabel")
                ask_prompt(self, "■  Stopped", "Undo stopped safely", stats,
                           "Nothing was left half done. Press Undo Last Action again to put back the rest."
                           + problems, (("OK", True),))
                return
            self.status.config(text="↶  Last action was undone." + (f" {len(errors):,} couldn't be." if errors else ""),
                               style="Muted.TLabel")
            ask_prompt(self, "↶  Undone", "Last action was undone" if not errors else "Undone, with a few problems",
                       stats if errors else (), problems.strip() or "Everything is back the way it was.",
                       (("OK", True),))

        self.start_job("Undoing", len(log), work, finish)

def self_check(report=None):
    """Open tidy, visit every page in every theme and both layouts, load a few files and close again, without
    touching your real settings or files. `tidy --self-check [report file]` runs it; the automatic checks use it
    to make sure a freshly built tidy.exe or tidy.app really opens. Returns 0 if all went well."""
    import tempfile
    import traceback
    global settings_path
    folder = tempfile.mkdtemp(prefix="tidy-check-")
    real_settings_path, result = settings_path, "ok"
    settings_path = lambda: os.path.join(folder, "settings.json")
    try:
        save_settings({"workflow": DEFAULT_WORKFLOW, "check_updates": False})
        files = []
        for name in ("Barrel_01.fbx", "Barrel_02.fbx", "T_Barrel.png", "Copy of T_Barrel.png"):
            files.append(os.path.join(folder, name))
            with open(files[-1], "w") as f:
                f.write("same" if name.endswith(".png") else name)
        app = App()
        app.update()
        for view in ("dark", "light", "grey"):
            app.set_view(view)
            for layout in LAYOUTS:
                app.show_home()
                app.update()
                for i, tab in enumerate(app.tabs):
                    app.show_tab(i)
                    app.set_layout(layout)
                    tab.load(list(files), False)
                    app.update()
        app.show_about()
        app.update()
        app.destroy()
    except BaseException:
        result = traceback.format_exc()
    finally:
        settings_path = real_settings_path
        shutil.rmtree(folder, ignore_errors=True)
    if report:
        with open(report, "w", encoding="utf-8") as f:
            f.write(result)
    elif result != "ok":
        sys.stderr.write(result)
    return 0 if result == "ok" else 1


if __name__ == "__main__":
    if "--self-check" in sys.argv[1:]:
        rest = sys.argv[sys.argv.index("--self-check") + 1:]
        sys.exit(self_check(rest[0] if rest else None))
    App().mainloop()
