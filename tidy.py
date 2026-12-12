"""
tidy
----
Three tabs: Rename Files, Rename Folders, Create Folders (group files by name similarity).

Run:  python tidy.py
Needs only Python 3.8+ (tkinter is included with the standard Windows/Mac installer).
"""

import json
import os
import re
import shutil
import time
import tkinter as tk
import webbrowser
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

APP_VERSION = "1.3.0"   # keep in step with the VERSION file
REPO_URL = "https://github.com/imi-imi/tidy"
PROFILE_URL = "https://github.com/imi-imi"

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
RULE_KEYS = ("pre", "suf", "find", "repl", "types")
DATE_TOKEN = "{date}"  # typed into a box, becomes the file's date, like 2026-03-14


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


def file_date(path):
    """The file's last-modified date as 2026-03-14 (cameras and recorders set it when the file is made)."""
    try:
        return time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(path)))
    except (OSError, TypeError, ValueError):
        return None


def apply_rename(stem, r, date=None, ext=""):
    """r = dict(pre, suf, find, repl, types). Find/replace first, then the prefix for the file type,
    then add prefix/suffix. {date} becomes `date` (today if none is given)."""
    date = date or time.strftime("%Y-%m-%d")

    def fill(text):
        return (text or "").replace(DATE_TOKEN, date)

    if r.get("find"):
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


def rename_file(filename, r, path=None):
    """path (optional) is where the file is now, so {date} can use the file's own date."""
    stem, ext = os.path.splitext(filename)
    new = apply_rename(stem, r, file_date(path) if path else None, ext) or stem
    if new == stem:
        return filename
    return safe_name(new + ext, filename)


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


def find_clashes(plan, copying=False):
    """Work out where each (src, dst) will really end up, the same way App.execute does.
    A name that is already taken (on disk, or by an earlier item in the plan) gets " (1)" added.
    Returns {src: final_dst} for only the items whose name clashes."""
    key = lambda p: os.path.normcase(os.path.normpath(p))
    gone, added, clashes = set(), set(), {}

    def taken(p):
        k = key(p)
        return k in added or (k not in gone and os.path.exists(p))

    for src, dst in plan:
        if src.lower() == dst.lower():  # same name, only the case changes: never a clash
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


