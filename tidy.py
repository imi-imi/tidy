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

APP_VERSION = "1.2.1"   # keep in step with the VERSION file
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
    "grey": {  # in between: softer than dark, easier on the eyes than light
        "bg": "#33363d", "card": "#3f434b", "field": "#4a4f58", "hover": "#555b65", "border": "#5e6470",
        "text": "#f1f3f6", "muted": "#b0b7c3",
        "accent": "#3b82f6", "accent2": "#7cb4fb", "accent_dim": "#2563eb", "on_accent": "#ffffff",
        "yellow": "#fcd34d", "green": "#5ee08f", "red": "#ff8a96",
        "stripe": "#393d44", "sel": "#2563eb", "pill": "#4a4f58", "entry_ring": "", "tab_hover": "#4a4f58",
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
        "card": "iVBORw0KGgoAAAANSUhEUgAABkAAAAPoCAIAAAAJGaXUAAAdrklEQVR42u3cPdLbyBVAUTQAUtJIo824ypn3vx+NfkkA7eCbku1Rao1ucE7EAhrJC2899vjHP/+1/GBd1/1227bbuo11rHPOBQAAAAD+38YY17yuc57n83g+r+v68cz+4zevXr/Z933b92XO67rUKwAAAAB+kjnnOtb9vi7jfh7HcRzfvn75S4/6n4C1bfub33673e7H8Tyez2VZxhjmCAAAAMDPM+c8jmNZlnVd37z5bd/3L58/n+fx/cD6/ddtv797/36M9fF8zDnHGOoVAAAAAH+DlxI153w8H2Os796/v+3372//DFjbtr39/d15HNd1qlYAAAAA/BJjWa7rPI/j7e/vtm17ebguyzLGeP3m7XmeL4tXJgUAAADAr/KyinWe5+s3b19S1bosy/3+6n6/X+oVAAAAAAFjjGvO+/1+v79almVdxthvt+N4alcAAAAARIxlOY7nfrstY6z3++12u13XZS4AAAAAdFzXdbvd7vfbuq37nNP6FQAAAAApY1nmnNu6r2Nbr+ta3H4FAAAAQMoY13WNbV23dZtzGggAAAAANXPObd1W9QoAAACArDnnagoAAAAAlAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkCVgAAAAApAlYAAAAAKQJWAAAAACkrWMMUwAAAACgaYyxntepYQEAAAAQNMY4r3Od57Wu6zKniQAAAAAQMue6rvO81vM6xhjyFQAAAAAp888NrGN9PJ7P53Nd3eYOAAAAQMi6rs/n8/F4rsucx/O57zdLWAAAAABEzGXZ99vxfC5zrsuyPB7fHo/HOsZ0ExYAAAAAv9qccx3j8Xg8Ht+WZVlfHn398mnbtqFhAQAAAPBLzTnHGNu2ff3y6SVV/Xn11Xmen/74uO37um4KFgAAAAC/xFyWdd22ff/0x8fzPF8e/ufu9ufx+Pjhw5zX/XZ/WcWyjQUAAADA3+ClRI0x7rf7nNfHDx+ex+P72/2/j57n8enjH69ev9n3fb/dljmv65KxAAAAAPh5Xv4wuIxxHseXL5+/ff3ylx61/+WDOefXL5/Xdd1vt227rdtYx6phAQAAAPAzjDGueR2P8zyfx/N5XdePZ/4NYhdDTqpo1PEAAAAASUVORK5CYII=",
        "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACN0lEQVR42u3ZsY7bRhRA0cfhULRJrWwvbP+IAXf5/39JjHWspbihhhymEIxUaXdVnNMQmOlecUG8ab59/yMiIpqIPXfdOBy7vm9zjn0PAF5B02zrWpblMk9rKbcgR0T+fb8fj6fxdMptrnWrtZoYwCvZ967r+v7du3G8nM/TdL4dp9vn9OHj45evse+lFHUGeGW11lJK7Pvjl6+nDx//C/T48PDp8fPLPEdE0xgUwBu45fdlnj89fh4fHiIi5S6P42lZlpS0GeCNpdQsyzKOp9zlNAzH7tBZawDciVprd+iG4ZgOh75u2+3FEIA7sNdtOxz61OZca23sngHuQ9M0tdY252QWAPdJoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgTYCAIEGQKABBBoAgQYQaAAEGoD/DfS2rimlfd/NAuAe7PueUtrWNV2vS2rbiMZQAO5Dk9r2el3SPE/lWlKy6wC4Cymlci3zPKW1rJfLue/7Wm05AN5YrXvf95fLeS1riojL8/PPpx/vhyEi7KIB3sQtv++H4efTj8vzc0Tk28X51991q+Pp1OVc61ZrNSyAV5NSSqldt/Xprz+n6Xw7zL9vm2k6/7O8jMOx6/s2Z//SAK+kaUopZZku87SWEtFE7BHxLxpauk7Hg+LgAAAAAElFTkSuQmCC",
        "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACEUlEQVR42u3aPY4jNxCAUbLYPxIwO3skBw59/4N4doBRs8WiA3nhyKlGwXtJA2RWwYdGgfWPP/8qpZRZSi3RYlv3aEuNWuYsADxBrTNnjns/jxz5CHIpZfl9XbZt3/a9tSVzZKaJATzJnK3Ful6Xde3H0fvxOI7HZ98vb+8/55zneaozwJNl5nmec86395/7fvkv0Ou2vf14v319lVJqNSiAb/DI7+3r6+3H+7ptpZSIiG27HMchzQCvkOnjOLbtEhGxrNuyLtYaAC8iM5d1WdYtWrQcoxRvNgBexMwxWrSIFplZLTgAXkOtNTOjRZgFwGsSaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoI0AQKABEGgAgQZAoAEEGgCBBuB/A50jI2LOaRYAr2DOGRE5MkaOaK2UaigAr6FGayNH3M9+P+8Rdh0ALyEi7uf9fvbIzN5v+75bcgB8uznLvu+93zIzSiln75+/Pi7X6+MOgG9Jcynlcr1+/vo4ey+lLI+L47jNObd9X5Ylc2SmYQE8TUREtDHunx9/9348Dpff6S69H/dxbusebalR/UsDPEmtY+TZez+PHFnmv+82/gHHYbpUmmo++wAAAABJRU5ErkJggg==",
        "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACXklEQVR42u3a0W7aSBSA4Zkx2JhICZDQiG3VfYhKe7fv/yhREgJJVTA2sacXRN0nKEXa77uxZPvqXPw6Gjt+++ffEEKIMeRcVpOb2byup+OyzDkHAH6/GOOx65pm//a67drDKcghhNHH85zni7vF7XI0Hvf9+zAMRgZwHjnnsqrq6dX19Wzz8rzdrE/30+myvF+tvnzNIR+P3TD05gVwTsPQH49dDnn15evyfvVfoGeL20/3q2a/+7VuGxbAeX2Et9nvPt2vZovbEEIqq2pxt2wPTYy6DPCnOx1je2gWd8uyqtL1zXw8KgefBAEuw5DzeFRe38zTpJ72fe+fDYALkXPu+35ST1NZVcPQO98AuBAxxmHoy6pKwe4McJGLdDIEgMsk0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQBsBgEADINAAAg2AQAP83wIdoykAXJwYU9e2KRU5Z9MAuAQ555SKrm3TodkXRRHt0QCXsjrHoigOzT59f9se37sk0ACXIcV4fO++v21T17ab9XM1qZ1yAPxxOedqUm/Wz13bphDC6+bl6fGhnl79esGMAM5c5tOlnl49PT68bl5CCMVfn/8OIex3P96Px+n0ajwuTwk3LYCzSakYjcZ5GJ4fH17WT6ebo4+HMW43693ux81sXtfTcVlqNMB5xBi7tm2a7dvrtmsPIcaQcwjhJ0b1xOgqKu2AAAAAAElFTkSuQmCC",
        "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACP0lEQVR42u3aQY7aSBSAYVe5TAOG7qiTKMeZRZZz/0NEybQmjW0ayq6aBRlyghCkfN/GVuHVW/x6Mg5/ff67+V/qum2/67qHlNpaawPArxdCmOcl59M0DnPOP5t8vet3+93+KaW0LHMpxcgAbqPW2nVpvV5vNv1w+D4Oh8t5vFz2T+/ef/xUa8n5XMpiXgC3VMqS87nW8v7jp/3Tu5+B3va75+cPx2m8rtuGBXBbP8J7nMbn5w/bftc0TUyp2z0+nt6OIegywO/udAint+Pu8TGlLm62fZdWxV+CAPeh1Nql1Wbbx261WpbFNxsAd6LWuixLt1rF1HWlLN5vANyJEEIpS+q62NidAe5ykY6GAHCfBBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgjABBoAAQaQKABEGiAPy3QIZgCwN0JIc45x9jWWk0D4B7UWmNs55xjPp/btg32aIB7WZ1D27b5fI7HaczzOQo0wH2IIeT5fJzGOM95eH19WG+85QD47WqtD+vN8Po6zzk2TTONw8vLt822vz5gRgA3LvPlstn2Ly/fpnFomiZdjg7f/y3Lsts/pZSWZS6lmBbAzcTYtm2a5/mfr1/G4XA5TNefx+FwOr1t+13XPaTkuw6AGwkh5DxP0ziNw5zz9fw/k3vBaKDhFvAAAAAASUVORK5CYII=",
        "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACd0lEQVR42u3ay27bRhSA4TNDS6JuQGGXjmMZCdJXKNBd3/8xggK+VYLTxpIs2hI5XbivUEVAv29DYLg7ix/EHKZff/s9IlJKpZS6Hl80l9PpfDiqSykBwH8vpfT22m6366fVsm1370GOiLP316WUy6vr5sP1YDDoDl3fd0YGcByllFE9mczmP503qz/vl4/37+fV9eJzRFzffLr59Mthv+8O+yglUjIygOM1uu+77pAi/9x8iCjr5+8RkSOiaa4WN19eNuuIklJWZ4BjSymlHFFeNuvFzZemuYqIPKrHlx8Xu5dNytmIAH5wqHPevWwuPy5G9TifXzSD4bC3EgQ4DX0pg+Hw/KLJ09m866wEAU5I13XT2TzX9bjvuuTeGeA0pJT6rqvrcfa/M8AJKqVYDAKcKIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQTaCAAEGgCBBhBoAAQa4H8W6JSSKQCcmpRSbttdrqpSinEAnIJSSq6qtt3l7WZdVZWJAJyOqqq2m3X+9rTav71lFx0ApyGntH97+/a0yq/tbvlwN57MSt+bC8CPVfp+PJktH+5e212OiNXq8e7262Q2j0il9OE+GuDYYS6l9BFpMpvf3X5drR4jorpefI6I9fP3w2E/nc2Hw1FEsjMEOKZcnQ2Gw77vH+7+eLy/fT88e3+klJaP989//3XRXE6n8+Go1miA40gpvbYv2+36abVs211K/34l/wN+WtC+PapIXQAAAABJRU5ErkJggg==",
        "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACaklEQVR42u3ay44aRxSA4VN9o/EMhgHLY9nys2SRZd7/CSJHmSjcjMdAN92VBZHyBMFI/r5NS127s/hVqqr0y6+/RUSKyBF108wXT207raom5xwA/P9SSpdLdzod97tt33XXIEdEdV3OEYun1WK5qqp6uAzjOBgZwG3knOu6bacPj7P5brPebdfX/8X1s3z3/sPHz3mMvjuPw8W8AG5pHC59d85jfPj4efnu/X+Bns+Xz8+fvn87ROSIFCkZFsBNpXQ9bP7+7fD8/Gk+X0ZEUdeTxXJ1Or6mojAigB8c6qI4HV8Xy1VdT4rZ23ndNKMrQYD7MOZcN83s7bxop9NhGLzZALgTOedhGNrptGiayTgMybkzwH1IKY3D0DSTwt4Z4D730S4GAe6UQAMINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAm0EAAINgEADCDQAAg3wkwU6pWQKAPcmpVR03bkoy5yzcQDcg5xzUZZddy5Ox2NZlvbRAPezdy7L8nQ8Foev+77rCoEGuA9FSn3XHb7ui74/7zbrdvqQx9FcAH6sPI7t9GG3Wff9uYiI/X7z8vLlzeMsIkXkcB4NcOsw54gckd48zl5evuz3m4iorkubv/8ah2GxXFXVZLgM4zgYF8DNFGVVVuXl0v/5x++77fr6899Ap4jddv36epgvntp2WlWNdx0At5FS6vvT4XDc77Z916WIa3//AaLpy3gNRUfwAAAAAElFTkSuQmCC",
        "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACsklEQVR42u3avYpdVRjH4fdde89HMl+FicU5mQ9FJEXQGQJaWdoJ6SW5B0svw1oshPRCwFqwUqthDGoqMdEEQ0zAyQyZM7P3Wt7FyUGe5xL+xY+XxcqbH3wUkZEZrebm2/3eJ92Vg1ibRAsA5iEjTp+M/xwOf3zbjn+PLNFaROsm073IiNb6d2+v3Py8f3M/lraijhYDmF+iV9/or97otj+OyPr8KDIjsptc24sWS+99dvn92+Os1ouzaGNk2gtgfupFvTiP7Ff3Pqxlqz79KTK7yXSnf+fTy/t3Zv8eZ0SWTp0B5n5CZ2aJVoezs9Xt/fFsVl/8XHJzt79+5/zlq8wuslgJ4PVlumR25y9f9dfv5OZu6XdudStrrY7qDLAIjW517FbW+p1bpVw9qMOQnjUAFiTRmXUYytWDkuvTNl44nwEW6IgeL3J9WqL5UQeweNpYItzOAAuoqDPAohbaBAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINMD/IdDVCgCLp5bIzgwACye70k4eZ7cUzR0NsBhazW6pnTwu9dlh6fvWmk0AFqLPrZW+r88Oy/Do3jg7zdI5ogEW4nwu3Tg7HR7dK+344fDg7vLGpdZGjQZ4vXVubVzeuDQ8uNuOH3aTa2/VF/dr2Vrd3h/Pa6tjRkSmoQDmm+aapV/ZXHv1yzfDb19Flm4y3Y2M+vTH8fyiu3KjW12P6KKN5gKYm+xXupXVqLPZ/a+HX7+MzGjRTaY7ERlZ6vOj8e8fWh2yvxTLG/YCmFeeI07+HP767vzoi/rk+8gSLSLaf6sd0V7A37y8AAAAAElFTkSuQmCC",
        "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACnElEQVR42u3YMWudZRjH4ft+3jc5DSeNZpIgqSeKkQ51cu/QQYqdiuYz+JGcXYQqnQrF1cFFXSwOBqS1pYaKpSX1GE/OeZ/HQfAjnLzIdX2E//Dj5s7rNz6KyIiIaG37rfbmh+3199vWG9ECgHXIyLNn+fLHfPp1/vnrf03uIzIyorU6+6TNPi6b07YaYji3GMCatIjpfr42q3s38tFX5dGXkRktu9k770WLevhpf/VoWNS6/DvaEJkWA1ifuqzL88h+Y/+DIXby+Q+RWaLVeuV2f3hrcXoabcjSRRZbAaxVlixdtGFxetof3qpXbkerpU3368HR+auzDGkGuOhMR3f+6qweHLXpfml7N7vJtNVBnQHG0OhWh24ybXs3+7Z7ra1W6ekMMJJEZ9bVKnav9W26F8PS+QwwoiN6WMZ0r0QbrAEwOm0oEW5ngBEq6gww1kKbAECgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBvg/BLpaAWB8aonszAAwOtmVnJ9ktxHNHQ0wDq1mt5Hzk5IvHpS+b63ZBGAUfW6t9H2+eFDy5P6wmGfpHNEAozifSzcs5nlyv+T8SXl4Z/PyVotBowEuts4ths3LW+XhnZw/KZGlPL67Or432dmJ7FqVaYCLSHMdIrvJzs7q+F55fDeydLODw8jI598P58vYvdpd2o7oog3mAlib7Cfd5FLURTv+ovzyeWRGi2729rsRGZH58qf847tWh+i2YmPbXgDrynPkX7/Fs2/Kz5+V37+NyH+P6n8A3M/KoG9lre4AAAAASUVORK5CYII=",
        "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC5klEQVR42u3YS2+UZRjH4ed+3un0MKmYDsFgh6aUdGOqC1pxo0TWSsIajXwIP4hb48JEF65RE114CGEhC8FoY6CEiFpRaaQlpkwPc3gfP4XTCbmuj3AvfvnnjtVzr6UUEVFKPfvcmcWXL86dPtuamy8lEgD/v4jS3flz59cffvv+892tXyJyKSWlEquvnI+USinL599Zfv1yc2Zm0EvDwcDJAEamajQazdTb27t37ZN71z+OiJJSNd85XUp58eK7K29c7h3k/mG/1HWE+QwwOvVw0O8NIjcXzq5VE3Nbd29E5Ork/Kkzr7790ptv/fvPfk4pcqXOACMWERE5lXq/2zu1snLwpL+z+VOePbG4fOHK7uN+zlWK7EwAR9fpnHO1+7i/fOHK7InFvLB2aao1Wdd1qDPA0U/pXNf1VGtyYe1SPr60OugNI3lrAIxHo1MMesPjS6u51e4MB8V8BhifET0clFa7k0sZOgfAuCllmFOynQHGUFZngHEttBMACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAT0Oga1cAGD91jqicAWDcRFS5u/2gakQpdjTAWCilrhrR3X6QH92/1WhWJRVHARiLQKfSaFaP7t/KmzevHnQPc85GNMA4zOec80H3cPPm1ar97LFSl8XVc/vdXo5IEQ4EcER5rut6eKw9+fMXHz68c72a7yztbK7nibnOykrvMNX1MKUUMg0w2uFcSh1V45l2c+ObTze+/iCiqk52FiLS1t3v+nvD9uILU63plKpSe3cAjE5jYmJyulH3D25/+dGdr96PiJJK9fz8QkoRkbd///Hhxo0yrKvmdHNmNiUjGmAUIsqT7T/+Wv92/bP3/r59LSKXklIq/wGDEOYKokoOCQAAAABJRU5ErkJggg==",
        "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC3klEQVR42u3YwWqcZRTH4fe830wnYRqaMYgk1UzS2sap0LgS6UZEKtIuVew9uPFuXIq7XEEVBBctdmFXkSgoRtPQNGAMSSxjMpl83+tVmA7yPJdwFj/+nHj3/bspRaRUUum+vHR59cNLizenZ+dLiQTAfy+iHB/uHm3/uLP+zXBvK1KUlFIq1dLVlYhUUum/8+ng7ucvLb/Z6lxqmuJkAOeW6M7FXq9//ZXBeynlw6cbEZEiquUrb5RSrt/+bOX2R6cneTwal6aJMJ8Bzk9Tn41PzyK3L998K7d6+5uPI3LVX379tbc/GXzw8d97x5FS5EqdAc57QkdE5FSak+Hpwo3ByXB8tLORu3OLS7fuPT8cR65SZGcCeHGdzpGr54fjpVv3unOLeX71Tqfbaeom1BngxU/p3NRNp9uZX72Te/3Vs3EdyVsDYDIaneJsXPf6q3m6t1CPi/kMMDkjuh6X6d5CLqV2DoBJU0qdU7KdASZQVmeASS20EwAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAyDQAAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAACDSAQAMg0AACDYBAAwg0AAINgEADCDQAAg0g0AAINAACDSDQAAg0gEADINAAAg2AQAMg0AD/h0A3rgAweZocUTkDwKSJqPLxwbOqHaXY0QAToZSmasfxwbN88GS91a5KKo4CMBGBTqXVrg6erOfd9fuj4ShX2YgGmIT5nKs8Go521+/n4f721qO1mdl2aeqk0QAvMs9NaeqZ2fbWo7Xh/na1fHVwtPNTtHrzNwano9Q0dUopIhwK4DyHcylNVK2ZuQubD77+4+FXEVXVv3ItIu1v/jA+rmdfXZnqTqVUlcaUBjg/rXa7M91qxqPfvlv7/cGXEVFSqZaWr6UUkeLw6cZfm4/LWZMvTLWnL6ZkRAOch4jyz8HOnz8//OXbL/Z+/T5SlJRSKv8CRybfAf8yjMQAAAAASUVORK5CYII=",
        "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACp0lEQVR42u3avW5cRRjH4XfmnP1IbGKBjeXsKrGpiUKBhJQCIVrXSKSGjpZboQdR+Qp8AUgUCKrIpEZyCC6wkLF2s19nhgJxC+sj9DyX8C9+ejWa9OFHH0ekSClq6cYn64PTzc6TMjqKGgBsQ4q8vGpnF4M/z5vFb5Fy1BpRm8n0JCIi6vLw8+Xx1+XBBzXvRu0sBrA9g3fqgyebtz+tNdrZRUSKSM3D6UmKeDP9qhx/0a3flM08ahcpmQtge8q6dIuIJh1+sol7g9tfaqRmMn28fPezcvzlevZHSpFSo84A25ZSSjmidKu/88Gzsrpt57/mMn60PHq+mV+n1ERkKwHcnZxSs5lfL4+el/GjvNo/zcO9qBt1BuhDo6Nu8nBvtX+aVztPa7eI8KwB0BOpdovVztMc40nt1pGczwA96XOu3TrGkxy1WAOgd2rJHjcAenpI2wCgnwQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBhBoEwAINAACDfC/CHS1AkD/1BzJEQ3QPynnWLxOzSBqsQZAP07nkppBLF7n4exFasYeOgD6U+jUjIezF3l4fV5WN5HaCEc0wJ0rkdqyuhlen+e8uBxdnbX392vtNBrgbutca9fe3x9dneXFZfNw+l47f7mJe/ngWVkvau1SRKRkJ4DtqaVGSakd7BymV2fjq+9r5GYyPY6Iwe3PZT2vb72fh3sRKWpnLoCtSc0oD3dTWbavvh1ffffvmdxMpo8jUqTczi6am5+idjWPartrL4Bt5Tny8vf2rx9Gl98Mbn787/dz/QdOEsJapiYAdAAAAABJRU5ErkJggg==",
        "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACqklEQVR42u3aMW9bVRjH4fece+04cRoTIpFGFSKKBC0V3wAkBspEB9qVjZHPxAxbu3SjOxISgqnKXlVpi6qQpI4d+95zGCr4CI6Fnme683/46dXRTV9+9U1EioiIuhx+eLnz9dXoTjf4IGoAsAop2uXrjfnx1vkvg8Xz/5rcHB7dfvd18d63Z/s/dOPPShpH7S0GsDK13e3Gn862P681NubHESkiNR8d3U4Rf+99f3XwXb+Ylf4ySh8p2QtgdcqylHnUprz/xbKMRrM/a6ScolxM7i/2H3bTk4g+RRMp2wpgpVJO0UT03fRksf/wYnI/Rcnd4Nbb3Qfd7E2kJkKaAa5RjtR0szdvdx90g1t5unMvDSdRO3UGWItG1y4NJ9Ode3k2ulv7eVSPzgDroabaz2eju20Z3ox+6d0ZYF2kXPtlHd7MUYs1ANbvji753z+iAVizQ9oGAOtJoAEEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgARBoAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgABBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgTYBgEADINAA/4tAVysArJ+aIzmiAdZPyjkvXqZmELVYA2A9TueSmkFevMyb82epGUXy0AGwJrdzTc1oc/4sj8+f1sVZpDbCEQ1w7Uqkti7OxudPc7t8sX36uN3ci9prNMA117n27ebe9unjdvki18g3zp4MXz1qxwcRTY3eezTAqtVSo49o2vHB8NWjG2dPauTm8OiTiBjN/ijLy27rTh5MIlLU3lwAK5OajTzYTvVq6/VPk9OfI1KKaA6PPo5IEWljfrwx/T1KX9KwNGN7Aawqz9EuT0YXv07++nFz+ltEendU/wM6u8QQrgfzUwAAAABJRU5ErkJggg==",
        "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAyklEQVR42u3UMQ0AQAjAwOeNMTDi3w82CLmT0KGR1Q+Afb4EAAYNgEEDGDQABg1g0AAYNAAGDWDQABg0gEEDYNAAGDSAQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNAAGDWDQABg0gEEDYNAABg2AQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNIBBA2DQABg0gEEDYNAABg2AQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNIBBA2DQABg0gEEDYNAA1w0IHgFNVudJ+gAAAABJRU5ErkJggg==",
        "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACP0lEQVR42u3aQY7aSBSAYVe5TAOG7qiTKMeZRZZz/0NEybQmjW0ayq6aBRlyghCkfN/GVuHVW/x6Mg5/ff67+V/qum2/67qHlNpaawPArxdCmOcl59M0DnPOP5t8vet3+93+KaW0LHMpxcgAbqPW2nVpvV5vNv1w+D4Oh8t5vFz2T+/ef/xUa8n5XMpiXgC3VMqS87nW8v7jp/3Tu5+B3va75+cPx2m8rtuGBXBbP8J7nMbn5w/bftc0TUyp2z0+nt6OIegywO/udAint+Pu8TGlLm62fZdWxV+CAPeh1Nql1Wbbx261WpbFNxsAd6LWuixLt1rF1HWlLN5vANyJEEIpS+q62NidAe5ykY6GAHCfBBpAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGgCBBhBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGQKABBBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEQaACBBkCgAQQaAIEGEGgjABBoAAQaQKABEGiAPy3QIZgCwN0JIc45x9jWWk0D4B7UWmNs55xjPp/btg32aIB7WZ1D27b5fI7HaczzOQo0wH2IIeT5fJzGOM95eH19WG+85QD47WqtD+vN8Po6zzk2TTONw8vLt822vz5gRgA3LvPlstn2Ly/fpnFomiZdjg7f/y3Lsts/pZSWZS6lmBbAzcTYtm2a5/mfr1/G4XA5TNefx+FwOr1t+13XPaTkuw6AGwkh5DxP0ziNw5zz9fw/k3vBaKDhFvAAAAAASUVORK5CYII=",
        "entry_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAB2ElEQVR42u3ZO3LcMBBF0UaDmI8Ca0kOHHr/C5HKljTkoOFAW3BJE5yTMH/BrS6w/fz1u0WsiNba6Xzp29YCgK+2Iub9vt8+1lqfWd4+P5n9+vS0jVFzVpWlAL5YzxzX67Zt729vVbNF5Irovf94fs7MYz/UGeBbVNWxH5n54/m5974iskU7Xy+zas5qXjcAvk9rMWfNqvP10qLlOI0xzvM+1RngIRp9n2Ocx2nkto2aM2LZBeAxrJpz20a2zKpq7meARzmiW1W1zLQFwGMSaACBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAAQaQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBoAgQYQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBkCgAQQaAIEGEGgABBpAoE0AINAACDSAQAMg0AACDYBAAyDQAAINwH8J9KrKzLWWLQAewVorM1dV3u9H9h7RjALwGFr2fr8feezHcdz61t3QAA9wPkff+nHcjv3IFev2/tEze0+NBvjmOvfsmbf3jxUrW8Sc8/XlparGaWT6bQjwDTJznEZVvb68zDlbxLYiWkTVfPv753S+9G3zGg3w9WbVvu/77WOt1SJWxD97W55EZdh7BwAAAABJRU5ErkJggg==",
        "entry_f": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACwUlEQVR42u3awWpUZxjH4ff7zgkmUzQ1VAYRI3QxCiVZCUW7iJJFF3YhQulVxIUbVy6kBSkUF819iHfgzlDoKkOgZmfExWCJTbUnkcw5XxeTW+hMoM+zOBfwX/x44Xxpbf1OilSilLmzceVe17/RzV+KSAHA9JR89DaPtuL1s3T8YZLl+qTOiyvd6oNq4UK9P8zvtiK6iBRRbAbwH5vENnfnrpUvv28v3srbT+NgmCLVJUr5/Ku4+aTa353feVw3byI6aQaYeqbzuHf5aHC/fPOkvHwYf+2ktW9/GH+9OdfuL2w/yjEuVc9OALOJdNt0UR+u/nhcLdW/bdTd8t36sy/O/P74pM6ltRHATJSql9vmzO5mub7ZLd/Nbf92ej+smr2SF9QZYKaFbkteqJq99H7Y9m/n6PXzwasUJZKXGwCzllKKkg9eRa+fI4q/ggCn6pCeZDl78gxwOm/pbAOA00mgAQQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABEGgAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaAAEGkCgARBoAIEGQKABBBoAgQZAoAEEGgCBBhBoAAQaAIEGEGgABBpAoAEQaACBNgGAQAMg0AACDYBAA/zvAl2sAHD6lByRIiZfAE6DkyznaEbd4tUSKYpTGmDmd3MpkbrFq9GMcjV6Uc6vtL3l1B1GqowDMLvTuUrdYdtbLudXqtGLOu89H19c/zTYyNuPctuUqmcigNn0uW26qD8NNsb//FnvPa9j/LHa+aW7+XOz+tP87q918yai8+cQYMpxjsjj3uWjwf2yNKhePozxx3Rr/bsSpSyudKsPqoULaX+Y//4jootIMg0wlTSXiNydu1aWVtrDd3n7aToYpkhpbf1OilSilLmzceVe17/RzV/yqANguko+eptHW/H6WTr+MMnyvwmI1UvGmk33AAAAAElFTkSuQmCC",
        "pill": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC3UlEQVR42u3bzW7bRhSA0fkhJVqUhcRpn6RAd33/l3EcQzJlStTMdKFGaPd1rMU5S3JWd/FhAF7GP/78K/wUY2ytpZyGh816GLrc55xbawGA/1uMsZRyKctpnuf3Yy31GuHbge52MoTWWhsfH8fxse9XrbVaizoDfJDWWs6571ebh+2yPU/TYTocbkH+d6BbjOnLt6ftuLtclmU5X+tuggAf2ujLZQkh5Jyfnn5frdev319aq/+5QceUnr79ttlsT6f3GJM0A/wa197WWk+n9+24SzG9fH9utYYQ0vX11y9PtzqbF8BnlDqdTu+bzfbrl6drtVMIYTOO426nzgD30Ohxt9uMYwghpZQ34+NlWdQZ4B4afVmWzfiYUk7rYVitVqUUcwG4B6WU1Wq1HoY0DEMLIQRfBQHu5RrdQhiGIeW+r6XY2gC4lzzHUEvJfZ+63PkbBeCutNa63CV1BrjPRtvcALhTAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQAAg0AAININAACDSAQAMg0AAINIBAAyDQAAINwC8MdIzRFADuTYwxXcpFowHurc6XckllWVLOrRkIwF1oLaScy7KkeZ5jCCEoNMC9JDqGMM9zOs3z+XzOORsJwD3IOZ/P59M8p1rLcTp0fd9aNReAT748t9r1/XE61FpSCOE4TdN+v14/aDTA59Z5vX6Y9vvjNIXrHnRr7cfry/H4ptEAn1vn4/Htx+tLay2E0P3zotaX5+f6rW7H3eWylFJCCNbvAD6+yy2EkHPuuvXbtH/9/nK7KHc/z8TW6o/n5/PpNI6Pfb9qrdVamv07gA8TY8y5izEuy3m/f50Oh+vj62bdLdDtenQ6HN6P0/CwWQ9Dl/ucs0YDfFCdSymn83ya5/n9WEuNMbbWbnvPfwMETTKzj6pEXQAAAABJRU5ErkJggg==",
        "tab_n": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAAyklEQVR42u3UMQ0AQAjAwOctkbDh3xY2CLmT0KGR1Q+Afb4EAAYNgEEDGDQABg1g0AAYNAAGDWDQABg0gEEDYNAAGDSAQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNAAGDWDQABg0gEEDYNAABg2AQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNIBBA2DQABg0gEEDYNAABg2AQQNg0AAGDYBBAxg0AAYNgEEDGDQABg1g0AAYNIBBA2DQABg0gEEDYNAA1w0jdQEmaZkMrwAAAABJRU5ErkJggg==",
        "tab_h": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAACfklEQVR42u3aS27cRhCA4epmk5yHY9mK4kWyyCECZJf738WWZMvwPDgku7NwAPsCkgbI923JVS1+FBqV/vr7n/jJuNnsdvuu9F3pogUAzyvFuqzrMh+Ph+l8/vlLiYiUUmst53zz/naz2eaca621VnMDeHYt+r4fx3Gz3Z3Pp6fPj7XW71kuEdFaK6X/9e63fhjny7Sua0rJ0ABeRq11XdcUsd//MvTDw/2nZZkjIkeknPPt3Yeu9PM8RUrqDPDCUkqR0jxPXelv7z7knCNSjmhvb94N47Asc4Q0A7xmqJdlHsbh7c27iJaHcdzu38yXi8UZ4BpW6fly2e7fDOOYd9t9Tqk52AC4Dq1FTmm33efS97XWcFIHcDWJrrWWvs9dKd9POowE4BqklGqtXSnZLACuk0ADCDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMg0AACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAg0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAJtBAACDYBAAwg0AAIN8D8L9LosOefWmlkAXIPWWs55XZa8zHPOOSIZCsB1SDnnZZ7z8XSorSV9BriSPKeorR1Ph3yZptPhWz8MXjkAXl1rrR+G0+HbZZpyRPr69OUyXUrpIzQa4DX7XEp/mS5fn75EpBzRaq2P9x/XZe77MVqzSgO8/OIcrfX9uC7z4/3HWmtE637/48+UUq3r6XjIXdcPQynlv78BeH4551JKpHQ6HR4fPq3rmlKKiB8trrV+frgfN5vdbt+VviudBw+AZ5dinud1mY/Hw3Q+/1ioI/4FLUvmRPtHSzUAAAAASUVORK5CYII=",
        "tab_s": "iVBORw0KGgoAAAANSUhEUgAAAeAAAABACAIAAABN3TOYAAAC60lEQVR42u3bwWqcVRjH4fecMzOJSZsUMREztNoiCC6KtFCLtBs3Lno53eUCuiu4des9dCGIqyp1E7Qg6KaCMYpN0TYm02Rmzjku6sIbaDrI81zCf/Hj5Tt86eq1mxERkSNaRJQ3Pxxc+CSdvRirW9EDgJcrRRz91v/+ef7LF/WPb/8b5HT12s2Ucu8tLb0+/OD24K2PUi6t1l6ndgM4jUSXUS6ltzr//ZvZd3f7yZ8vsly2xu9E9LT+3tLNT4eb79eT520+jV4jJasBnIY2a/NptDp849289XHd/74fP4lIOVLE0rnR9TtlZXN2dBApp1wiZYsBnNYJ/W94Z0cHZWVzdP1OLJ2LFDl6H12+PVzbmB8fpDw0FMCrC/VwfnwwXNsYXb4dvee8cWUwvjGbTNQZYBEaPZtMBuMbeeNKLudvpVyiN7sALITeUi7l/K2c1y+1WpMnQYAFOaJTarXm9Us5nRn3OvUqCLAwhc69TtOZcY7udxSAxdO7wxlgQQk0gEADINAAAg2AQAMINAACDYBAAwg0AAININAACDQAAg0g0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDYBAAwg0AAININAACDSAQAMg0AAINIBAAyDQAAINgEADINAAAg2AQAMINAACDSDQJgAQaAAEGuD/EOiUrACwcFLK/XAvlVH0Zg2AhdBbKqN+uJfbs0e5lN67TQAWos+951Las0e57t7rrUbyMRpgMaTcW62793Lb35nv3R+urPQ2MwvAKz6f22y4sjLfu9/2d3KkNH14d3awP1he02iAV1vnwfLa7GB/+vBupJSjR5w8nT7YrpPHw9W16K236s0Q4DTD/CK8w9W1Onk8fbAdJ0+jR9kaX0gp9+MndffLeG1c1i+W4XKkEr0aDeAUpMFSGS2nXGZ7X08fbPejX1PKEb1sjd+O6BE56qTufdX++jFSjkgxOms1gJef54jD3ba/M/vhs/lPn0d9HpEjWkT8A8/H9bQzjST6AAAAAElFTkSuQmCC",
        "chk_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABJ0lEQVR42u2UT2sCMRDF35sEVHBXXV2oUqHfpJce+/3vpX8W3SLqZdWdZHooRYu7FmmP/TGXkPDyJpkZ3j88wgyAUCgCGAxHCIAWY7T4tT7dPuJh5pzPJnmn04XBzMCTo0aSIPb73ep9GUJAC957fzObk9xu1mbx08N3jJQkHU5v74qXpxC0UUhG49yiLRdvdX1QVdX6LLSuD2VZwOIoGwMg2eCo2+ttVivvfZOXI07cdrtOkgFFLMYGRwSt5f3OUjQAbLlPcA1s1blS6AL/Qn8tZGgtFTEYL5biyecTaFWSXVUl6VBV7SIhhjQd7neVxdjYIm46myfpoN9Pta5FKOLOQpzzoywHpVwUZrG5+1W1eH3OJnmSDi6OkeqHMQIyBC0XxS8H2wd9QMC0LRkUvgAAAABJRU5ErkJggg==",
        "chk_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABHUlEQVR42tWUy07DMBBF79gucayKJgQkJMS3sGHJ/38AD7UQTFJU3ATFHhYVahWc0AIbzs7y1ZHH9gxdXd+AGYAgQUIADMYWAkAcQuDwud7d3qLALKXKi1OtU4DAjJ6JCOCmWVe29N5jAKWkOr+4TBLt3BuD6UuCAQIdz3Ktzfz+1ocuLsqLs8nkqK5fhBAYZlnbWVZkRWHLRyJi7heoktQ4t5JSYhQhpHMrrQ0J4sCxABH2ZFMk4nmBQyDCgOdAUewxfiYaucT/LiL+G1G/f3ZFgXnv42w6Op4X7doZM/Xe8ygheGOmTeM4MMX+sKpsmWidZSfjTZua7L1ta2sBcKwI1flu/nD37Rh5XVaVLX0YHiMg8r57flr8crB9ALihqDP3dZJpAAAAAElFTkSuQmCC",
        "chk_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACV0lEQVR42p2UO2uUQRSGnzMz37dxs5psNGBhMKCClYpBvBUWCQhioyIIir34A+wERbwgYmFhbRO0Ugz+AvECGtFCEETFQkW85GLit9/O5Vis0cTsKvhyupl55p0z5xzZNbIXVQBbweSgKL8lgJCaxBJA5OfmRXKoktXTmkNa34BUkioyb10xImgpE8/k9XVpTnZiOc3rcehc1rcqFBHUtL0OsfUB37fZPTpBaM+yA7svuZWbwsw0mkjxz9BoiBpDbHzPe/qj5ubLY8TAnyCX+rdoUWCyNjZAYbakWgGyUDTT8iFru4iNxaaM2MpifEtJsYYd60zpkVbWbQau7WaDRhakd86qYbrQ/VvclaOVwzvcTKnGIKpIp1/DzP9oQBVrmCrYttYeH86mCh1/k5xFFW135ZyjOUpINDylxxqagRU1Obkvd5YLY/7J21jNpUMBLQQlcIZT+/MjO92naQ2JMwfzgT65/jCMPY0rahIjf5cDjDBbsn2d2bPRgv38TVf2yNY15uGrdPGO760SEv+UgZSU7gr3X6aztz1w+kB+bDj7OqOnbzadXZAVQTuDxIImpVZh9IE/P9ZstdSpW833E9qVkeadVRG0fb6dxlJM3qqa5TUZfRDKAHD3RVy2ROKCRynRQ2gPMp8e2cGRMDuN2BjprXLzcRNYukTSPDOafFbrDu/GiQ3EoGkR6PW1UF//q2kVemsAUZHfHSxZV7effO/e3ECkbSfYwdUD5uO9RAVXJfrkv6dQpFBoK3whsYGf1A93zfPL4juPEUTwE+bF1dZgs/872H4AHrgsPJl0a5oAAAAASUVORK5CYII=",
        "rad_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABuklEQVR42q2U227iQAyGbc8kM4W2UFII1Xb3VfZiL/f9X2BbFQKkpUDCTObgvYhUdUU4qNr/ztL4G9n+bfz56zccSAgJACF4uFjyc5AqNRiOlNLAAACAYK15X7821l4EQkQAyLK8d33tvavryrsGAGSSan01ffhe73ZlWQAAM58CMfP02w+V6nI5CyEAYot2zu2rnRAiGz8kaTp7+YMAx0gEAHfZWCtdzJ8jMwlJRIiIiEREQkbmYv6stLrLJny8NEqU6vdvVouizT/4klviclHc3twmaQoA2AkaDrPgvQ++LadTiBijd94NB6M27gAppY2pifD0UBDQ7OtUKUTsbDkJQd47xHPjRfTeAREiHW32fxGFEKVMmM89ZJYygRiZYzfIWqN1L8YzJAbWV73GWmbuHAut16WQUgp5wrXMTCQTmazfX9u4A+Ssrart/SSPMTLzgUuQmWOM40m+2W5c08ARcxMAvJVLY00+fSTEGHxLbPNj8ISYTx+tsW/lAs8ubfHylGX56D733hmz/7y0UibVdlOWxTEH/bO0ALBazdOtGgxHvV4fuP9xRlbL+aVn5EONtcti9rXD9hef5/BRH5kimwAAAABJRU5ErkJggg==",
        "rad_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABjUlEQVR42q1Uy27bMBCcXVqUg4gSrSRAUaDf0kOP/f8vaIGksS1TDyAWJXJ7IBDYqGWnRee24GC4S+4Mff32HX9AqRWAEGZ8GKvTItO6srVe3zEIQIT441vrmsn7DwkREYD64akoLRN5P85xBqBYGVPdF+XQuWa/BSAi14RE5NPnL/eF6TsnEgFKZwGz90citvVjluUvzz8IWFJiAJv6sSjK1jWAEDGdgQFpXVOYclM/yfJonGldGNv3jojeezkHEVHfu8puskxjgcTWPjBTiDG9FBaUYgxEVNpNqi8I5es770e6/b80+jHP10R08clZKZVuu6kUQ2C1WmIy/hM4hMCsrizIafMxzEtMHo9vWue3ZSC5zsfxKCIXp2Pn9jGKYr7SlIikrjt3SPUFocn7oXfGWBFZ2FsREWNs6w7T5LFAYgCHZjcMXWVrgESinCECVNl66LtDs6Wbpv31/PPUtCGGZFqt8yjiml2z3y5t0JlpAex3r13nUoysVJZipO/bv4iRd0ze715f/i3YfgP6jOMw3iNfHAAAAABJRU5ErkJggg==",
        "rad_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACj0lEQVR42q2UTWucZRSGr3O/z7yTyTgldVFik4mJpYMgMUK7FFyoq2o2Waprf4SQRcFfoAtduVCXQfHjB2gXXRWswQ8CsZCxpYmooel0fOd9n3NcpAGxky7Es364OOd+uC976eUrABgYOICJ1AVoRoQDIAgITp90QgmI6Pajf4Uzg0hzgDWH3Nux4dc2Gv7j2akgw4DkF95k6XWVbW/AGwCd05MDP/9q7H2p3U8gE6eyiuVnBpjltc20/Equ6lz/hTciW2TPda4rwtJTa7l7UfvfGGA2FSSIvPJGWrg0OToivFACjSqNKoEKJcInR0fp/KW88lYQxCmg6C6ytF7fH5tJ0rjGg8srurwiD8Y1ksxUj8Y8vR6dBXCYwkre31DZacb3i6IY11w4Z++sl6t9AdtDf/eLye5BdFrK3qR2z/uv2c6HmBH/Tkp+9nmvJ5J5kMTVjXK1r+xkZ7WvqxtlEh6Yyesm5p5DLSIeTUrWngtvTHowYW1Jg3llpxCFyM5gXmtLejBBRnh4eQZrT/048T+Nojo0pXCfLbm55zt3/XiX47127vrNPZ8t8cBkmtwjqqlhS39+r1bpHjIaZ3Nrsj3049O2h765NWkcGRGuVrLDH/B6athJwy2ff9FUuHunpd2DePujanVRwPavXmc6LdzdLOWq0vAr4FEKUCwvzodmWgsv5KoCymTA3u9x5zDKRFng7hFePtH13c/027WTAk8J24pbnza3b5S9HqbsDXi37d22g2dvMJW9XnPnRnHrY8Owx3UN7V/zSHb22TQzi5WBsKQ0k9ptwuOXz4uf3n8omdNLe/HYRPbHdxxcf3i+B83Yxrdj/7r9+J72vz1pRjzeR3EsNhsN7ecP/pvY/gbIa0Y1nwiVXQAAAABJRU5ErkJggg==",
        "chk_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABM0lEQVR42u1UTUvDQBSceZt4qEmalgoh9KSC3j148///ARGKVYq1aA/aprGH7nafF9FKPqTo0eGdlmGYfTs7vLi8gioAEUMRqiq+QEBJ9d777ecB6hBANQjDLB92OhFBVQV3qEqSCl2/lU+zqXMWDQjC8OD49FyMFMuFqgdY4SgpcZKenHXHo2tn67Uky4cA5s+P1m6cc87ZyjhrN/P5jNAsywGQrHEUJfHy5TUIwjovOzwTFMUiimKK0Y99fXdEiDbsr3JFBVhrB4BgHxBssr2fUAv+hf5aSKFNSRGFZ2sUdx6fgGqDlJTFKk5S56y2wm1dkqTrcqV+W5tJk/YGvf4girvOWhGKmMqIMUG/f6Tgw+TOe1//h6zdjG9vsnx4GMUtNVKulj/UCEhn7XRy/8tiewchf8Uwi5nakwAAAABJRU5ErkJggg==",
        "chk_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABO0lEQVR42tWUS0/CUBCFz5kWSksh+IiAsDIu3Ltw5///ByYmGhMEH4lIoVRNb++4IBGJtw1GNn7Lm8mXk8k9w/OLS6gCEPEoQlXFGgJKqrXWFl8PcOFD1a/Vur1Bs9UiBKqbowSpsMt08TQZG5OjBL/m109OzxphmGVLC8MfE6ogeHDYjeP2zfVVmUt6g2E9CF5nU2PywjgojDEmT2YvQSM86h8DIOlI1Gy1syz1PQ+ViHhZlsZxmyJqrWuAgi1RgHTGAbC1ZbV5gmWRfyWCErsRVSzxv4uouxGposwkVu3WcQDVzVJ/Ey0X8yiKTVFoJdYWURSn6VytdVfkcXwfRfFeZz/Llur6JwoQDKPOx/vb88MEgDOU1+0Pk2QqIvVGIPS4asEaEfFAJLPp6O626oyANHk+Ht398bB9AoF6wO+ys9DSAAAAAElFTkSuQmCC",
        "chk_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACV0lEQVR42q2Uz0tUURTHv+fe++4bn1OZ2qhBblJq18Ji0sCNK9tltCpqHf4PgRJWBEH0H7SQdkbSMiiCxkCjXUFEP8AiDAdHfW/euz9Oiwl1xje26cvZXO7lc7/3nHMPjZTHwQwAqgChiRuLvyKAieAz2DoAEKFpf1cKzBR2q9M3RGmEKPTMoD37DEHEnPq1ZfvhMafr7ViKwh49/lD3DNrEASzzbiOQPjWYlcrZq2nOqrksOTj5QB8/azdrYA/vWoOdgGNnXT3WXSXHof9VAQmgFaTEwKhNEsggzwgY2E4RhQACm2SirwzZAZfsNyVIFvbjG/IMKTA2LFIDIgBEMgCp3MMC7NCU3h2rqCU8dU49uh5eHVNbKQsBgAntqgax85AGkBlSYCPB+SE5PRFsJLzyxSsJZoAJbbRLsR51g9RACmQWvUW6dUkriXuL5t03F2lq00DNIA8ogZkpfe2CWqux9bh9RZ/opidLdvG96y2SczhYCoAgbKcYHRYXz0hA/t7k/iNUPimWPvv7z01XBOvxTwnAe0ZniDef/NwzA2D2sr45Eaxv8exCpmRzIYjbg0gC7BnFEPMVc3cxa3ypmafZjyoXAnhuIeXnW7GrkwgbXdNTpPmKTS0AvP7oDneQa3oUszNgmw/yPyvh0KTdqkFI59AVYWE5A3Cog/weM+xNUOw0X9/CJSABbk2b7I+2qW9MHy2xlyQkSEWhKmjFpEjsRBB0Rll11a7MwddzHcmB/mN+9aVHCF2EzbyJnY2didnGbGM2MdmETdV8f2GW7xwwRuh/DbY/PtUx3L1llNQAAAAASUVORK5CYII=",
        "rad_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAByklEQVR42q2UTW/TQBCGZ2Y3ZL0ObRPXcRJKEUhIvVfixv//CxxQEWnIlxOTQ7x28e4OB1cBhdgtiPe22p1n5xtvP3yEPyRkBwCcreDZkr8fVKAv40TrEJEAgNkbk2/SVVmYZ4EQEQDGk+uLQWRtVZaFrX4AgOy80GHv3Xl/l20X8ykAMHMbiJnfvr/RQW+bLpxzgFijq6oq8r0QIorHKgjuPn9CxCYWAcBo8jrUvdVy5plJSCJCREQkIhLSM6+WMx2Go8l1i0fUDfRFP9qsV7U9wNFTronpejUYRF2lDqk4Bg2HY2etdfbkdS1E9N5aZ+N43OiRDntlaYiwvSgIWBYmCDUinQyQpBTWVohPlRfR2gpJIFFjsv+LyFonZae5Goeks5Qd9o69Pw0y+V4p7f0TJAZWgS5yw+xPV229XggppZAtPcLMRFIKmaaLxtAeCrP7vr0cJt57ZgY4+g2Z2XsfD5Ms2z6UZdOgEAAs5/e52SejK0L0ztbE2t47S4jJ6Mrk+XI+bek1MXn1BhF32VbKTj+Ku0rV/U1EXRW8PDsPe2e7bHM/vWsZtF9DCwDzb1+zLH1cI0o/rpF8/xdr5KCyMLPpl39bbD8Bax3zZVocbIsAAAAASUVORK5CYII=",
        "rad_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABwElEQVR42q2UT2/aQBDFZ97a2IYQbP44QBtVkXrovVJv/f6foYeKitBCHBwbHGKbeGd7CEpRi5206jvtalY/vd23M/zx02f6Q8qyiUhXj/RqWccbx/WG4YXXPlNQRKRF5w/36+imLPJXgZiZiMbTy/4wBPN+X2qpiEhB9fsjPxjeraPVj2siMsY0gYwxV+8/nPf8bJuKaGY81TRVZZkDKhxPXdebff3CzHUsENF48rbXC9IkJjKA4iMBisikSdzz++PJZYMjOK4XDMIsSwEQ8akzDCDL0sEodFz3+Sl+B4UXE4C1yMnygcSsdQVgOBrXOmp3uvt9yS+FwoxyX3qdDjNOXhCWZYnoBjvPEq2Vshlc+9j/RaiqClANcfw6qpTWj0Zq4n/YZa2W8yLGGHFaTr7bGXM6FkQ3SxGjgAZTxhilLBFZ365q/ZZFnsRRt+uLCNFJlhGRbtePb6OyKOoaBUS0Wi42m8QPBkQsos2RRDQR+8Fgk96tltcN4arpm3fMnCYxM857get4h28D2Jbdbp9ZdmsdrRbzWUOjHUBPq/tss90kDFaWrWCBoUWybbqYz9Ik/rt5VBb59/m3fxtsPwHVxt95nFL7YQAAAABJRU5ErkJggg==",
        "rad_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAAChUlEQVR42q2UzWtVVxTFf3vfc+99+XiRYC1qTVRetW0gFUwIdKAddCIORIwToaPif1FwEHBQOum0tP0DFCylY3XeUlo0YK0QkLwg0lbiR8x795579nbwGpH44qSu8WGx1jp7LZlbOAGAgIABiJKPA8QN3ABQcHB2RthicXBpHwqdszo5I/kk4HHd1u80Kz/5s/uvPBsOmVs4iQBZPnMx75zTsmUNbg0gGjRgVT+u/BjvfA8JZyeubP97BxEpPvmqdeRUqmOKfVKjJPFkTUyxAi0PHGfiw7R2XUQQdiKaDh9dbH1wun72VJBMM0c2a4lJ8iCZqrulql/u6VjK7Z/ftvLaDpX2wbyzGDd6Ipmq9iLmzB/W+cNqTi+iqiJZfN7Lj5yXsSkwRIeEHd6/oOVo09vIsqwX6bwrX54pZqcUWO7a5Z/rlb99JNdkTSjbobMYb38z1JrKO8ct1qpiTlCWFovZKU1GMmandGmxCIo5glpsdPfHaIE7sj0q1dakWyOqmzXHpvXoXk1GpmRKMo7u1WPTulmjiptT7kLL4RnxlqDWXxcNbjZacGvV7j20gZaBrnsP7daqjRaYISpUT7CKYSeg/u/vmhdmrkJjXLpWL3dtYG25a5eu1Y2hgmOaB3t0G6sRwbe7k/nPPm99+q0juA2+P8+YPaDA8prFxEiODfSo9m984c+7iG518JWD3LdnF9lIOT2Xqj5IEQRYfeQPHnsRKDLMzD0V4+PVn1fswU3Q/7r9WtjS3P2hWv21aE8gmqzBbay0sdJwS9YgWrQnqu4vzd3vRBR5U9dIazfd87B7JoyMIYWjSNDQCmWJpfqvq/GPr8HeUFqZWzjxch/+54y8nWF7AdE0O4Hs3PfxAAAAAElFTkSuQmCC",
        "popup": "iVBORw0KGgoAAAANSUhEUgAAAlgAAAJYCAIAAAAxBA+LAAAJvklEQVR42u3by25TZxSG4X/924YQY5yEEHBAQRW0g3aIxLD3fwPtoAdVRYWQ4IQYHwLYe68OrB5uIfHzTDzwHq3Jq8/ajlevfywbUUqWKLl3cDjaP9i5e682NbssUQDgpsoSNbq2+/zlevrx8upykiU2ydvo/fdgxnD4YPzseURZzGcfpler1deISEcE4MaKUjKz379zb3dw9OT40ePj07/+nM0+lZKlxL8hzFLK4/Hx4aMnF5Pz6dVlyYxaI4xBAG6D9Xq5XMwvJuejvYOTb15OPrw/O327aWEvomTG4yfj8fHJb7/81LbrpulFRKYpCMBt2YUR0TSZOb26mM+mL7/7oWSevT+NKDWz3B8OHx2Nf//1567rer1+KUUFAbhlNmnr9fpd1/3+68+Pjsb3h8PMUqPG+PhkMjlfr1dN00ggALc7h03TrNeryeR8fHwSNerowag2dXp12TR9FQRgO1rYn15d1qaOHozqaP/hcjHLTG/GALAlIkpmLhez0f7Dendnd7FY1FrNQQC2ZxTWWheLxd2d3drrNZv/C7oLANs0CmO1+trrNTUzVRCA7WxhZlaHAGCbCSEAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQgiAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAIghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAIoRMAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQgiAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAIghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAghAAIoRMAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQAIIQACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEACCEAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQggAQgiAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEAKAEALALQthRGSmQwCwbTIzIup63fb7d7QQgG2rYL9/Z71u65fPy8Fg0HVdRLgLANsgIrquGwwGXz4v6/Tjxe5gGBE2IQBbMwdLROwOhtOPF3X6adq13WjvoG1XRiEA2zAH23Y12jvo2m76aVqzy9N3bw4Pj3q9ftu2WgjAba9g2+v1Dw+PTt+9yS5rRJnPZh/OT198+32tdb1ebZ5zLABuWQJLKev1qtb64tvvP5yfzmeziNKMnz4vJRfzWZY8fvq86/L6etm1rZMBcGtkZte2mTnaezh+enJ+9vbs/btNH3ubj1Ly7PTdcj4fP3s+2ttfzGfXy8Vq9TUivEMDwA0egv/8U+Le7mBwf5hZ3vzx22z26Z8vS7x6/eP/ni1Rcu/gcLR/sHP3Xm1qdln8SgrADR6DJWp0bff5y/X04+XV5SRLbJK38TcFyWXs/qg2FgAAAABJRU5ErkJggg==",
        "sb_thumb": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABHklEQVR42u3bMU7DQBCF4TdjGgfFSlAKBOIsFJTc/wh0VpwYEYvCMxS2HK8UBAf4p/HO7qddzwGevb6966/yZWVT7+7uSzvV3bJKab8/3DdbSV/9Z9e1N9D+4fD49PI9DJK2zzuZumNbPOduTbMbhssY4xjjMFyaZuduCzJJZh6K9c+Gwmy6Yv4oMxVm6yHCMrOczsp5yh3XPwoEAoFAIBAIBAKBQCAQCAQCgUAgEAgEAoFAIBAIBAKBQCAQCAQCgUAgEAgEAoFAINDvKKUsT1Y7MzIzeeYKyNPsmi5MSZnh5dMuz5zyhjkfRGTfn+p6U3lVeVXXm74/RcxXXxOP3bFVaopFdh/t7VikSV3Xns9HSRFhq0mKgOV0vG6n+gGmz1145gwbwwAAAABJRU5ErkJggg==",
        "sb_thumb_h": "iVBORw0KGgoAAAANSUhEUgAAAAwAAAGQCAIAAAAVxBY8AAABT0lEQVR42u3bsU7DMBgE4DvbY8WOSBAgtYgBIfECDIy8v1BpoUODWICh6mjnGJy0RRUSD3A3xb+/WPYDHB8enzCGpKTDj5q0F4CkmCKAkgsBHSMA0+n16VkL4ON9vVzMd/N4cTUjCWA6u7m9u+/7klJqzy9zzt9fn3UrAJQUY2yadrvd5JxzztvtpmnaGKMkgIEEgDCsETiMJIUYAZDjnaReEMDxshQk9XURxqcRR9kNA/4RIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjoz+R9qXEfXbDoRNIBoKAxtafCJLDEam2H/tSaiWxrx1DgGRfCgAJARDJUkrXrSeTk5RSSmkyOem6dRn+VAJQG4rLl2eor7XI1eui1iLr1q/u5GIxf1stMRYsd0kHbwHJkguOqpo/516EojKV3z8AAAAASUVORK5CYII=",
        "tick": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABo0lEQVR42r2SP0gbcRTHv+93d7lorLGYLFoQh1KwowQ3MVNLBymCWVWEdhDBMSbI5Ya04qgIuhQ6dIm0Gv8hOAg66ODi4uIotLRFMGLSXu5+9xyOk0tDKKHU7/R+v/f7vN/78h7w0GJm+heaAMAwWDTN+tDUUqmzefiAVQCY/WKl8ofyMrtlDwGAwSzE3/wVCqyYSXLSn8sJvU1Z0nTxBMTPAOD5GqiuxWARg727bPFXr7EnfyycMM9uWMvBXM2PUx9Lnctj0Ss/CQDWOh6rYWcnGlcHrr/ZH/LDockCs5IiuACx8B/PbdvJrp7IWXaz+tYkcgHAJHKVkP2pI64OlL7LExXatMEsRuHBACB8HxL8VKhKt96mrWSK1RlsfQ1nitZKe0x7cfPTuXBw+8ocpgpyAJEH31swmIVJ5GaKzrgeoUVFFY8qN/Z5S0Trk1JeVSvuy3evQ6ejBVbWUiSDtik4KjNJTnqzmgjrYrc1qsQqJdf5XbYG50dajz3ftXCd3qyyBgDp9XL/+yO5n96wJoJ70NTGNTr/KWpYJOfF/kT+m+4AYSm4XWnQuk0AAAAASUVORK5CYII=",
        "menu_chk_on": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAClklEQVR42q2UO4idVRSFv33+c85//zvXO4mv+BhEsLMRElQIiKKghRAtFSwsxGBlJcEUyVWEEEjQ1sbKyoAPJL4asRnwkcYiWAXR0aAxJPO69/6Pc5bFODdzR4lNNmzYxT7rrLX2OdsAkAwzARx4V/2wQc83qJuuGjvC9xbVRawdMD132MY7z9p2cfD4pbtcOTwm8aRlLeScDdMcEDI55yRnm2Z8leu1N5ffuO13JDMke3TEvi7U34eqXOqmCRDXD8P3CtpJveLb8sFvRvzhMFNb1KPQL5eajc1aXS11zX9namS5EalWs7FZh3651Bb1CDPZwZO6iXpy3hXhbnUNmNn1uGxMRS8awSR8JKf2N8rqftdeWYugCrD/0UOX4ZUnAncuGnUCAwNV7ZW16IpSAvKcA7sgvYPVMTz3sOfw44HXDwWkWV8uSsnN3NsB0iVwtmW5L+DSuji0v+DVpwJZcOa7hK4NxADc3HQF0xZuXjDGDZQe1ifw0H0Frz0dMIPTn7V8+WOiH428Y7gzIGdQJ3jxEc97L5c8cI/jl8vijkXj1PORPX3j43Md7y937OlDzrvkz78OuPdWx76h8fYLkXe+aHlmv+eWgfH1+cToo5ZhtcV8d/iZKkH0cPzDhotXPS89Fjj2bATgp4uZtz5pqcLWZbvICMCl2gxw+kdeFeH05y0nPm0AWJ2Iox80XB2L6JnzZduVVJv5sHfYUE8m26wAbh8aZ77t+PkvsToWv14Wgx6k/C8QgU3C3mHjlo/YOrizvvIm1CApZWnQQz9cSLrwZ1YVpS5J6FoKNb7yBu7s8hFbd0gWUjlqx/VKHCyU5kuzIppctEE/WtXbqp2PZrMsLQ4WynZcr4RUjma//8askRu02P4GEuZ6oCIMBcAAAAAASUVORK5CYII=",
        "menu_chk_off": "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAB+UlEQVR42s1UMWtTURg95753W5L3UlJbk6ZNQZxE6KZOFhyVSung5D/QX+AgLQUHf4H+AwdxKGLQTaFO6ijiJILamLS1wfTFJu++exxeLbVY6JDBAwfucM7HB+fcjwAgiSQFAE+fviuWZidGOp3PAMr4Gx2Uy2fQ/bI9WFy80Dvs5Z/Ho7XX02ORuQvwapb5spcHBR4eI0KGBkFgOoBe/Ez8vZtLlzckkZLYePWmmvXTt5Vqrb612YJLXUISOrIP8w0Q2jCaPF1Fu9X8GozaiwtXLrUMSbm9wXJ1qlbfbDcbg77m7BhnVYjrsS3MHKYKcd2OcXbQ19xmu9moTtXqbm+wTFJ8/PJ9bH/9+FgsRpPd3d75G9fnP+EEePJs/WwpLn7o9ZKttHDqnCmG3kIoJUmSTkTj7RXJKCePoVmRzEQ03k6SJIVQKobemtRlomFGkkAarpIegEj+kwCUa9KQJGmYpS6TyePI03EuE06IA+2+12BI+F8H7XcvDAOe1Hig3fcaGwaUVyBJgHUrkgFwXPQEwFxjnSTJK7BhQNNzJgXRjaLIbic7lVXSM+dxFfCrpN9OdipRFFkQ3Z4zKQFg7fn6g6na9K12q9lIB7wzWvbfUhcrPlKH3TCgDXfZ75gZO6L7lWpt4Xtz4+HStfnbQ/u0wzsjwzpsvwESimjHC9zLgQAAAABJRU5ErkJggg==",
        "ico_system": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABhElEQVR42q2TQW7UQBBFf7WdSZgYISQkkHIAWCHgAIg1EhdASNwHbjLLLBAskBELVnMAOAASlsDT7na32912fxYhYQIJCyZvWapf+qVfBfwBSUWyuKBekFT4F6vV6kzonDtKiU985GNrefuinnPUdV0CwGbTP4rTfNy7wWSeEOLEOE3vmk3/4NTNX7YBoO3sizTNhiR9SNTG6a5zz7R1r8OYvsc0Ta22z7c1pztL348PhzG6YUzUxo1uiLmz/sd6vd4DgLZtbzg/vg9jCq2190kKSfXbuvFvSXLT9Ukbl90Q2VnfGmNukSwBoGmayoex0dZ92F4bzvGod8FYF7I2Lm8P0Frf/OV0AQDauFd+iLnv+zsAoAAg53B3udy/Ps8zRUQuCSmTlELUm2sHe0IW984G7IICAKUOvng/2qIohCQv6xURzsxPh5AoMn8GAFXXdXl4KF/TnD9Vy30hOZ9TKVWQLEUkNk1TLRblyzilj1VVfavrutw9xp0P6UpO+Uqe6X/f+SdUpcXgscHyyAAAAABJRU5ErkJggg==",
        "ico_light": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAB3UlEQVR42pVTsU7cQBB9a/sOiEKBxFfAF3ApCAUtVHTpgCClIz/gJvkCinwC0pXpE3c0EVJqN/4AFG49u+u7Wxu/FLc++S6XSHnN7s7szOybfQMEkIxIxiRVOA+Nm3/Wxpx2/rAu72wEyRgAnshdkizF3gV70iXpI+qMpZudTcReK6VeAGAfaFw1/64i/AwVqZRqRapjTe6FpGpZUYu7IUlx0/eBTrROrzTVR5I0ZnrSf+2S30Ts1bO4cwC4GI9j7/3Ie3+Upmnnvy+Nu+3HgKQiGWVZlnQVjTGH87p58E1L37Sc182DiBx0/izLko09ITkoimJbi3skSS2u1uLqsH/M83yLZLISpMV9IPmjNPYLAPwSeeObllpcXZqKpamoxdW+aVmW1QgAROwlyU/amNME/wE1aBQAtFDvALxViP6gkOR5vvU3CkVRbJMckNwh+ZrkcNnEfkNE5GC9icaYw3+pbyEm424nYu8BIE3TyHt/5L0fXYzHMQA8izufiL1a10C8+LrpCUkGscQbhBQFkVGLu1nGdoOhyT2R6rg/MGLtpXWzbyR3umQTsdelm52tiGmdTvfXpdg7knwid1ee3UPSC1QAIqXUC8mFTfGrrbzsvxrOw7U2JKFSqgWA3/0q5Act3DFZAAAAAElFTkSuQmCC",
        "ico_grey": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAByUlEQVR42q1TwUobURQ9981MiMlkzCZYsipZFKEgfoBI/QS37lz5A6W7rror9QPqJ2Tj2oVM8R8KUiF0kxAZGcc3k/HNmzc5XRSLbUVK9Swv53Dv4dwD/AGSiqT3wNwjqfAYxuPxL2Gec6203C4tt/Ocaw9x/toAAJfXxaZ17qSyDe9Q2YbWuZPL62LzPve3swEgzfI9WztnbH2V6cVhqvVWqvVWpheHxtZXtnYuzfK9+5o7z5Lm+YaprClNdTqdsgMAWuuB1noAANMpO6WpTk1lTZrnGySFpJI4jv2dnR2X5YsvLd9/vSj0qGm3Ox3xDkC8BAAIvpdsPnvGlN0wmljnvvZ73TdxHPsCAEVRvFBea2br+lM/6r7Tuny/BF8JJAMAgn0F+RZFnQ+ZXnxsBcHbZWOHYRjO1U8b3vpKOxChHM9merAERwK5gcCDwBPIzRIczWZ6IJTjlXYgpLcOAI/n+g9QACDSnN+amhTuDodRoiATgqsgGhANwVUFmQyHUULh7q2pKdKcA4CK49gPw3BuXX3WCvz9JEl6pTRHSsmFCLoi6ColF6U0R0mS9FqBv29dfRaG4TyOY//JMT79kZ7llZ+lTP9b5x99kqtR5BwibwAAAABJRU5ErkJggg==",
        "ico_dark": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABiklEQVR42p1TvW4TQRj8vjsnBEeYNpLLSCQdCUVaUiDxALQ0vEk6noIXcBVR0dkvYVGjFFES5Nvb2+9u/yfNJUKWuRNMubszOzvfLNEWABQASvofLBaLZ6JS3bFS3XEvyqPk5XI5ISKqKnMeY7puWntbGXP25GqQ/HRgUzefXYg1ANSNXPV75SgZABvjzjvnpXMB1sfOGPMWAI8JFKvVqmBmhJy+HuzvTZ3zcM63IYRfzAwiykMCTEQkgjnI/QTRITMXOWdFObyZzWYPALgX2u2AiChnezKdvniVc0ZKKb082H9NNDnt0x8MsNjKgwHQpCw4Er4wM9br9XgnRDA3YnUjNistuW7a5ENKSjUfeuE9AGV/Ae+ev25/AEBVm6C0ZOlcbq3/bUz38Z/HWNUmVFpSaz2si9BN++1+o98DOLq7M0eDRQoxaQBoxKKqTVRaInr4EG+0lk/9U4q/Vfmdj+m7EaszgATAtHbjY7xWSi4Gq/3nZxKReQi4DAGXIjLfdjuWSbljvdxFfgRV4nNQoiKB6QAAAABJRU5ErkJggg==",
    },
}
LOGO = {
    "dark": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAABxElEQVQ4jZ2TT2sTURTFf28ymtF0Bgm1htSkJpZqF5aoiwq6ECEK2o2hUHDpyk2/Qhd+BBeupdCVuBDciEVwU9FuihWiC9tSNBRiMROdzDgvzXUXJ3/GgudyFo97zuW9895TAPnCdFmEh0AJsPg3AmBDKZZ2t6uvVD4/Xe4oeQmoQ4z9EEPUrcSIk14Bcv3do9YIU1fncfe2OWiHwwYoQSYNoIQI/SzOVrhUWaI4WxnoRXjREMQS/hZKuFaywUgSasBIIvFlmSLS3dMRU/FgPse9ubM8+nCZIISx82WSzjht3eLT68folttzDpPIAK2F5TfHSV5ZpGlfAA2pzAypzAwAtc1V9nfe9waRyRaFPlgnxrm7UKGRXWTn3QrfNp7R9pu0fuwOJGkKA378xlfWPoYURhP8auzh1jZj77Ingyi0FkINnQOI0wxkEMVvzyUMAdMmTgNgiAjD6NWraA1O4Q7OxHWs9LmhOjV6KufHvf8zt59gT9zorreeL+DV3kYlQSKVcuaA08MGuF9eEHrfCYMmrXoV9/NTpO13+wrWVXosW1ai/uszYcjNhO/93Dpm2WsYTCKcBMxDjAGKddXh/n69tvoHlLPvCI2A1psAAAAASUVORK5CYII=",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADeklEQVRYhb2WT2wbRRTGfzO7jh07thNa1wkulG7qthQE4k9UQKgnoIrURlwioVT00GNVLvRAj5V64MYFCaTCBSFEOSA4UIRQkBCVEIcKtSDFpI2sJNSWnDo1TprEdjw7HBzbNanj3XXIN3rSW828730zO3+e4AFYlhWt2j1nNeJN4BAQZXtQBKYF+htTVj5Op9PFeoeoO4/tP/yGtvkC2L1NSdvhrq3FRHY+NdkQsJH8KmD+z8nrqNpajGbnU5PCsqxoRflmdmDm/8VCwKeSRjAcfxc4ucPJAUJKyaIRiT7yAZBwExk/8CKvn73M4WMTFLK3WLmX9SZBEJaitttd4ej4RcJ7koT3JDk6ftFbcgDNIdPWOuJkrBCgdc33h+Mo1fR1vcM9+qXTkceea14Jym61biDR0MlMKTg/8SimFKBBqVZzwtGWW9N++YIBybPJEGfGBnnhyT4+vTTClWsSn6EaM9fCJJZ8uSXufn6W1YKzjdnx4tEafMF+AHbvH+GpvuPMrwUbewAjyCtnPmuNsRXXvzpP5o+rDgRssYFW1xS//blEyTrOcHKWT9LnUNroPC0MEs+Mkbn5XWcBTvZvdvpXvs2co6KcJK8hd/vaFj+3CTGYsBydocjQESJDT4OQnBg/xWzpCABqvUTqh0stY1cWblH4+3dHQk1HMoGl7BRL2SmG9/by2mCMz+eeYFUFqa5XuHP9ijOShwnY6hQ8DDN3Vvko9TaYQQCqNrjlaBHgJbZc8WFuVBJ2/R7wLMBDtLJB2E2/GwWOTsEmAQqEavpdLMDW90A7VCtlhG/jQ/rxwlGH48foQZRXCo13wMaPGdzlXYDGfbufS7U8RgMHT3pgqTUjFIq6riiE0UPEGkXr2ur3JV7F378Pf/8woaERTP8A5ULaGVcs/rjrHyiMHg6+NUlPdF/bMZmfL3Bv6suOXFJrXdRa48bsapm5H9+hUlreVJzUrXfopc5c6IIEpt2uAMDawg3SX4+xNPfLpgJFKU1x5vuOHEIzLXbF9l4Qgve9iKjDF0oQiD+P4Y+ibUUpf5Py4lTHOA3viYEBKyrNym0g1o0I99A5octJWSiki0h7AnS1q+LOna0jOZXP55clwGIuO4nUo8DCDkw9h2R0MZf5CaBR4qytLKd7A77LGrMIhIE+ILBNSf9BcEPbfCipnF68m/ur3vEvCXkFDWXcO54AAAAASUVORK5CYII=",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEOklEQVRYhc2ZS2wbZRDHf9/njfNwnCYkThsnSprQN1VLCqEkUIRUBAoN4oDCowdEgYreuXJAvQMnhCq1SFRCSFRwSMXrwOPQlIYeoCSFqC1RmjhugoOteu04seMdDq3dOrYUb3ar9L+aw453//vfmW9mZ9eKYqj2zh0DlqUGlaIPaAFqShznBhYQwijOKy1npibGvwGkQMzdO22d2/coUSeBnnskaBWo30TL26GJ8dG8Jy+uY1s/6C+B2vURl4epFIPTk+M/kBPY1rl9D5Yavg/E5WAqS/VNT/89pgGFJSdAam+l/74wvyjrFKBUsH3HCwoZWu+QlYSyBgyFvOyUp3XXU3T1HCIZvcHYj5+SXoi7I1DUoAHS64QjuOsAB4+dAHWr3pq37uf7D191RyDSpxHV4mS5bO4ewBKFZYFlQVNHN7UPtLm0FFXQECzbTVgpkNvtVFdUkbUKf/d4q5HCfrtW+LTdM6q8msd3+/P7lpCPXs7chG2Be7f6eOyhOwLFKhYorgQvJ1CEck0hvDEQYPBgI7XVGkSwLMiuMDucq5lRzs12bKrklWcDPLe/np2dt5bsr5/1MjwR4FK6itkVae168gjpZLTAt7yUZPr3IZKxkK0Iqpa2LWUlpKZK83RPEx+8uxu/d4Gvw4cZiT1BYrmu7ItlUjf56aN+Fs1I2ed4/P6G98siXxbmZRvN+46Qylbz1cxrLGUrbWVMG1WYc1eIh/8qW2BZKc5hITbDWHQH6ayx5mo15ydtNSBPbV15EQRYTieJRCLQfIBlI4AIKLJYsnqtpcx/ufbzx9wYPWvrhtSmYNeam4JHK44fP8Yf6ijxzIa8f/iTfhJzV9ZKWwDbffBu+H0eGqpT1BuxwkbtYh80nDySYmaGkxe7qd+yucAvtzc3YDglWEp7igrGxQBiOGXLPUkKne6pNJwyiRQPCJKfl5zDVh8shWyJCcY9eWA4HT2ymVRRirWudG2kcVwkmcVEUQSN6kantHlop1N5KjZZNG7VtOxz7QXU1jxYypJzfxYNrI27DuP1tbgyD6rAxnZHi0VpDztfP4fXHyzwW5kk5tQ50okwWlewvHST+dHTZBKz9vidCgQIPHyUTX3vrXpcOhHm6hfPYGWSZXNrQRYEZ1vk0inMmZGiVK80oyaIr7XPDndSI4SdrmSxskx9+ybx67+sKjKTjNjhDnt8vg2Pgux1mGUku0T82hCL0at4fEF0dTOyogajl09zc/zz8jmVDKmmja0DiLI3RZYBXVGLt/5BPN46RCwy8etkEjZfmIRDClCNgbZhwNE3GtchjPw3H+rVgFiad0DMdfoWWMpMMfRbgGiA2FxoVJQeBMz1DhxgipKXorNTlwE8OW8qGf+nqrL+LEoeAdrWRZriAlnPi9H50IU7rhKHNTS1Pq+UDCL0Aa339G8ICCGcF63PxCKh71ZOav8D8glWg1hXWgEAAAAASUVORK5CYII=",
        "64": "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",
        "256": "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",
    },
    "light": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAAB2ElEQVQ4jZWRO2tUURSFv33uncyQhwQS0OCAhcHRwkIkYJHG3k7stcug4A/wLyiKItqIP8AilYhNCCOKoEhIhCEpgoUYQTOaTMb73GdbJJPJjVfBBas4+7H22vsA0OnGzSjJltNc41y9/YtprnGUZMudbtyk35yrevXe/oe5qu9046YbCl0TRMzgIHdimH+fsxMX432CyFDg5sJQ3KndQBHPP2Tcf5mSpsaVC5U/C4DQuYYzrGpmDOjRr2+IEo/PPFHiKeYPEKuGAPsGfEbSfsp2e5725m00r7P4MeXLplIbEq5erHJkWIouBjsBUuHT+DUetE/wbmsKUFbWlZX13fRsI+DcycE6ZiC9KDXnXEF144fSWnjFvddnuDw7wqWZGqPDQn0iKNR57w852MOx8YBo7DxZGjExKjTq4f7EgzCDsH+QwzAvaK6YL8/vCli5A4CRmqCZstXNS/N9B872fuEwp6cCNFNevO3RWo5Y+5yV1snP7SR2gVTLJty4843W0q/995NbR5k5XRscUS0Jc7W1ipOzZQJ3b07ybKHL0mqMCEwfrxTWybytykYnbtZCeSgiUibyN5iZ9dL8ugBsfO81w0DmAnENhNJ1Bp0kan41UX1cnxx79BvqtnKbW0m+KgAAAABJRU5ErkJggg==",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADvklEQVRYhb1XTWhcVRT+7n33zXvTyU+DrdMmtCEjaUHLiEKFgtqAunChElwI7hQXboSmFEE3WldiWiu4NS4UEVwECsXqoptCkFokNFUKNjpgbGaaiZl23vy8n3vvcTGZzCRm5r03afwuB+7j3XPu986555z7GNqwlHdO2jY/lRBGNmEaacZYCg8ARFT1AnXXl+qGG+jPDj/cf3XrAlYoOheqbnBPa6LdlGotKOWL5fNExDYIFIrOhUCqYLc3b0ogVZAvls8BAFvKOyeHhqyLyYQYfBDujgrXV6XVcv1lkbD4qaQpBkH/5/aAbRpDtmGcFpbg2bh7L/ylce5yAAA486KJ7GHeEwnL5FluCpEGAXFk+pKPXEEhV1CYvuTH0m0XQxhpwThS0TxAABoHt3hfgzS15j19P2Bw1scJ0YYqzLWetIZeF9I6ooXtB4/kLiWhf/0cUBIggDSB1Lpo6jkEIEA059tC1kGlm9C3vwb9M4/ilSms7n8dhspAaxsAEATA9UW5Se3QPo703vCDSQAEujEgAMRwrwYMApjPScxec1FzaeMMVF3gnS8qm9Q4B86+lsLzWTOUQXcPiCSw/zi+qhzFhFPA2cWPIEm0sdseSgE//OLhuRACDQ+EGAOAJ8dtzCy8BV9xALrr2iaeOmKE2gUA5lR9EiI8XrfvSNz6W0Jp4Mcr1zG/9igAwEoAU69sbpqPHBDIjokOllqQUiN81TrGRwTGRwTIyaH/5nf4vXQaFdUPwRgmT9hRzfwHggigOJWkbwyf5N5DORAANDTxePptIEJ0D7TDkyZINc4CqZ11sUYWxLShVaMKNubx9ZtYz4KuidiBQasOQPeg30ahex3oAJO3XO95vTcjAiL2gi0ysIc2mlHdU1grq557Ae9Fb3w40WpGinD5Wr3nftS9F3TAM1kL3//Uqv/nvy3hVs5HZriRVGMHTUw8kYwUA7ZWdkkY8a5UfkCYfH8ZSyuy45oP3ngIr070dbUjlQbXmqpx3WaaDB+/vQ+pBNsUinb5+bfwsGiCw5WmQi/BO5ax8M2HB3HiMbtxQWkTEOGF46lQGzJQK+zOijOb2mNNxorBFuRXJRYWPZSrCpwzHMtYODqaCNWr1LxZ9uey82x/0rhoCrF3JyTiIghkqVaXL/HMcP/Vuut9qUjLnVwu4wyplXQ9f2Z0ZGCOAY2f06XC/emkbb8pBBva1S+XquS6/syhA4PvMsba/lAB/LFcftoSbMrg/HGDszQY655HUUFUkUrdVZpuaIlPR0cG5pqv/gXddZtNLx/o3QAAAABJRU5ErkJggg==",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEiElEQVRYhc1ZTYgcRRT+qrq6e2d2Z2b/k51lfzDiQc0uiohR8GAgET14cwMeIqKn4CGgOShEBRNBPKnES0iC4K4eAgYPGgzk4KJGiGyIgSAs+zPO/mX/ZrIz0z1dVc/D/szOzv70bLduPniHeVX13tfvdb+qesOwAanUbLthW2eFMHps00gKwROMwd44LwwQwZVSZ1xPTUipbknHfa+zs2ViywXp6cxHc5nCmNKaNNH/Kkprms8URtPTmQ82JzeTvei4Mqc10V5KwfFy6ZnshYrILZPT9CBIwSnm0tOZ0wDAUqnZ9mi8drA+ZneH/Y4FwULWGc9nc4cEs6yziVqrG7TXlMpRX2d3Oq48I0zBe8FYIH43hhWu3dHYH2d49RkDsRoWnCFjME2jV1imaAti58awwqn+4toD3hxVOPd6OFXJEjwphMESFCB8124raF0ycHtMYWKe0NYQPIrC4AnBGNvF4xKAZQIFV0NrXTZa8ErjQcAYq+HLzqoQVQDd+2PtNxGBdLlUbXMb4URANaLn/oKauVnS6UqCRFSVze2EV5taNfwN9Oj3IC+3rNksgiGWLLEazG2RS0GPXAalr4MydwEA2StHMGIcBp8/AtIHy6YPDBZRX1v+DkYthqNPmGhr8B8TAsCySy7Zlth5tizAm/gF2V8/RIwv4tw/b+PqwotY9Bp8O4xHGPpPxtAU90fSLUoI+IkgAIgI7tIL+CE1gd7YEL6dOrYy4D+fmRzht78lXn7K8r3GR+hK2N/A8efS03C1AO2yeHY0V1d+xPLX7M9Zc4zhzVcO4Luf7ZVyAhhMQZGx49qmGMex5230dAnf/kAAy9x3ybJ2drC5AYUfB77C57eOYt5rXFP3v1uPA227tLkOxaKqtsxsgLeEOsyiScxAa70mYUJUkeFKmAlcdU7g7v3yYrVaZIOCqv1INkORLJB2Ki2HBH+FehuU9t91OlAoHJcjGDQfmxAML8cUPMWrB4ZyZVCrJfjfSbaAJSoJOjKcFKNUqHdvIGpXEpzPKIDM4OwI4EGPlB2tYuX8V5Kh4WJoR9ZghRrAo11mxXnw8vUlTM3L4BEEwOYWHTLN3W9LSgMvnUpjaq6cUKSG49nHarCv0YCUhFjUQN/hOuxr8P9dep4Cm1ssBCIIAF//lMVnAws7ztvfaODKJ0lEavwlzvMUOBG5gdgBeO1IHE8+Ym9+P1knk7MSv9/x745ADpeKMoEvNgz44mQrnns8siPJxjj3bVdJZLhUeuuGYRWoi3B8+c4+fHqiFQcfssBRSa7vcAw9D/u/hntKTbDx6eyleNQ+DhZCP2Udco7GSNrDUkGDM6Cj1URbSxUbFxGyOfciS6Vm241IZDBqmw9U+y3vemPFpfwh3tHRnFaevORJlQ+3J7B78aTKFx15vru7ZXItr6OTixdqa6w+IYzoXkZOSpXPF4r9Xcn6t7CxwzM2uXDaFOYbEVt0hdH8qQ6EgivHpKfOdyYTH69qK1iMj99LkmmdMTjvNThPMoPVc/w3f0NowIWmBU/pSdJqSLve+93dLZPr5/wLWvXE+XBtXm4AAAAASUVORK5CYII=",
        "64": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAABmJLR0QA/wD/AP+gvaeTAAAHdklEQVR4nO2bf2wcRxXHvzOzP+6H74fP+NqYJnbi1iklTSgqlQBRNRX9w20REWqo1AJFlaKQUvUPaElBpVLhj0aiEggESVuBkJpUiEokoq2CkEJFCZWC2pQQAiqxHdshTnO2z3ex73b3dmcef/guyrn3w77s7aUWH+lJp323M2/fzLyZN7PL0ITRs9mbBeffYBzDuhAhTee6LniYcxZtdm+QKEUFVyrLc5XnSlkkhT9IpfYNrk2dbHQfq6c4PZkbNDTsM3SxJREL9YZMrf6frzIIgO14yM/b0yVXvuu42DXUnxyr9d+azzR+Lve4JvgTPd2RtKmLthvcTpySxGyukHGV2rO+r/vHS/VVDniDSFt/PvfraEgf7klGU4Fa2kYIQDZXyBVs7/CZNYmvbWXMq+iqHDA+lXs5GQt9MR41Ix2xtM3kC04xP28fGuhLPli5xis/JqbmHouY2nA8akQWfbb6JBE1IhFT3Dt+Pvd45bkZygEvbPC31qS70h1omEAhAO9n5jNFhz491J8c4wBg6Hg+lQinr4JGarswAnqSkbSp4xcAwMfOZjfrgm82jQ93tF8Jhi5g6OKWkcnsJo1zvjMeC/VSp60KmFiXkXY9b6fGOIZNQwuk0nmbcOCvEn8bUwCA2zZwPPhZgVgo+CWWqesgsGFNEyIcRPXzNmHXr0qYnFWXro28L3H0PYm9DxuBO4ExQOM8ynWda0EEn/1HPUzMSBBRlUzMSOw/6nUkIOqGEFyARYKo79iIrKs8NiI7MikI8IgmNBEOosst2IstXk/XCYTGIxqI/B18VB7jjFdfJgKp2g9azzFth4iVw79/BtDFUYAxsPjgEkWDashfG1aCRgD8bAA1ewJgDDxW7QBS9YfAos4/G5YLXZ4M+Vbo7AnQzN8/eH1J9F8qncJfB6gSaOoIaOoIoEpVqtXvAFWCfPtpkD0Dsmcg33662gnN5qQOobVcPynQ/BgoexKYeRdq6ghgz1xSq/GDKE6+iXPmVszoW5CSG3FBrYOq4fNCUeGlPzsNq+uOcdw2KNCb8K/NCIDWcgsso/Ush3AqI/HPgosFWy129xo35C3Czw9bTauMmAzf3x7BHR/XWzC4BgSwbN6maNiHAlUJb+7/Hj4TfhUAcHj2Hjw3+SRKyrjysi8jYjL85tsx9MavvCcULHexP/qxrDyX1/DUv7+DrJtC1k3hRxNPwpF60+C3UinYCsdOe77YDAC+5cGWQ3Ckhr/kbgcAOFJrW3SzHP/K9c0BA2mBVJTj1PwmEBiglnFTC3AGfGK9f7tXGoh8WQoKBnz3vgj2/fYmuJK1bW7/6tYwrr9W+LN8JQKbzVkU8SMIlhmZcvH7YzbGM9XL24mz07hgJ2veY2oMW9Y37ozpJMcdmw187ib/gmrRcv13QD1eeX4PXhy9H3kv/gHdmpTAoadqO6edFCuzQFuRNmj0ZWxLvYQ9N+7GQHjsqloKt383VITABh/A7/44iRdHtpd7QPUD19snCALf0+F6vDr7ZeTdWG2lP3F4xVAgPaDMRTcBIlnHktU8BMo0GuurOwZUaLol1hm0oOonNOgBNXPEYCinw+2vnlSDXWHVuSj4/xgQWE0NYgCpzr1/1vqW2AoxjfotbZdUR2JAoOuAqFk/Q1yw6qwPAqD1PcEV0mXyunsEjkOYuyjRHQv4LRWCf1tizeTaFG+41fWvSTfQk+FKm7c/GyzzsQGjoQP+9E4xKFOqCM4B/XrD5njtrSJGp9ygzLlEYA7YeJ2OdFLU7QGWo/Dwsxm88sYCMrnggiLLZC0KmcFMBvsO5bD3UH5Z/+0Kc0RDHHZJYcEmrEsLPHBXAtu3doH5tGywHQ8sky0G5oALWYl7npiC67U+7ez4QgKP3pfwxR7b8cCDzMWuSQl880vxKzoY+eVrOVyY822IEFdKNT+U85GH7k7g1o1myw7wJOHE6cYHqctFKlXkkqgY5NzLGPDcY7345FCo5UKMxhPKskUpKnLPU/4ctK1AursEXth9Dbbd3nUpTV6uxMIcn7qxdeddLp6UkpMiqxPZqKEz/GDHR3DgmT7ceWsYDM27v+DAMzt6EAld+exNBJDCAhs7P/ezeDj0qK519m3x8zMe3nnPxj9OOxibKuFiQaFoKTAGpOIC1681cP/n4xha58/JkOt6mLecn7LRs9mbDV0ciXWFe30p+UPC/IKdsR33Tj64NnXSU3Tc8zp4OhEwnifhSXX8hv6eUxwAXBePFIr2NAUcDDshRMBC0ckwF4+gkgsM9SfHiNQPC5YzdxXY2FYpFO0cgfYMDCTPYOlnc2fOZQ+ETHNbyNRW5WdztuMVLcc5uOGjqa9UrlXNJ+N93Q9ZjnOwULTnVlNAKLd83iqVDk70dX/9cl3NvGr0v3PfEpztjobNtKYFljG3BSklLRRL01LRs4PXdf9kqb5uYvmfidwGTVN7NS5uCZl6rxDCtzS03RABUkrYjjvtefI4l3xXZcwvpekjjUxmN2kCO4nY3VyIsOBM54yFGcdV9fk8KRQUkSWV9JSkAhhe9zz1wg39Paca3fc/l2ek6IfxcswAAAAASUVORK5CYII=",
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
                 for key, label in (("system", "System"), ("light", "Light"), ("grey", "Grey"), ("dark", "Dark"))]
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