FILE_TYPES = [
    ("All files", "*"),
    ("Images", "*.png *.jpg *.jpeg *.tga *.tif *.tiff *.exr *.hdr *.bmp *.gif *.psd *.webp *.dds "
               "*.PNG *.JPG *.JPEG *.TGA *.TIF *.TIFF *.EXR *.HDR *.BMP *.GIF *.PSD *.WEBP *.DDS"),
    ("3D files", "*.fbx *.obj *.blend *.gltf *.glb *.uasset *.spp *.sbsar *.ztl *.ma *.mb *.usd *.usda *.usdz "
                 "*.FBX *.OBJ *.BLEND *.GLTF *.GLB *.UASSET"),
]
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
        "ico_system": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABlUlEQVR42q2TMW4UQRBFf0+P18a7gCwhGckHgAgBB0DESFzAQuI+cAKusCGBBYHViIDIoQMICJCwxODd3pme6enume75DhZbC9gErF9Y+r/0S1UF/AHJjKS8pC5JZvgX0+n0wmit3XM9n7Ydn9Q1dy/T/IZSKgeAn4vmsYvpbWWD6bnEhoG+S++/L5qH52n+ig0Ap7p9EWIyiWTtEnXlSl3559q41zbEme9iPC3b/VXP+cxi0YRH1ve28ZHzygXTxkEbP39zdLQBAF+1vm3b7tCF3mtdPyApSGZQijkA6Mq/G0jOyrafV24wbaQ2Xp8Yc0dxqTkuiol1fTEr3Yfl2Ms6rOVeZYMpm26YV25YbfCtLHd+JR0BwKx0rxrXD0XT3AWADAC6Id7b3h7dTClRCCGuWNJAUkiJg/FWLkaU9y8arEMGAKMs/9K2XS2lFCR5lVYIwZTwzPrITqTPAJApxXw8Ficp8tOt8YYgmVZdeZZJReZCiO64KCY3NvOXPsSPu5PJD6WYr7/GtQ/pWk75Wp7pf9/5DEXYw/ojAlF3AAAAAElFTkSuQmCC",
        "ico_light": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAB40lEQVR42pVTO27bQBScR9G/IC4M5BT2CawUjgu3duUune0YSOdcQE1yAhc5ggGV6RN2agIDqdkQSBeIy8/K5K5IWpNCS4JSlACZhsu3+z4zOws4kPRIDkiK+99Oi/pTnJmzdt99uzMbQXIAAFNynyRVXt67uN8W6cNrg0lhz1VqbkTkGQAM0ORF/Y0iP1xHisgi0dVJlvHAFZWuo9LmliQzXb1zdLx1emluP5BkOjOn/Wk7fkqb66kuLgDgcjwelBWHZcXj0chNmZuHOLd3/RyQFJJeEAR+21Gp+ZGdNxNTk6Ymbd1MYm0P2/0gCPyNmpDciqJoV+XmcSmgqVVuard+DMNwh6S/kpRk5j3J78nMfgaAX6p8beoFVW7rRFsm2lLltl7GqiEApNpckfwYZ+bMx/9AGgGABeQtgDci+IOCH4bhzt8oRFG0S3KL5B7JlyS3OxH7gsTaHtq6J+K8mSg1P/qX+zwAiHN7l+TmAQBGI3plxeOy4vByPF66UxcXSpvrdQ8MACCdmVOSdGYZbDCS50xGpc1tl9s+jCzjQaKrk/6DibW5yp6qrz/Jvc4jqblJCnu+YqZ1Ou1dq7y8J8kpub8ydg9+L1EAeCLyTNLF5EtWNvrVC3/uji1cEYrIAgB+Axll5iSjC/krAAAAAElFTkSuQmCC",
        "ico_grey": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABnElEQVR42q1TzWoTURg938yYTpOSRGmIDAiShRSE0geQYh+h276ALyDduXJX7AP4Ctl03UWJLyEUF0GQDIaEyeRO5ubOzdw5XdhKq6WI6YFv83EO3/n+gD9A0iPp35P3SXp4CP1+/7cwy9hVlvvKcj/L2L2P81cFABjPFnvGunNtK95A24rGuvPxbLF3m3vHNgBMUn1kbFnqwk0TVZwmSr/5FcWpLtzU2LKcpProtuamZ0mSbHdZrEyu7cVoxDoAKKU6SqkOAIxGrOfaXiyLlUmSbJekkPRkMGBwcCDlNF1+CWv+6x/5vPfUhfVa/ck7AC+vTX63evV55hv9otEaGuu+brc33w4GDAQAxovF84a/EZui/LTd3jxOlPnAiq8gkl7bbIsn3541w4/TdHkSbgTvc1dE3a2tnx4A1OjvNMJARHgWx6rDCj2IzAXwBfAhMmeFXhyrjgjPGmEgNfo7APDwXv8BHgBYcZe5KUnKYRQ1J+JhCLJFwBFwIFviYRhFzQkph7kpacVdAsDaQ1x7jesf0qOc8qM80/++8xV3patnCv4eMQAAAABJRU5ErkJggg==",
        "ico_dark": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABkklEQVR42p1TvW7UQBj8PtsB6xChjbgyUqCDUNCSAokHoE3Dm9DxFLzAVVGqdJeXOFEjCpTE59v17Y/3dyhwEDpdbMGUuzuzs/PNEu0AQAGgpP/BYrH4QxTCHgthjwdRniQvl8uKiOh2o059TBdSu58b5V7fuxol3x+4a8258UkCwFraz8NeOUkGwBvlTnUftOojtEu2Ve4VAJ4SKK6vqWBmIOFL/biaORfgXDAymO/MDCLKYwJMRKQ15pH8N4CfMHOBnIWBO3l+eHgHgAeh/Q6IiHyOL2azR09zzkgppbquntVUvxzSHw2w2MmDAdBBVXDK8RMzY7VaTXdCa8yldp1QPq+lzW3Xpz6k1Aj7fhA+AFAOF/DO/FEREbWyv8oAGmHCWtq8NT4rGxqh7Id/HmMjTGiETVsbYfqEdtt/vW3NOwBHNzfqaLRILqYuAxDKoxEmrqWNGb/Rh/hj0/Ufh6cUD1X5jY3pUmrXBQA+A512rfXpohH+7Wi1//5MWuu5DTizAWda6/mu26lMyj3r5T7yL8P8dV2OpUOFAAAAAElFTkSuQmCC",
    },
}
LOGO = {
    "dark": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAABxElEQVQ4jZ2TT2sTURTFf28ymtF0Bgm1htSkJpZqF5aoiwq6ECEK2o2hUHDpyk2/Qhd+BBeupdCVuBDciEVwU9FuihWiC9tSNBRiMROdzDgvzXUXJ3/GgudyFo97zuW9895TAPnCdFmEh0AJsPg3AmBDKZZ2t6uvVD4/Xe4oeQmoQ4z9EEPUrcSIk14Bcv3do9YIU1fncfe2OWiHwwYoQSYNoIQI/SzOVrhUWaI4WxnoRXjREMQS/hZKuFaywUgSasBIIvFlmSLS3dMRU/FgPse9ubM8+nCZIISx82WSzjht3eLT68folttzDpPIAK2F5TfHSV5ZpGlfAA2pzAypzAwAtc1V9nfe9waRyRaFPlgnxrm7UKGRXWTn3QrfNp7R9pu0fuwOJGkKA378xlfWPoYURhP8auzh1jZj77Ingyi0FkINnQOI0wxkEMVvzyUMAdMmTgNgiAjD6NWraA1O4Q7OxHWs9LmhOjV6KufHvf8zt59gT9zorreeL+DV3kYlQSKVcuaA08MGuF9eEHrfCYMmrXoV9/NTpO13+wrWVXosW1ai/uszYcjNhO/93Dpm2WsYTCKcBMxDjAGKddXh/n69tvoHlLPvCI2A1psAAAAASUVORK5CYII=",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADeklEQVRYhb2WT2wbRRTGfzO7jh07thNa1wkulG7qthQE4k9UQKgnoIrURlwioVT00GNVLvRAj5V64MYFCaTCBSFEOSA4UIRQkBCVEIcKtSDFpI2sJNSWnDo1TprEdjw7HBzbNanj3XXIN3rSW828730zO3+e4AFYlhWt2j1nNeJN4BAQZXtQBKYF+htTVj5Op9PFeoeoO4/tP/yGtvkC2L1NSdvhrq3FRHY+NdkQsJH8KmD+z8nrqNpajGbnU5PCsqxoRflmdmDm/8VCwKeSRjAcfxc4ucPJAUJKyaIRiT7yAZBwExk/8CKvn73M4WMTFLK3WLmX9SZBEJaitttd4ej4RcJ7koT3JDk6ftFbcgDNIdPWOuJkrBCgdc33h+Mo1fR1vcM9+qXTkceea14Jym61biDR0MlMKTg/8SimFKBBqVZzwtGWW9N++YIBybPJEGfGBnnhyT4+vTTClWsSn6EaM9fCJJZ8uSXufn6W1YKzjdnx4tEafMF+AHbvH+GpvuPMrwUbewAjyCtnPmuNsRXXvzpP5o+rDgRssYFW1xS//blEyTrOcHKWT9LnUNroPC0MEs+Mkbn5XWcBTvZvdvpXvs2co6KcJK8hd/vaFj+3CTGYsBydocjQESJDT4OQnBg/xWzpCABqvUTqh0stY1cWblH4+3dHQk1HMoGl7BRL2SmG9/by2mCMz+eeYFUFqa5XuHP9ijOShwnY6hQ8DDN3Vvko9TaYQQCqNrjlaBHgJbZc8WFuVBJ2/R7wLMBDtLJB2E2/GwWOTsEmAQqEavpdLMDW90A7VCtlhG/jQ/rxwlGH48foQZRXCo13wMaPGdzlXYDGfbufS7U8RgMHT3pgqTUjFIq6riiE0UPEGkXr2ur3JV7F378Pf/8woaERTP8A5ULaGVcs/rjrHyiMHg6+NUlPdF/bMZmfL3Bv6suOXFJrXdRa48bsapm5H9+hUlreVJzUrXfopc5c6IIEpt2uAMDawg3SX4+xNPfLpgJFKU1x5vuOHEIzLXbF9l4Qgve9iKjDF0oQiD+P4Y+ibUUpf5Py4lTHOA3viYEBKyrNym0g1o0I99A5octJWSiki0h7AnS1q+LOna0jOZXP55clwGIuO4nUo8DCDkw9h2R0MZf5CaBR4qytLKd7A77LGrMIhIE+ILBNSf9BcEPbfCipnF68m/ur3vEvCXkFDWXcO54AAAAASUVORK5CYII=",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEOklEQVRYhc2ZS2wbZRDHf9/njfNwnCYkThsnSprQN1VLCqEkUIRUBAoN4oDCowdEgYreuXJAvQMnhCq1SFRCSFRwSMXrwOPQlIYeoCSFqC1RmjhugoOteu04seMdDq3dOrYUb3ar9L+aw453//vfmW9mZ9eKYqj2zh0DlqUGlaIPaAFqShznBhYQwijOKy1npibGvwGkQMzdO22d2/coUSeBnnskaBWo30TL26GJ8dG8Jy+uY1s/6C+B2vURl4epFIPTk+M/kBPY1rl9D5Yavg/E5WAqS/VNT/89pgGFJSdAam+l/74wvyjrFKBUsH3HCwoZWu+QlYSyBgyFvOyUp3XXU3T1HCIZvcHYj5+SXoi7I1DUoAHS64QjuOsAB4+dAHWr3pq37uf7D191RyDSpxHV4mS5bO4ewBKFZYFlQVNHN7UPtLm0FFXQECzbTVgpkNvtVFdUkbUKf/d4q5HCfrtW+LTdM6q8msd3+/P7lpCPXs7chG2Be7f6eOyhOwLFKhYorgQvJ1CEck0hvDEQYPBgI7XVGkSwLMiuMDucq5lRzs12bKrklWcDPLe/np2dt5bsr5/1MjwR4FK6itkVae168gjpZLTAt7yUZPr3IZKxkK0Iqpa2LWUlpKZK83RPEx+8uxu/d4Gvw4cZiT1BYrmu7ItlUjf56aN+Fs1I2ed4/P6G98siXxbmZRvN+46Qylbz1cxrLGUrbWVMG1WYc1eIh/8qW2BZKc5hITbDWHQH6ayx5mo15ydtNSBPbV15EQRYTieJRCLQfIBlI4AIKLJYsnqtpcx/ufbzx9wYPWvrhtSmYNeam4JHK44fP8Yf6ijxzIa8f/iTfhJzV9ZKWwDbffBu+H0eGqpT1BuxwkbtYh80nDySYmaGkxe7qd+yucAvtzc3YDglWEp7igrGxQBiOGXLPUkKne6pNJwyiRQPCJKfl5zDVh8shWyJCcY9eWA4HT2ymVRRirWudG2kcVwkmcVEUQSN6kantHlop1N5KjZZNG7VtOxz7QXU1jxYypJzfxYNrI27DuP1tbgyD6rAxnZHi0VpDztfP4fXHyzwW5kk5tQ50okwWlewvHST+dHTZBKz9vidCgQIPHyUTX3vrXpcOhHm6hfPYGWSZXNrQRYEZ1vk0inMmZGiVK80oyaIr7XPDndSI4SdrmSxskx9+ybx67+sKjKTjNjhDnt8vg2Pgux1mGUku0T82hCL0at4fEF0dTOyogajl09zc/zz8jmVDKmmja0DiLI3RZYBXVGLt/5BPN46RCwy8etkEjZfmIRDClCNgbZhwNE3GtchjPw3H+rVgFiad0DMdfoWWMpMMfRbgGiA2FxoVJQeBMz1DhxgipKXorNTlwE8OW8qGf+nqrL+LEoeAdrWRZriAlnPi9H50IU7rhKHNTS1Pq+UDCL0Aa339G8ICCGcF63PxCKh71ZOav8D8glWg1hXWgEAAAAASUVORK5CYII=",
        "64": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAABmJLR0QA/wD/AP+gvaeTAAAG3klEQVR4nN2bW2wcVxnHf2dmZ732bnxZanvtbBzf4zRpUd0qQOMGVIWkIJRIeaAgIVEVqkhIkQqiCCIheCJ9QPSprUIfQFBVROWilouUlkhJShoqKlSlCbZTh2Y3zsYue/E13tucw4Nrx5e92ObsTPBP+l7OnDnnf7455zuXmRGsgba23k5lmIcF7FeKNiCE4J613OsYijgwJgRR4E2h5GuRyPCH5W4TpS62de4aULY8gWBAq1jneMtQ6vuRyNDbxTIUdEA4vCsoPPZLwJGKynMIIfgdtvVUNPp+atW1lQnh8M4eTPU60OeYQmcYMZR5OBq98q+licscsH17z04b8wLQ4Lg8Z0hJIR+OXb86tJCw6IBweFcQj/13FD2uyXOGD2VO7onFrsYBjMVkM/cSSvWAYpNbh2GJFxeaLZif5gakEG+580DcQSoGYtHhCwaAjTjh/oNx1gzETwBEqL2v3ZSq7IJhM5IXdHpMWx5BlFwPacNbU8v9B4/SunMvALHBC1w6fZLs7SlH6l+JpTjkAfbP94vK4q2p5YvfPUVdU8diWkNrH+H7HuUvP/2yK05Q8HlDCdqcqGz3gaNsaexAKpbZlsYOdh846oSE1Qi2GULR4kTQaekdQEkKWkvvgDvBUNLqcWrVZ/q2IIuMNNO3xQkJhfiER6G0RkDDmC9OrmitUvNWCKVAORCHCiA8ukvsDvtQSvHBjfSydPXxmC9EMcc4gXYH9PcFijpAycL3uOkAYw151sUDO/z09wVWpa+M/ivNLTw63e+1BAc/XQ/AD1+EbO5O2eVigFvdwNA1o1iW4NljHTTWWzTWWzx7rAPLEndmHFna3NoWiJZw94ZcbxiC7rCPB3r9PLgzwMHPNNBYby3Lk5r18LeROq7c9JPe9gQJ0YsqMOnk5qYYPnuyZH2Z6TjjH1wgPTW+EblF0R4El2JW+WnY9klagz1E5gLITOGebvpqufexZ8qWl8/M8s9Xv0fs8hvaNIqWcJeWwee1BL96/pvsC18C4GJyH6+MPkleWmXvXQ/5zCxnnjugrScYugaTJ7CVU4nvMJWvYypfx8s3niRrW2Wj/3rN8Ppp7Na3dNY2BEyrhpxt8d7EgwDkbL1Pfnld1drK8uiafGb+c4256TjXZrtBiYrN7UpJEtff1bZw1rYQktLm/T8cZ2SinWvT3UV3fv+rjZz/OVNjQ2tQtDZEaGun1mdV17KDcP9XqAl2gLjj3+1dO5gt8jrRzmVIRd8tWW56aozxwdN8NHxGp1xEqFWvA4rxwgvHOZN6nJn86mXy3MQo55/7rBMyVqF9L7ASn9fgiS81c6jjHMd6f0Zr1WjBru0WFV0IAaSzkl/+aZyHvvAN/pp8nJlc4Y2SW3icOoj487/3kq1Z3XiYn49dOhCpfA9YYCIdwOcrfE1u5iGwQNntsEt4nOp5ssRYl3y8NHUBj1M1l4r2ykUPODoE7spDUafqLn8s7g6O9YBSh5+y9MdqFcWxIGhn54rGAGH4Nn8QzKVnqCpSleENuBYEK74XWCCfnV6MAysNowpPddApKctwzAHpydGSx+L+pt1OSVmGtvcC5Wx27HLRHqAU1HU95sp7AaOkKo02O36p5GFnQ98RfMEeR7QsNceGwFx8kMz0raJHXcLw0XvkFPfc9zUsf7NTshCNzW2Ohd/mPd8mtOfpNeW1M9PI3CzC8mFaATKTEeKXfkHi8stal46mP1D3Y22llSE7ESF4/9cRwiybV5hVGN4AhukDYeDxBand/ihCmMzcLPr1+7oxawK1Pyr334Au7Nw0ys7hDz+y4aBVHXqI1NBvsLMzOiQpQ0BSR0lrJf7eSWZGL274WBxMqpv6tckxUNxyct5RUhI9/S1mYv/Y+CuyfEaXnpihhIjqcudasdMJIn/8KhODp9Y9c+XTk9yOvaNHiFI3zJpAoBk4qKfE9VRuMx15g9kbZxFVQby1nShEycZLO8+ts0+TSVzRIkHA8yIUam/Py7zrH0tb/q1Ut+zB19SPt74L01uP4fWDUtjpBJnkMBODvyaTHNRWpynMTgEQbAqfF/CItpL/HxCcS4yPfs7D/F9VzyC56NR0eDegkMdZ2A0mxkffAX7vtiinEIhXkx/F3mbpdjifNZ4CddX5/ZjjdjWXFYufpy86YHIymkKqw8Cqnws3ESmh1KHJyehiG5ftBhOJ2JCB+BSg7wuEu4cRpNwbj8eGlyau2pXcvj2V9FoNrwihuoB7HZVYGRTwW5m3DqVSo6MrL5aM+sGm1oeRnAD2VVRihRCIc0ryg2Ty5sXiedZAfSjUbtjisFBivxKiHaVCcJf9Pg9xhBgTSl1H8KadU69NTNyKlLvpv0Ncp4B/N0ySAAAAAElFTkSuQmCC",
        "256": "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",
    },
    "light": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAAB2ElEQVQ4jZWRO2tUURSFv33uncyQhwQS0OCAhcHRwkIkYJHG3k7stcug4A/wLyiKItqIP8AilYhNCCOKoEhIhCEpgoUYQTOaTMb73GdbJJPJjVfBBas4+7H22vsA0OnGzSjJltNc41y9/YtprnGUZMudbtyk35yrevXe/oe5qu9046YbCl0TRMzgIHdimH+fsxMX432CyFDg5sJQ3KndQBHPP2Tcf5mSpsaVC5U/C4DQuYYzrGpmDOjRr2+IEo/PPFHiKeYPEKuGAPsGfEbSfsp2e5725m00r7P4MeXLplIbEq5erHJkWIouBjsBUuHT+DUetE/wbmsKUFbWlZX13fRsI+DcycE6ZiC9KDXnXEF144fSWnjFvddnuDw7wqWZGqPDQn0iKNR57w852MOx8YBo7DxZGjExKjTq4f7EgzCDsH+QwzAvaK6YL8/vCli5A4CRmqCZstXNS/N9B872fuEwp6cCNFNevO3RWo5Y+5yV1snP7SR2gVTLJty4843W0q/995NbR5k5XRscUS0Jc7W1ipOzZQJ3b07ybKHL0mqMCEwfrxTWybytykYnbtZCeSgiUibyN5iZ9dL8ugBsfO81w0DmAnENhNJ1Bp0kan41UX1cnxx79BvqtnKbW0m+KgAAAABJRU5ErkJggg==",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADvklEQVRYhb1XTWhcVRT+7n33zXvTyU+DrdMmtCEjaUHLiEKFgtqAunChElwI7hQXboSmFEE3WldiWiu4NS4UEVwECsXqoptCkFokNFUKNjpgbGaaiZl23vy8n3vvcTGZzCRm5r03afwuB+7j3XPu986555z7GNqwlHdO2jY/lRBGNmEaacZYCg8ARFT1AnXXl+qGG+jPDj/cf3XrAlYoOheqbnBPa6LdlGotKOWL5fNExDYIFIrOhUCqYLc3b0ogVZAvls8BAFvKOyeHhqyLyYQYfBDujgrXV6XVcv1lkbD4qaQpBkH/5/aAbRpDtmGcFpbg2bh7L/ylce5yAAA486KJ7GHeEwnL5FluCpEGAXFk+pKPXEEhV1CYvuTH0m0XQxhpwThS0TxAABoHt3hfgzS15j19P2Bw1scJ0YYqzLWetIZeF9I6ooXtB4/kLiWhf/0cUBIggDSB1Lpo6jkEIEA059tC1kGlm9C3vwb9M4/ilSms7n8dhspAaxsAEATA9UW5Se3QPo703vCDSQAEujEgAMRwrwYMApjPScxec1FzaeMMVF3gnS8qm9Q4B86+lsLzWTOUQXcPiCSw/zi+qhzFhFPA2cWPIEm0sdseSgE//OLhuRACDQ+EGAOAJ8dtzCy8BV9xALrr2iaeOmKE2gUA5lR9EiI8XrfvSNz6W0Jp4Mcr1zG/9igAwEoAU69sbpqPHBDIjokOllqQUiN81TrGRwTGRwTIyaH/5nf4vXQaFdUPwRgmT9hRzfwHggigOJWkbwyf5N5DORAANDTxePptIEJ0D7TDkyZINc4CqZ11sUYWxLShVaMKNubx9ZtYz4KuidiBQasOQPeg30ahex3oAJO3XO95vTcjAiL2gi0ysIc2mlHdU1grq557Ae9Fb3w40WpGinD5Wr3nftS9F3TAM1kL3//Uqv/nvy3hVs5HZriRVGMHTUw8kYwUA7ZWdkkY8a5UfkCYfH8ZSyuy45oP3ngIr070dbUjlQbXmqpx3WaaDB+/vQ+pBNsUinb5+bfwsGiCw5WmQi/BO5ax8M2HB3HiMbtxQWkTEOGF46lQGzJQK+zOijOb2mNNxorBFuRXJRYWPZSrCpwzHMtYODqaCNWr1LxZ9uey82x/0rhoCrF3JyTiIghkqVaXL/HMcP/Vuut9qUjLnVwu4wyplXQ9f2Z0ZGCOAY2f06XC/emkbb8pBBva1S+XquS6/syhA4PvMsba/lAB/LFcftoSbMrg/HGDszQY655HUUFUkUrdVZpuaIlPR0cG5pqv/gXddZtNLx/o3QAAAABJRU5ErkJggg==",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEiElEQVRYhc1ZTYgcRRT+qrq6e2d2Z2b/k51lfzDiQc0uiohR8GAgET14cwMeIqKn4CGgOShEBRNBPKnES0iC4K4eAgYPGgzk4KJGiGyIgSAs+zPO/mX/ZrIz0z1dVc/D/szOzv70bLduPniHeVX13tfvdb+qesOwAanUbLthW2eFMHps00gKwROMwd44LwwQwZVSZ1xPTUipbknHfa+zs2ViywXp6cxHc5nCmNKaNNH/Kkprms8URtPTmQ82JzeTvei4Mqc10V5KwfFy6ZnshYrILZPT9CBIwSnm0tOZ0wDAUqnZ9mi8drA+ZneH/Y4FwULWGc9nc4cEs6yziVqrG7TXlMpRX2d3Oq48I0zBe8FYIH43hhWu3dHYH2d49RkDsRoWnCFjME2jV1imaAti58awwqn+4toD3hxVOPd6OFXJEjwphMESFCB8124raF0ycHtMYWKe0NYQPIrC4AnBGNvF4xKAZQIFV0NrXTZa8ErjQcAYq+HLzqoQVQDd+2PtNxGBdLlUbXMb4URANaLn/oKauVnS6UqCRFSVze2EV5taNfwN9Oj3IC+3rNksgiGWLLEazG2RS0GPXAalr4MydwEA2StHMGIcBp8/AtIHy6YPDBZRX1v+DkYthqNPmGhr8B8TAsCySy7Zlth5tizAm/gF2V8/RIwv4tw/b+PqwotY9Bp8O4xHGPpPxtAU90fSLUoI+IkgAIgI7tIL+CE1gd7YEL6dOrYy4D+fmRzht78lXn7K8r3GR+hK2N/A8efS03C1AO2yeHY0V1d+xPLX7M9Zc4zhzVcO4Luf7ZVyAhhMQZGx49qmGMex5230dAnf/kAAy9x3ybJ2drC5AYUfB77C57eOYt5rXFP3v1uPA227tLkOxaKqtsxsgLeEOsyiScxAa70mYUJUkeFKmAlcdU7g7v3yYrVaZIOCqv1INkORLJB2Ki2HBH+FehuU9t91OlAoHJcjGDQfmxAML8cUPMWrB4ZyZVCrJfjfSbaAJSoJOjKcFKNUqHdvIGpXEpzPKIDM4OwI4EGPlB2tYuX8V5Kh4WJoR9ZghRrAo11mxXnw8vUlTM3L4BEEwOYWHTLN3W9LSgMvnUpjaq6cUKSG49nHarCv0YCUhFjUQN/hOuxr8P9dep4Cm1ssBCIIAF//lMVnAws7ztvfaODKJ0lEavwlzvMUOBG5gdgBeO1IHE8+Ym9+P1knk7MSv9/x745ADpeKMoEvNgz44mQrnns8siPJxjj3bVdJZLhUeuuGYRWoi3B8+c4+fHqiFQcfssBRSa7vcAw9D/u/hntKTbDx6eyleNQ+DhZCP2Udco7GSNrDUkGDM6Cj1URbSxUbFxGyOfciS6Vm241IZDBqmw9U+y3vemPFpfwh3tHRnFaevORJlQ+3J7B78aTKFx15vru7ZXItr6OTixdqa6w+IYzoXkZOSpXPF4r9Xcn6t7CxwzM2uXDaFOYbEVt0hdH8qQ6EgivHpKfOdyYTH69qK1iMj99LkmmdMTjvNThPMoPVc/w3f0NowIWmBU/pSdJqSLve+93dLZPr5/wLWvXE+XBtXm4AAAAASUVORK5CYII=",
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
    F = pick_font()
    root.F = F
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=F, size=10)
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
                troughcolor=C["card"], focuscolor=C["accent"], font=(F, 10),
                selectbackground=C["sel"], selectforeground="#ffffff", insertcolor=C["text"])

    # frames & labels
    s.configure("TFrame", background=C["bg"])
    s.configure("Card.TFrame", background=C["bg"])        # rounded panel sits on the window color
    s.configure("CardIn.TFrame", background=C["card"])
    s.configure("TLabel", background=C["bg"], foreground=C["text"])
    s.configure("Card.TLabel", background=C["card"], foreground=C["text"])
    s.configure("CardTitle.TLabel", background=C["card"], foreground=C["text"], font=(F, 11, "bold"))
    s.configure("CardHint.TLabel", background=C["card"], foreground=C["muted"], font=(F, 9))
    s.configure("Muted.TLabel", background=C["bg"], foreground=C["muted"], font=(F, 9))
    s.configure("Done.TLabel", background=C["bg"], foreground=C["yellow"], font=(F, 9, "bold"))
    s.configure("Title.TLabel", background=C["bg"], foreground=C["text"], font=(F, 18, "bold"))
    s.configure("Sub.TLabel", background=C["bg"], foreground=C["muted"], font=(F, 10))
    s.configure("Pill.TLabel", background=C["bg"], foreground=C["yellow"], font=(F, 9, "bold"), padding=(12, 5))
    s.configure("Summary.TLabel", background=C["bg"], foreground=C["muted"], font=(F, 10))
    s.configure("Warn.TLabel", background=C["bg"], foreground=C["red"], font=(F, 10))
    s.configure("AboutTitle.TLabel", background=C["card"], foreground=C["text"], font=(F, 20, "bold"))
    s.configure("AboutBody.TLabel", background=C["card"], foreground=C["text"], font=(F, 10))
    s.configure("AboutFree.TLabel", background=C["card"], foreground=C["yellow"], font=(F, 10, "bold"))
    s.configure("AboutLink.TLabel", background=C["card"], foreground=C["accent2"], font=(F, 10))
    s.configure("AboutLinkHover.TLabel", background=C["card"], foreground=C["accent2"], font=(F, 10, "underline"))

    # buttons (the rounded image draws the shape; background = whatever is behind the button)
    for style, behind, fg, font, pad in (
            ("TButton", C["bg"], C["text"], (F, 10), (14, 7)),
            ("Accent.TButton", C["bg"], C["on_accent"], (F, 10, "bold"), (20, 8)),
            ("Card.TButton", C["card"], C["text"], (F, 10), (14, 7)),
            ("CardAccent.TButton", C["card"], C["on_accent"], (F, 10, "bold"), (20, 8)),
            ("Ghost.TButton", C["card"], C["muted"], (F, 10), (10, 5)),
            ("Tab.TButton", C["bg"], C["muted"], (F, 10, "bold"), (20, 7)),
            ("Seg.TButton", C["bg"], C["muted"], (F, 9, "bold"), (12, 5)),
            ("Tile.TButton", C["card"], C["text"], (F, 10), (18, 12)),
            ("TileOn.TButton", C["card"], C["on_accent"], (F, 10, "bold"), (18, 12))):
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
          foreground=[("readonly", C["muted"])])

    for w in ("TCheckbutton", "TRadiobutton"):
        s.configure(w, background=C["card"], foreground=C["text"], focusthickness=0, padding=(0, 3))
        s.map(w, background=[("active", C["card"])])
    s.configure("Bar.TCheckbutton", background=C["bg"])
    s.map("Bar.TCheckbutton", background=[("active", C["bg"])])

    # tree
    s.configure("Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                rowheight=28, borderwidth=0, relief="flat")
    s.map("Treeview", background=[("selected", C["sel"])], foreground=[("selected", "#ffffff")])
    s.configure("Treeview.Heading", background=C["field"], foreground=C["muted"], relief="flat",
                borderwidth=0, font=(F, 9, "bold"), padding=(8, 6))
    s.map("Treeview.Heading", background=[("active", C["hover"])])
    for tree in root.trees:
        style_tree(tree)

    # scrollbar
    s.configure("Vertical.TScrollbar", background=C["card"], troughcolor=C["card"], bordercolor=C["card"],
                lightcolor=C["field"], darkcolor=C["field"], arrowcolor=C["muted"], gripcount=0, arrowsize=12)
    s.map("Vertical.TScrollbar", background=[("active", C["hover"])])
    s.configure("TSeparator", background=C["border"])


def style_tree(tree):
    tree.tag_configure("changed", foreground=C["green"])
    tree.tag_configure("stripe", background=C["stripe"])
    tree.tag_configure("folder", font=(pick_font(), 10, "bold"))
    tree.tag_configure("empty", foreground=C["muted"])
    tree.tag_configure("missing", foreground=C["red"])
    tree.tag_configure("clash", foreground=C["yellow"])


# ---------------------------------------------------------------- shared widgets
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
    footer: (label, on_click[, None, image]) shown under a line."""

    def __init__(self, anchor, items, empty_text="", footer=None, width=280):
        super().__init__(anchor)
        self.withdraw()
        self.overrideredirect(True)
        key = key_color(C["bg"])
        self.configure(bg=key)
        if os.name == "nt":  # make the corners outside the rounded panel see-through
            try:
                self.wm_attributes("-transparentcolor", key)
            except tk.TclError:
                pass
        F = anchor.winfo_toplevel().F
        panel = ttk.Frame(self, style="Popup.TFrame", padding=7)
        panel.pack(fill="both")
        box = tk.Frame(panel, bg=C["card"])
        box.pack(fill="both")

        def row(text, on_click, on_delete=None, image=None, checked=False, muted=False):
            r = tk.Frame(box, bg=C["card"], cursor="" if muted else "hand2")
            r.pack(fill="x")
            lab = tk.Label(r, text=("   " if image else "") + text, anchor="w", bg=C["card"],
                           fg=C["muted"] if muted else C["text"], font=(F, 10), padx=10, pady=6,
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
                x = tk.Label(r, text="✕", bg=C["card"], fg=C["muted"], font=(F, 9), padx=10, cursor="hand2")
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
        if footer:
            tk.Frame(box, bg=C["border"], height=1).pack(fill="x", pady=6, padx=4)
            row(*footer)

        # place it under the button, lined up with its right edge, kept on screen
        self.update_idletasks()
        w = max(width, self.winfo_reqwidth())
        x = anchor.winfo_rootx() + anchor.winfo_width() - w
        y = anchor.winfo_rooty() + anchor.winfo_height() + 4
        x = max(0, min(x, self.winfo_screenwidth() - w))
        self.geometry(f"{w}x{self.winfo_reqheight()}+{x}+{y}")
        self.deiconify()
        round_corners(self)  # Windows 11's own soft corners and shadow, on top of the rounded panel
        self.lift()
        self.focus_force()
        self.grab_set()
        self.bind("<Escape>", lambda _e: self.close())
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


class RuleBox:
    """Add prefix / Add suffix / Find & replace fields, inside a card."""

    def __init__(self, parent, title, on_change, hint=None, show_types=False, remember=False):
        body = card(parent, title, hint)
        self.remember = remember  # Rename Files remembers the last preset and boxes between runs
        # "Prefix by file type" only makes sense for files, so only the Rename Files tab shows it
        keys = RULE_KEYS if show_types else tuple(k for k in RULE_KEYS if k != "types")
        self.vars = {k: tk.StringVar() for k in keys}
        rows = [(("Add prefix", "pre"), ("Add suffix", "suf")),
                (("Find", "find"), ("Replace with", "repl"))]
        for r, pair in enumerate(rows):
            for c, (label, key) in enumerate(pair):
                ttk.Label(body, text=label, style="Card.TLabel").grid(row=r, column=c * 2, sticky="w",
                                                                    padx=(0 if c == 0 else 18, 8), pady=4)
                ttk.Entry(body, textvariable=self.vars[key], width=26).grid(row=r, column=c * 2 + 1, sticky="we", pady=4)
        if show_types:
            ttk.Label(body, text="Prefix by type", style="Card.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
            ttk.Entry(body, textvariable=self.vars["types"]).grid(row=2, column=1, columnspan=3, sticky="we", pady=4)
            ttk.Label(body, text="Example:  SM_ .fbx .obj, T_ .png .tga   Files that already start with the prefix are skipped.",
                      style="CardHint.TLabel").grid(row=3, column=1, columnspan=3, sticky="w")
        body.columnconfigure(1, weight=1)
        body.columnconfigure(3, weight=1)
        ttk.Button(body, text="Clear", width=6, style="Ghost.TButton", command=self.clear).grid(row=0, column=4, padx=(12, 0))
        self.preset_btn = ttk.Button(body, text="Presets ▾", style="Ghost.TButton", command=self.show_presets)
        self.preset_btn.grid(row=1, column=4, padx=(12, 0))
        for v in self.vars.values():
            v.trace_add("write", lambda *_: on_change())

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
            messagebox.showinfo("Nothing to save", "Fill in at least one box first, then save it as a preset.")
            return
        d = TextDialog(app, "Save preset", "Name this preset (it's saved only on this computer):")
        if not d.result:
            return
        if d.result.lower() in (n.lower() for n in preset_names(app.settings)):
            if not messagebox.askyesno("Replace preset", f'A preset called "{d.result}" already exists. Replace it?'):
                return
        save_preset(app.settings, d.result, rules, app.workflow)
        save_settings(app.settings)
        app.status.config(text=f'Saved preset "{d.result}"', style="Muted.TLabel")

    def delete_preset(self, name):
        app = self.preset_btn.winfo_toplevel()
        if messagebox.askyesno("Delete preset", f'Delete the preset "{name}"?'):
            delete_preset(app.settings, name)
            save_settings(app.settings)
            app.status.config(text=f'Deleted preset "{name}"', style="Muted.TLabel")


def make_tree(parent, columns, headings, widths):
    frame = ttk.Frame(parent, style="CardIn.TFrame")
    tree = ttk.Treeview(frame, columns=columns, show="tree headings", selectmode="extended")
    for col, text, w in zip(("#0",) + columns, headings, widths):
        tree.heading(col, text=text, anchor="w")
        tree.column(col, width=w, stretch=(w > 80), anchor="w")
    style_tree(tree)
    parent.winfo_toplevel().trees.append(tree)  # so a light/dark switch can recolor it
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    return frame, tree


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


class TextDialog(tk.Toplevel):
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
        self.grab_set()
        self.wait_window()

    def ok(self):
        self.result = self.var.get().strip()
        self.destroy()


class WorkflowDialog(tk.Toplevel):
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
        tk.Label(body, text="Choose your Workflow", bg=C["card"], fg=C["text"], font=(F, 16, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(body, text="Pick what you work on and tidy starts with suggestions that fit. Nothing is locked: "
                            "switch any time with the Workflow button at the top.",
                 bg=C["card"], fg=C["muted"], font=(F, 10), anchor="w", justify="left", wraplength=620
                 ).pack(fill="x", pady=(4, 14))
        # an even grid, two per row, in the order of WORKFLOWS. Tiles are tidy's own rounded buttons:
        # the chosen one turns blue like the selected tab.
        grid = tk.Frame(body, bg=C["card"])
        grid.pack(fill="x")
        cols = 2
        for i, w in enumerate(WORKFLOWS):
            r, c = divmod(i, cols)
            tile = ttk.Button(grid, text=f"{w['name']}\n{w['blurb']}", style="Tile.TButton", takefocus=False,
                              command=lambda i=w["id"]: self.pick(i))
            tile.grid(row=r, column=c, sticky="nsew", padx=(0 if c == 0 else 5, 5 if c < cols - 1 else 0), pady=5)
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
        self.protocol("WM_DELETE_WINDOW", self.skip)
        self.update_idletasks()
        x = app.winfo_rootx() + (app.winfo_width() - self.winfo_width()) // 2
        y = app.winfo_rooty() + (app.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        round_corners(self)
        self.grab_set()
        self.focus_force()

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


class AboutDialog(tk.Toplevel):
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
        self.grab_set()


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
    """Windows only: let files and folders be dragged onto the window from File Explorer.
    on_drop gets the list of dropped paths. Uses the plain Windows API, so nothing extra to install.
    Returns True if drag and drop is on."""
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


class FilePicker:
    """Select Files / Select Folder / Add More / Clear row."""

    def __init__(self, parent, on_load):
        self.on_load = on_load
        row = ttk.Frame(parent)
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
        paths = filedialog.askopenfilenames(title="Select files", filetypes=FILE_TYPES)
        if paths:
            self.on_load(list(paths), add)

    def pick_folder(self):
        folder = filedialog.askdirectory(title="Pick a folder - every file inside will be loaded")
        if not folder:
            return
        paths = files_in_folder(folder, self.recursive.get())
        if not paths:
            messagebox.showinfo("Empty", "No files found in that folder.")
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
        self.build()
        self.refresh()

    def load(self, paths, add):
        paths = [os.path.normpath(p) for p in paths]
        self.items = (self.items + [p for p in paths if p not in self.items]) if add else paths
        self.after_load()
        self.refresh()

    def after_load(self):
        pass

    def remap(self, mapping):
        self.items = [remap_path(p, mapping) for p in self.items]
        self.refresh()

    def drop_selected(self, _event=None):
        for iid in self.tree.selection():
            path = iid.split("::", 1)[-1]
            if path in self.items:
                self.items.remove(path)
        self.after_load()
        self.refresh()

    def state_key(self):
        """What the preview depends on from outside this tab: the files and whether they still exist."""
        return (tuple(self.items), tuple(os.path.exists(p) for p in self.items))

    def refresh_if_changed(self):
        key = self.state_key()
        if key != getattr(self, "_last_key", None):
            self.refresh()
        self._last_key = key

    def set_summary(self, text, missing=0, clashes=0):
        self.clashes = clashes
        if clashes:
            text += f"   ·   {clashes} {'name' if clashes == 1 else 'names'} already taken (shown in yellow)"
        if missing:
            text += f"   ·   {missing} not found (shown in red, will be skipped)"
            self.missing_btn.pack(side="right", padx=(0, 10))
        else:
            self.missing_btn.pack_forget()
        self.summary.config(text=text, style="Warn.TLabel" if (missing or clashes) else "Summary.TLabel")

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
            messagebox.showinfo("Nothing to do", "Nothing would change. Load items and set some rules first.")
            return
        if not self.confirm():
            return
        done = self.app.execute(self.plan, copying=self.copying())
        if done:
            self.clear_after_run()

    def clear_after_run(self):
        """The files are done, so empty this tab's list."""
        self.items = []
        self.after_load()
        self.refresh()

    def confirm(self):
        return messagebox.askyesno("Confirm", f"Rename {len(self.plan)} items?" + clash_note(self.clashes))

    def copying(self):
        return False


# ---------------------------------------------------------------- tab 1: rename files
class RenameFilesTab(Tab):
    go_text = "Rename Files"
    empty_text = "Click  ＋ Select Files  to start"

    def build(self):
        self.picker = FilePicker(self, self.load)
        self.rules = RuleBox(self, "Rename", self.schedule_refresh, show_types=True, remember=True,
                             hint="Suffixes go before the extension:  Barrel + _LOD0 = Barrel_LOD0.fbx.  {date} = the file's date.")
        body = card(self, "Preview", "Green = will change.  Yellow = name already taken.  Select rows + Delete to remove them.", fill="both", expand=True)
        frame, self.tree = make_tree(body, ("new", "where"), ("Current name", "New name", "Location"), (250, 250, 260))
        frame.pack(fill="both", expand=True)
        self.tree.bind("<Delete>", self.drop_selected)

    def after_load(self):
        self.picker.set_count(len(self.items))

    def _build(self, t):
        self.plan = []
        if not self.items:
            self.show_empty(t)
            self.set_summary("")
            return
        r = self.rules.get()
        missing = 0
        for i, p in enumerate(self.items):
            old = os.path.basename(p)
            if not os.path.exists(p):
                missing += 1
                t.insert("", "end", iid="F::" + p, text="  " + old, values=(MISSING, os.path.dirname(p)),
                                 tags=tags_for(i, missing=True))
                continue
            new = rename_file(old, r, p)
            if new != old:
                self.plan.append((p, os.path.join(os.path.dirname(p), new)))
            t.insert("", "end", iid="F::" + p, text="  " + old,
                             values=(new if new != old else "—", os.path.dirname(p)),
                             tags=tags_for(i, new != old))
        clashes = find_clashes(self.plan)
        mark_clashes(t, "F::", clashes)
        self.set_summary(f"{len(self.plan)} of {len(self.items)} files will be renamed", missing, len(clashes))


# ---------------------------------------------------------------- tab 2: rename folders
class RenameFoldersTab(Tab):
    go_text = "Rename Folders"
    empty_text = "Click  ＋ Add Folder  to start"

    def build(self):
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(0, 10))
        ttk.Button(row, text="＋  Add Folder", style="Accent.TButton", command=self.add_folder).pack(side="left")
        ttk.Button(row, text="Add All Folders Inside...", command=self.add_children).pack(side="left", padx=(8, 0))
        self.count = ttk.Label(row, text="No folders", style="Pill.TLabel")
        self.count.pack(side="right")
        ttk.Button(row, text="Clear List", command=lambda: self.load([], False)).pack(side="right", padx=(0, 10))
        self.rules = RuleBox(self, "Rename", self.schedule_refresh)
        body = card(self, "Preview", "Green = will change.  Yellow = name already taken.  Select rows + Delete to remove them.", fill="both", expand=True)
        frame, self.tree = make_tree(body, ("new", "where"), ("Current folder name", "New name", "Location"), (250, 250, 260))
        frame.pack(fill="both", expand=True)
        self.tree.bind("<Delete>", self.drop_selected)

    def add_folder(self):
        d = filedialog.askdirectory(title="Pick a folder to rename")
        if d:
            self.load([d], add=True)

    def add_children(self):
        d = filedialog.askdirectory(title="Pick a parent folder - every folder inside it will be added")
        if not d:
            return
        kids = sorted(os.path.join(d, n) for n in os.listdir(d)
                      if os.path.isdir(os.path.join(d, n)) and not n.startswith("."))
        if not kids:
            messagebox.showinfo("Empty", "That folder has no folders inside it.")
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
        missing = 0
        for i, p in enumerate(self.items):
            old = os.path.basename(p)
            if not os.path.isdir(p):
                missing += 1
                t.insert("", "end", iid="D::" + p, text="  📁  " + old, values=(MISSING, os.path.dirname(p)),
                                 tags=tags_for(i, missing=True))
                continue
            new = safe_folder_name(apply_rename(old, r, file_date(p)) or old)
            if new != old:
                self.plan.append((p, os.path.join(os.path.dirname(p), new)))
            t.insert("", "end", iid="D::" + p, text="  📁  " + old,
                             values=(new if new != old else "—", os.path.dirname(p)),
                             tags=tags_for(i, new != old))
        # deepest folders first so a parent rename doesn't break a child's path
        self.plan.sort(key=lambda sd: sd[0].count(os.sep), reverse=True)
        clashes = find_clashes(self.plan)
        mark_clashes(t, "D::", clashes)
        self.set_summary(f"{len(self.plan)} of {len(self.items)} folders will be renamed", missing, len(clashes))


# ---------------------------------------------------------------- tab 3: create folders
class CreateFoldersTab(Tab):
    go_text = "Create Folders"
    empty_text = "Click  ＋ Select Files  to start"

    def build(self):
        self.renames = {}
        self.dest_dir = None
        self.picker = FilePicker(self, self.load)

        row = ttk.Frame(self)
        row.pack(fill="x")
        left = ttk.Frame(row)
        left.pack(side="left", fill="both", expand=True, padx=(0, 5))
        right = ttk.Frame(row)
        right.pack(side="left", fill="both", expand=True, padx=(5, 0))

        # grouping card
        g = card(left, "Group by", fill="both", expand=True)
        self.mode = tk.StringVar(value="similar")
        ttk.Radiobutton(g, text="Name similarity", variable=self.mode, value="similar",
                        command=self.refresh).grid(row=0, column=0, columnspan=2, sticky="w")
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
        ttk.Radiobutton(g, text="Prefixes I choose", variable=self.mode, value="prefix",
                        command=self.refresh).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(g, text="Prefixes", style="Card.TLabel").grid(row=4, column=0, sticky="w", padx=(26, 8), pady=2)
        self.prefix_list_var = tk.StringVar()
        ttk.Entry(g, textvariable=self.prefix_list_var).grid(row=4, column=1, sticky="we", pady=3)
        g.columnconfigure(1, weight=1)
        self.apply_workflow(get_workflow(self.app.workflow))
        for v in (self.strip_var, self.prefix_list_var):
            v.trace_add("write", lambda *_: self.schedule_refresh())

        # output card
        o = card(right, "Output", fill="both", expand=True)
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

        ttk.Frame(self, height=10).pack()
        self.rules = RuleBox(self, "Folder names", self.schedule_refresh, hint="Example: Add prefix  Props_  →  Props_Barrel")
        body = card(self, "Preview", "Double-click a folder to rename it.  Select files + Delete to remove them.",
                    fill="both", expand=True)
        frame, self.tree = make_tree(body, ("new", "count"), ("Folder / File", "New name", "Files"), (300, 300, 60))
        frame.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.rename_folder)
        self.tree.bind("<Delete>", self.drop_selected)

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
        else:
            groups, left = group_by_prefix_list(self.items, [s.strip() for s in self.prefix_list_var.get().split(",")])
        if self.skip_singles.get():
            for k in [k for k, v in groups.items() if len(v) == 1]:
                left.extend(groups.pop(k))

        frules = self.app.files_tab.rules.get() if self.use_file_rules.get() else None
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
                new = rename_file(old, frules, p) if frules else old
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

    def confirm(self):
        verb = "Copy" if self.copying() else "Move"
        folders = len({os.path.dirname(d) for _, d in self.plan})
        return messagebox.askyesno("Confirm", f"{verb} {len(self.plan)} files into {folders} folders?" + clash_note(self.clashes))


# ---------------------------------------------------------------- settings
def settings_path():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "tidy", "settings.json")


def load_settings():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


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


def delete_preset(settings, name):
    settings["presets"] = [p for p in settings.get("presets", []) if p["name"] != name]


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
        with open(settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass  # not being able to save a setting should never stop the app


# ---------------------------------------------------------------- main window
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("tidy")
        h = min(900, self.winfo_screenheight() - 90)
        self.geometry(f"1000x{h}")
        self.minsize(860, 680)
        self.settings = load_settings()
        setup_theme(self)
        self.view = self.settings.get("view", "system")
        self.mode = self.resolved_mode()
        set_theme(self, self.mode)
        self.iconphoto(True, *[self.logo_imgs[k] for k in ("256", "64", "32", "16")])
        self.undo_log = []  # (src, dst, was_copy)
        self.workflow = get_workflow(self.settings.get("workflow", DEFAULT_WORKFLOW))["id"]

        head = ttk.Frame(self, padding=(22, 16, 22, 6))
        head.pack(fill="x")
        ttk.Label(head, image=self.logo_imgs["40"]).pack(side="left", padx=(0, 10))
        ttk.Label(head, text="tidy", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="Rename files and folders, or sort files into folders",
                  style="Sub.TLabel").pack(side="left", padx=14, pady=(6, 0))

        # Workflow switch at the far right: change it any time
        self.workflow_btn = ttk.Button(head, style="Accent.TButton", takefocus=False, command=self.show_workflows)
        self.workflow_btn.pack(side="right", padx=(10, 0))
        self.mark_workflow()
        # Theme: one icon button that opens System / Light / Dark (remembered between runs)
        self.theme_btn = ttk.Button(head, text="▾", compound="left", takefocus=False, width=2,
                                    command=self.show_theme_menu)
        self.theme_btn.pack(side="right")
        ttk.Button(head, text="About", style="Seg.TButton", takefocus=False, width=7,
                   command=lambda: AboutDialog(self)).pack(side="right", padx=(0, 10))
        self.mark_view()

        bar = ttk.Frame(self, padding=(22, 8, 22, 12))
        bar.pack(side="bottom", fill="x")
        self.status = ttk.Label(bar, text="Ready", style="Muted.TLabel")
        self.status.pack(side="left")
        self.undo_btn = ttk.Button(bar, text="↶  Undo Last Action", command=self.undo, state="disabled")
        self.undo_btn.pack(side="right")

        # Tabs: all three pages are built once and stacked in the same spot.
        # Switching just brings the finished page to the front, so nothing has to redraw piece by piece.
        tabbar = ttk.Frame(self, padding=(16, 0, 16, 0))
        tabbar.pack(fill="x")
        stack = ttk.Frame(self)
        stack.pack(fill="both", expand=True, padx=16)
        stack.rowconfigure(0, weight=1)
        stack.columnconfigure(0, weight=1)

        self.files_tab = RenameFilesTab(stack, self)
        self.folders_tab = RenameFoldersTab(stack, self)
        self.create_tab = CreateFoldersTab(stack, self)
        self.tabs = (self.files_tab, self.folders_tab, self.create_tab)
        self.tab_btns = []
        for i, (page, label) in enumerate(zip(self.tabs, ("Rename Files", "Rename Folders", "Create Folders"))):
            page.grid(row=0, column=0, sticky="nsew")
            b = ttk.Button(tabbar, text=label, style="Tab.TButton", takefocus=False,
                           command=lambda i=i: self.show_tab(i))
            b.pack(side="left", padx=(0, 4))
            self.tab_btns.append(b)
        self.current = 0
        self.show_tab(0)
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

    def remember_setup(self, preset_name):
        """Remember which preset was just loaded (or None) and what the Rename Files boxes hold."""
        self.settings["last_preset"] = preset_name
        self.settings["last_rules"] = self.files_tab.rules.get()
        save_settings(self.settings)

    def on_close(self):
        # keep any edits made after loading a preset; if the boxes changed, it's no longer that preset
        rules = self.files_tab.rules.get()
        if rules != self.settings.get("last_rules"):
            self.settings["last_preset"] = None
        self.settings["last_rules"] = rules
        save_settings(self.settings)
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
        self.settings["workflow"] = wf["id"]
        save_settings(self.settings)
        self.mark_workflow()
        self.create_tab.apply_workflow(wf)
        # the Workflow's starter preset goes into the Rename Files boxes (General has none, so they're emptied)
        self.files_tab.rules.set(starter_rules(wf["id"]))
        self.remember_setup(wf["starter"]["name"] if wf.get("starter") else None)
        loaded = f"Loaded the ★ {wf['starter']['name']} preset." if wf.get("starter") else "Rename boxes cleared."
        self.status.config(text=f"Workflow: {wf['name']}.  {loaded}", style="Muted.TLabel")

    def toggle_all_presets(self):
        self.settings["show_all_presets"] = not self.settings.get("show_all_presets", False)
        save_settings(self.settings)

    def on_drop(self, paths):
        """Files or folders were dropped on the window: add them to the tab that's showing."""
        tab = self.current_tab()
        paths = [os.path.normpath(p) for p in paths if os.path.exists(p)]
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
        self.settings["view"] = view
        save_settings(self.settings)
        self.mark_view()
        self.apply_mode(self.resolved_mode())

    def mark_view(self):
        self.theme_btn.configure(image=self.round_imgs["ico_" + self.view])

    def show_theme_menu(self):
        items = [(label, lambda k=key: self.set_view(k), None, self.round_imgs["ico_" + key], key == self.view)
                 for key, label in (("system", "System"), ("light", "Light"), ("grey", "Deep Slate"), ("dark", "Dark"))]
        PopupMenu(self.theme_btn, items, width=170)

    def show_tab(self, i):
        self.current = i
        self.tabs[i].refresh_if_changed()  # update the list before the page is shown, not after
        self.tabs[i].tkraise()
        for j, b in enumerate(self.tab_btns):
            b.state(["selected"] if j == i else ["!selected"])
        self.update_idletasks()  # draw the new page now, in one pass

    def current_tab(self):
        return self.tabs[self.current]

    def execute(self, plan, copying=False):
        """Run (src, dst) moves/renames/copies. Returns how many succeeded."""
        log, errors = [], []
        for src, dst in plan:
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if src.lower() == dst.lower():
                    if copying or src == dst:
                        continue
                    tmp = unique_path(src + ".tmp_rename")  # case-only rename needs a hop
                    os.rename(src, tmp)
                    os.rename(tmp, dst)
                else:
                    dst = unique_path(dst)
                    if copying:
                        (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
                    else:
                        shutil.move(src, dst)
                log.append((src, dst, copying))
            except Exception as e:
                errors.append(f"{os.path.basename(src)}: {e}")

        self.undo_log = log
        self.undo_btn.config(state="normal" if log else "disabled")
        msg = f"Done. {len(log)} items {'copied' if copying else 'changed'}."
        if errors:
            msg += f"\n\n{len(errors)} problems:\n" + "\n".join(errors[:15])
        messagebox.showinfo("Finished", msg)
        self.status.config(text="✓  " + msg.splitlines()[0], style="Done.TLabel" if log else "Muted.TLabel")
        if not copying:
            mapping = [(s, d) for s, d, _ in log]
            for t in self.tabs:
                t.remap(mapping)
        return len(log)

    def undo(self):
        if not self.undo_log:
            return
        problems = 0
        for src, dst, was_copy in reversed(self.undo_log):
            try:
                if was_copy:
                    (shutil.rmtree if os.path.isdir(dst) else os.remove)(dst)
                elif src.lower() == dst.lower():
                    tmp = unique_path(dst + ".tmp_rename")
                    os.rename(dst, tmp)
                    os.rename(tmp, src)
                else:
                    shutil.move(dst, src)
                folder = os.path.dirname(dst)
                if folder != os.path.dirname(src) and os.path.isdir(folder) and not os.listdir(folder):
                    os.rmdir(folder)
            except Exception:
                problems += 1
        back = [(d, s) for s, d, c in reversed(self.undo_log) if not c]
        for t in self.tabs:
            t.remap(back)
        self.undo_log = []
        self.undo_btn.config(state="disabled")
        msg = "Last action was undone." + (f" {problems} items couldn't be restored." if problems else "")
        self.status.config(text="↶  " + msg, style="Muted.TLabel")
        messagebox.showinfo("Undone", msg)


if __name__ == "__main__":
    App().mainloop()
