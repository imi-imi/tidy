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
import tkinter as tk
import webbrowser
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

APP_VERSION = "1.2.1"   # keep in step with the VERSION file
REPO_URL = "https://github.com/imi-imi/tidy"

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
        # a lone file keeps its full name minus trailing version bits
        while len(toks) > 1 and VERSION_RE.match(toks[-1]):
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




# ---------------------------------------------------------------- rename logic
RULE_KEYS = ("pre", "suf", "find", "repl")


def apply_rename(stem, r):
    """r = dict(pre, suf, find, repl). Find/replace first, then add prefix/suffix."""
    if r.get("find"):
        stem = re.sub(re.escape(r["find"]), lambda _m: r.get("repl", ""), stem, flags=re.IGNORECASE)
    pre, suf = r.get("pre", ""), r.get("suf", "")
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


def rename_file(filename, r):
    stem, ext = os.path.splitext(filename)
    new = apply_rename(stem, r) or stem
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
# Two color schemes. The View switch (top right) picks one, or follows the Windows/Mac setting.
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
}
C = dict(PALETTES["dark"])  # the colors in use right now

# >>> generated by tools/make_images.py (rounded UI pieces and logos) - do not edit by hand
IMG = {
    "dark": {
        "card": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAIAAAADnC86AAABkklEQVR42u2YS1MbQQyE1S2t18AxlVP+/0/EsLtSKwcgLptHQjDry/Z1auYbaR4lNX78/GWvBMJ9cDrpBpi1fU6wbqlKVbW03pge5zOAGHYe4fRua2vrz1LNrI1wDoGhNFRmLnOfrnMCdvdh3LuHJEn2FXW3dbcB3I17j1imx6r6M84jNWK8uSOozP+K8t0dKJPgeHPnEedgMsb9bUtPm7TLCujulsb9LRlHMIDdOF4yyvej340jgGdwDDv36C8e6r9wJfeIYWdmBBju3bp8ht/OucIdID2CHr1Cnl8uOz08giRXox7ZJIErgAGSpK2u61DPf64NvIE38AbewBt4A18NrO+val9LEruFFQrb076wW5SuAJbEylTlamwAqqxMdiurAK7TOwHMqm7RzHKZqxLfX3GCrMpc5ufn1N3zNK3TO83T9NQ/8OV+5/R4AAng8jnvBgByejxIef6BVOb0cK8WIy4ZPcAItaaH+8p82wOpKj0cLmG+mAEwAFaqeZr/Yr48nfcyT5nzV+0mdSk/sJt+A33RA4uBlojCAAAAAElFTkSuQmCC",
        "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABOElEQVR42u2VS2/DIBCEd5cFE2zHfain/v//18SPOLCwPbhJpVaNXDfHzgmx8GmENAw+v7zCRYbtblc7V5Ex8LNKzjGeT6cxS/q8G+r9stqFdt89ucojIdwUGeOc9z6ogqR4ATUdADTtw757LCWXUmCFSimIEEIDgDHOgEigGuq2abuUIgAg4hrQciyl2LRdqFtQJWYOdSOSViK+4ERSqBtmJu9rIgZV2CZVIva+Jusq1QK/t3N1pVqsq8gw62Y7H57UMBPcSf+gf9BdQFkEN+fjEt0sQimel89kc0AQKcUzzfNYivwltKXIPI8kItM4MNsN0VVVZjuNg4gQIE5jP/QHa90yW4kAAGvd0B+msQdEE0ILADHOORfnvLnZH9fXJTKq0B/fpvG4bPJ1fJr6GOc1dZRFvtfRO8Xfnjta/kNYAAAAAElFTkSuQmCC",
        "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABJ0lEQVR42u2VS2oDQQxES1J3a2bsIwSyzP3vltjuj6Qs/CEYYpuxl65VI5qHJCgVfXx+4SxmSaUkTsSE/xUew8dozd0uxXR55ayqEzFHeETcALGwpqmkUuuh93oqggBAdV4220CYjdsUABFhNgKxbLaqMwAQGIFcdJqXPjoAIsIDOn7ro0/zkosiwCxcVMfoDwGucMAYvaiyMCcpTIJ749yYk0mSFBaRCAfRShBRhIsIs0isbue8exZhvEhv0Bv0EpCb0Wp/nC+Bm7GZEfEzpiViM+NhzcOeMa2HDWvs5q3WlPKKlgJIKbda3ZxB6K0e9ruc8tHKDzoeQE75sN/1VkFICACode/uqhOL3D3+RMQs4b77+T4d//iTIr1Xs/FIHLn58HYVR7/Sgau46uk46wAAAABJRU5ErkJggg==",
        "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABZ0lEQVR42u2VS2/bMBCEd/iSZD0sx46BuP//txUxUtmVakokRW4OTnMoWtUxcsyciMXgw/Cws9g+fqPf0iZrmgeTr7Q29G+F4P1k+74L3r0P5apsrq9m87jfH/JVLYQk4gWQUjovyqpqGHCTfQOV1ZqIHnaH7e4ppphSpP+LU4oE1PUGEKMdAMhiVa/b7XZ38H4EAOAGEF1tMYaqalMM02SFNlnT7kNwgKAPChAhuKbda5OJut4opZiZ7hIzK6XqeiOyokwp3vahv4ailGJWlEJrw8xE95IIzKy1EfRJ+gJ9gT4FFIIHsFxAy9sGIAQv3HgRQt67s8RMQkg3XsQwnOZ5xr1bC2Ce52E4ieBdfz5qnTGnj8dJWmf9+Ri8k2W1niYLiKpqU4rMfEu6q82Y/NQdz93xrWqJaLRDTLHIC6n01blcjFIq4vijez53z39eETdZawdiJkBKuXiOnP318+Xl+3jp34evE++od2Dm7TgAAAAASUVORK5CYII=",
        "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABTElEQVR42u2Vy27bMBBF7ww5UiXaEmp4WaDL/v+PpbUkSpGG5HThpgHycF0hy5wVQZAHmMXcS9++/8AT3ksTjuIr5wXvk5Nq2pY4pqTPf/+e2kN/CB07X0oxKzdEXuqqbpovYYrDPF2ul67/egZw7E59f84ll5Lxb6yUDKIQOgDbuhCBzdCG7tiddFsAENEdoj/PdFuO3akNnRnYeQmhV11BjP+FWHUNoXdeuGkPznszwy7MzHnftAcWqUvJ9w305owoJYvU7L2YGbDXBDIz74XxQXyKPkUfIkpJiQiwvQYjopSUVVdmt3dnYQZmp7ryMk85Jdq7tUSUU1rmiXPSGC8iNW7G63tJKVLHeMlJmQhzHMbhQarmmi93xhAAqZpxeJjjQATX9edr7uaS66p+6g+7OQ4752FlGH/G8dfLFpmny/Y431NHSdfXdfQbkuapAtBavbgAAAAASUVORK5CYII=",
        "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABe0lEQVR42u2VTW/bMAyGSUq2nCiOs9RN5hYYiv3/HzWsaDunQVbDkSPZCrlDuh6KfqRBj31OAkE8wHvQSzw7v4T/mGw0my+szZM0AxB4GRx671z7sFkFv3uaqrGdHl7loqouf04mU9Ia5DULAIBOUmvzaXGGCJ3bPorspACA5cWP79UVc2SO8C4izBERZ9/OkdC1DSKq0Tifl1V1ceV9h4iICEdwWBuGvpiVMcZd15IxWbms+uCJCD4IEfXBl8vKmIyK+ULrRIDhJARY66SYL8janPd8ZKIXM/Kerc0pNZkIA5woAkARTk1G8El8ib5EnyLqg0ek12vs/d+GSH3w5FxLikROFIkIKXKupWazinHAUzMiUIxDs1lRCH5d36UmY/5wkzBzarJ1fReCV3ZS7LoWCYtZud9HkaMq5bBmzGhVX6/rm8eqBQDXNsxxNM61TgDh7fJHIqU0M9/Xv+//3Dy/Ip3bbtsHEVFESiVveIbgm2ZT3/5qm79P03+iIK15esD86QAAAABJRU5ErkJggg==",
        "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABb0lEQVR42u2Uy26jQBBFbxXdDUY2GEOUKBpplvP/f+XRBPADN7iBqll4xqs8HCvLnFWpVDrSXdSlHz9/4T/OxcusSBapMQ5QvA5NUxh63x3aEM7XrblOeVHl6zKKjKioCN5ErYvjeLFc5ftdvW9fLtsoLyoAm+qxenie50lkxoeoisxElGUbEHp/IgKrIluXm/JpGDwAIsINXM6GwW/Kp2xdqoKtc3lRhnBmZnwSZg7hnBeldY6Xq8IYqyq4C1Uxxi5XBSeLVGa5LdCrGSGzJIuUrXWqAtxrAqmKtY7xRXyLvkVfIhrHQMRv19jH30bE4xh46D1HrPd6VMERD73n7thO00jE9z4tT9PYHVseQ9i3tXOxyKebRESci/dtPYbARDjs6qbeJkkKQG8LeTlLkrSpt4ddTYQoyysAvT/NMidJaowFAe/qiDmKjKo09e9d8+df+Wfr6jKdB9/7TlWZmdm845nGcOoOzcvWn47X7V/JxrLSlkwBygAAAABJRU5ErkJggg==",
        "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB0ElEQVR42t3VvWpTcRgG8Od5/+f0pE1CckgLVRvM0KEdMokGMmjp7gUo9Aa0XoYgIrjoBUhBL8DJwQ5+BK1jFgehkdDBWEmkafNxzv99HXRw0IbGTD4X8ON5lvdlaekCQJAwjRbXitWbuXI9LF6E4c8hkt7nfrvRaz4dHX4EBWaAsbS0AgJmi1e2S7XbQZTX1Jsf4++hm5PApaOjb+8fH+49AgmDy+aLMFvevLt8dVvHpskA5kGeAkETTUZkWFzfYFjq7+9SxM0v5EqXb527dmfY+06S4iYoAEhSYJoMBoXVWjocnhzs8fzaRuXGc/6cSsGZYgrSTFvPrktc3QoyOVN/ZgUAxdQHmVxc3ZJsua5pyimUXytF0zRbrksYV8wnmBYCxXwSxhWBefx7zAsgM4AgM1GAGdX5/yGdhaMCuhk4dJJ0W3QhbNpepnRh0m3JcbshQWDTQmYqQXDcbki3uZMO+xQ3TSlTikuH/W5zx80xgWm8vpkMBiQnX7XfFNU0KuS/vHpw9OmFy+bjk4MPDEuF1Zofq2lKYAJnauYpQVTIdd49+fr2PsW5+YU8iP7+Sz8az69cCjJ5wJ1+EhhELsqoH3ReP+y8uQcSZpzVO/oBk7nXb0hOQyUAAAAASUVORK5CYII=",
        "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB7ElEQVR42t3Uz2oTURgF8PN996aTyGRumUShtLbQQhtcWUsJivoWQl/A5C3cuBdBV30AKbh3IS6sLiRS606K4L9Iycq0IaEzmbn3fi78szJNjVl5HuDHOZtDC0trAIEI4mfi1fDSrdJcXZuLEPw5BNv7mnRag3ePs+57EEMEEFpYqoEAEXOlMbveUEHorROXYXRIzbBWbjg4frvd298GEQTKxOchqFy/U73acJn3eQpxIDoFgs99nhHpaPUG6ThpvyAmFZmKuXy7eq2Z9noEIlZjFABERAzxeZqUlzddOkw7b7gQr5iNZtZPmDSIcfYQM+msn5iNZiFe4XJtSwehePd3yi9LvNNBWK5tcWm+7q2lsXNGr/TWlubrrM2iuHySOr9LuVybRYY4/HvEMcBTgMBTUYAp1fn/IT8NxzNITcEhxbbXJlWATNpLPKmC7bU5OWyx1iIyoSPCWieHLe4f7NjhgFhNUko8sbLDQf9gR4UBQyRau5mnCf047zMrXmwQhd1XD04+PVMmvpB29knH5eVNl3nxjoAxnHgRT6yDKOzuPTp6fZ+YVWSqICTtXZdlxbl1XQwBdfolkA5UUBSXfms9PGrd+3n+0WwFIBAPO3vJl+feW9bnuGhGM7DHnwcfnnRf3j35+BTEEADyHarn1KTaJIWwAAAAAElFTkSuQmCC",
        "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB3klEQVR42u2VP2tTcRSG33NOcm1yE8GmCRKlRC2pDrZCYwcJuhVH0UVwcS71M7ipixTUT1B0FXWxim5BdCxaa4Niu6i1oYP0Nr1/fue4OIhoWq8ZfT7Aw/ueA+dQqXwAICIy073VY4eal4bqp/yhmoHwOwgWdFY67RcfW/e+fVoiYjMDjErlgyDArH72Sn1qxvN9F0OTGH+GM1nJIgqC9tM77fnbIIJB/OI+wMYv3jh+bjoJ2YUhVEHUQ2RJ4qKYxBtunM4MVNYWnxOL5PKFkamZsfPTm52AQCTS2wIARMQM1TAIq+ONMIg23r+U/UcaE5dvuW0jMJixe4gIlIRaGpn8svBETly4Wjl6MgkjEsHfQmTOeX7OJcbl0aaLHIiRDmIXufJokwuVmjol5rQeVqeFSo1NHf4ZU8fpS/0SDH3iv2g3IlP0Y/9MLP3YvvDm1xUWNtW0UfSHZH25JZ6kL2gqnqwvt3i1NRdtdVkEKUKpski01V1tzYlYrGbDk2fCICTQzlftJ4tq4pdyr+/f/LzwWPzi4MaHV5k9lepYIw5hLiFgB52qqSPJ+IMD7+bvLj26TpyRXL4IwtqbZ/F2XDo84RXyoEzv2XPWy+ayLuouPpx9++AaiGBG/XpH3wE1j+QKvrnAQgAAAABJRU5ErkJggg==",
        "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB30lEQVR42u2VvWqTcRTGn3NO8tok2GgSNJhgbKWkih2MQiK6qKs4OAi5gJLbcBZ06tIrqLgKRdCKTjboqFgbtSoWxLSloEnzfvzPcbBjm7ZpRp8L+PF8wDlULJUBIiIzPZovF6/czZytJjOnDYSdRLDuxveNz80frx///vmRiM0MMCqWJkGA2fjNxtiNhpdMuhAahdhdHItLHEG3u/Ji9svCLIhgkHTmBGDn79ybvDUd+eT8AOpA1AdkUeSCiDheqFyVI7n20itiltF05sz1xrnb03/WOgQikf4UACAiZqj6HT8/VfE74ebKGzlVrk3V77ueERjM2L+ICBT5enz8Uvv9AheqdS+ZUKcHo2y3xerUSyYK1TpnJ2oucHvH2d2XC1x2osapXEmd0gB2/nGY1WkqV2JTh0PL1DGIDw/CwIl26P0/aB8gUwxjfyaWYawv3Fn7xsKmOqgV3YastxbFE5gNGsrEk/XWIq8254LuFgtjAFOqLBx0t1abczISYzMUL1/zOz6BDnAGVFWjVDax9GTm17tnks6c3Pz6Vrxc/kIl9GHOEbAHTtVUSWKpzMin549aTx8Si4ymsyC0P7wMe+GxsYteKgGK9e+e4148EXNhb3l+Znn+AYhgRsN6R38BKcze5GYEv9AAAAAASUVORK5CYII=",
        "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABvElEQVR42u2VzWoTYRSG3/d8k8xkMhMjTckiGolgcVUXInQlWeoNSG5AdKs34BVUt4o3ELwGF3VXUFeFKt0EKiiFFNr81JnM933HRVeCtuZn6XMBD+f/cG29BRAk1JvaRtTpBY17JrkOxZ8h3OSbHX7MBn03OgAFqoBybf0aAECjjSfx7adSrqnN1c/wdyhlBqGfjc6+vs4O3gAEYOKkDmj1zot085kvMm/PoA7kBSL4wruMNJX2A5i0OPoAionjpHLrcbL5vJh8J0maSywASFIA7/LTqNX1+dgef2Lz5v1a9x0YAA4QzIcHDNSOdh5J2OlJWIfa+S0ABGolrIednpjGlrrsvGALQXWZaWxJkLbVFaAs6hF1RZC2BeqxPOpliaR+Dwwr4r/on0S6Co/KahpHETs+pCktPpbqaUp2fChuuEsTLZGg0kRuuCv5oO/zEzAAFgjKg4HPT/JB30SBhWrlxkOXn5KcZ2O8eluqNqd727Mf702cXLXHn2HSqNX1RabqCFxyJNUrPBmUqs3pl7dn+69AY+I4BVAc7bjZtNS4a8IrAKHuohaZUMqJumyy9/Ln/jbA8y+ymnf0C1TuxZKea3kMAAAAAElFTkSuQmCC",
        "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB1ElEQVR42u2UzWpTYRCG33e+c3KaJqSJ8YdiQkkVNDuRbrv0CnIBYrbi3jvwAkSX0RvIDQiu1F0pdiNCtAGDCqXlVE3CSc75ZlxoF4Jtzc/S5wIeZuZ9GdY2bgAECVMpXnf1lqvcZuEqDH+HsNFnH+/6QVeHH0CBGWCsbdwEAFjQaOeu3WOuZNnEdIrToeQYRDb9Pv34LOt3AAJwpcolAGHzYb55X9NEszHMgzxDBE3VJ6CLandMinr4BqQrrVWDxt1880E6/EKSdOdYAJCkAOon36L1bZ3+0PitSLERbraz8RElAAQzIJQgGx+Fm20pNsTVWxKVYdmMlt8uWCZR2dVbwsqW+eTXweaC5hNWtsQV6uZTUOb1iPnUFeoCUyyOqSyw1J+DYUn8F/2TyJbhMVlOcBTxowFdOH8tTelCPxqIxTt0KwssaHQrFu+IH3R1cgwGwBxDKRjo5NgPuqLDfrrfCVarptmMLjXNgtVqut/RYd+VKpc13jMpRuvbmiZmnsA5T9LUoGQQFq4kvedZ7ykorrR2EYAevtbpOLhwS6I1gDB/VkQuklwRPpm8f5L1Hp88/3IVICga7/qDV6aeLs9c6XQNbPQp+/oifffIH7w8aY/9BGHdyhJrBp9oAAAAAElFTkSuQmCC",
        "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAIklEQVR42mOUkVdnoAZgYqASGDVo1KBRg0YNGjVo1CDyAQBJJgCSrVIjLwAAAABJRU5ErkJggg==",
        "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABTElEQVR42u2Vy27bMBBF7ww5UiXaEmp4WaDL/v+PpbUkSpGG5HThpgHycF0hy5wVQZAHmMXcS9++/8AT3ksTjuIr5wXvk5Nq2pY4pqTPf/+e2kN/CB07X0oxKzdEXuqqbpovYYrDPF2ul67/egZw7E59f84ll5Lxb6yUDKIQOgDbuhCBzdCG7tiddFsAENEdoj/PdFuO3akNnRnYeQmhV11BjP+FWHUNoXdeuGkPznszwy7MzHnftAcWqUvJ9w305owoJYvU7L2YGbDXBDIz74XxQXyKPkUfIkpJiQiwvQYjopSUVVdmt3dnYQZmp7ryMk85Jdq7tUSUU1rmiXPSGC8iNW7G63tJKVLHeMlJmQhzHMbhQarmmi93xhAAqZpxeJjjQATX9edr7uaS66p+6g+7OQ4752FlGH/G8dfLFpmny/Y431NHSdfXdfQbkuapAtBavbgAAAAASUVORK5CYII=",
        "entry_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAA/0lEQVR42u2VzWoCQRCEq7p71lUEXyCQY97/0QRZdad/clgiucSsklPwO04z36Ggq/n2/oEFchg2po1C/EZlefR5vqJqeTGAQKnqZtyZWWbW1+wOojK2rVm7XqaIAChAqdpufxBRd19jAVBV7i6iu/1B1YASUoZxWxmVQRKrIbn8GsYtKdJaM7XKxCOWm6wyTa21JmZW9ZTl5qo0M6Hoylzu5EVRwR/xEr1E/1T0aHv81Cfi7qTg6b2tIsXdpffu4ZSnXFUU8fDeu1TlfDlT9NE+WdqDovPlXJUCMMKn0zEzzGxlXiTNLDOm0zHCARpQACJimk7rz1FGzvP12zmqTym2m438vw9oAAAAAElFTkSuQmCC",
        "entry_f": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB1ElEQVR42u2Vv2sTYRjHn+e5y3uXX1zMcBJzGqsxxaXBIS06FMS6SNFNJ0EoCP0LOujawVXnQsFJN7XoIDq4aaAQwaVEXRITrhLuoEkub+7exyHVSdvYZBH88F2/X3if9+H7oFOYRSRmRWYmU15JFK/ErBkGRPg9DIDAQ/9rr/7Gq22owBvZ8eTp88zKzM3bVx/oqdyg+V66NWAFB4Ak7LKRXwj3Wu7rtaD1AZHQKcyauYpz6/Gg8dF7dy/0PgMrAIYDkwBJz5zNLK4bzlzjye2gVcVCaf7EzWfcdzsv74AaYiwF48HDPaBY9tomxu1vT29opy7fT84sdl7d5aCDIg0cAfA4Qj0OYSDb2+kLKxwpSpSWB81q5NdRJEGFMD4qRJGM/PqgWU2UlklYjnRrrNQhY/nDF7JS0q0JyyEA/vmco7FvJwAEQJgIBECCKfE/6B8N4gm28VdHjRYStQl2ct9O0m8Iu4xER4lCQCJhl6XfoN7OlpGvaFaRZRdI/5up6Cy7mlU08pXezpYWD3eT564b+YV+/TmEfdRMQBpHo2I7tvRQKfj+dk1Lp1Jy91P20qo4flG2t6Nui8P+YQo4krp1Jrv0yHTm2i9Wh96XqZb/VM7RD8ASE5lAjRyFAAAAAElFTkSuQmCC",
        "pill": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABsUlEQVR42q2VW3PaMBCFz14s2QLCMGmf+v9/XicJ+CLbkrYPJmkgCSXQ86ad0af18Zldevz5C6diZu+Dq72ICqvBABAol5RzmuI4jn0p5eyWnp3DatOElUgF2KKlbjARVa28DyGvh77ru8P7ixJWD8dGiB52j6v1AwAr2fCJzMxKYZa6Cao6j9HOQEy83f3wdUhpBgAifCUiACVn5+qqclOMy7czQAA2253zTUozXUCc0Cil2flms90tBQasCes6rK6nvGfVYdWENWDMLE1Yl5y/RXljlZybsGYWdr5WVfvwO6+UlaKqztfsnLfL7v6rKwOc8yxV9RaWG5syk6piEcV9IJiJKN9LeWUx/pP4dptPLeec070sopwT53mm+0BElOeZp2kk4HbLzQiYppGnMaaUiG90nZhTStMYuZQ89C2L3BBLM2ORoW9LyQzQ0Lex71S/F3EzU61i3w19exwjAA4vT9M4XM9aKNM4HF6elsJxQhpsioOoOl/DDGZfZsKMmEU1xm7//Lu8Pvx3ZhswxmEZCyLVx0wQETMTSympa/ft/tkubJG+O8Sh+3wd5Uvr6A8levsugMe6VwAAAABJRU5ErkJggg==",
        "tab_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAIklEQVR42mMUFpVmoAZgYqASGDVo1KBRg0YNGjVo1CDyAQB1MABzHvFRGAAAAABJRU5ErkJggg==",
        "tab_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABeUlEQVR42u2VzW7bMBCEZ38kynIVpU3aS9//7QzUimNblHa5OSgxckhs2OmlQOdILD8MuZwlPfz8DQAgIADUqWlWrUrFIvhIxd18Ho+HKY/vN+pbQTDzt7vvKa2IKKJExIcgUdWqTqnN+fj89KeU8rrernsAqlX/41dKTSkeUXBWS0FdN3WzmqdcSgGIgSCW/v5RRc3mN7fnRQDMZhXt7x+JBQgG0HW9VOpuRBcR72BE7iaVdl0PgOs6paYt7ldRTqzinpq2rhOnZk1E+ORqLyuCiFKzZlWNKLjezslVRFFVFtW42c6rpxBVxl/Sf9A/CXIzuvk1nkJnxmZGxF+LCJsZ53EfEV+LSORxz9OU83hgkRuCEhEsksfDNGUGsNsNPpvIdaGLCBH12Xa7YekaRfFhuzE31WqpuQhZprO5DdtNFAdI2nUHoJSyHFC1ZpbzPWIWgMbx8LTduPtp+N8tBRGRx6PZBAKBiPmz72iax/3zcNjvIuI04F8A7rrMnN7bkewAAAAASUVORK5CYII=",
        "tab_s": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB7UlEQVR42u2VzW4SYRSGzw8zDAOMEEoDaWha02jDwivoxlS7rYmbbq03wSVwE3bdjQndtjZuegUusCbEkmICkRDGKTOFGb7vuKh/MUjKz9Jn/Z5n8ebkHMzl1wAAkUUUAKQ2n2bKL+O5x0ZmAwT+BiFym6PeJ7f+dnD1/s9BzOXXEElEx+x84XnVefgMibVSokKYBLJJzKKV9/ld56wyDrp347iyWhLR1uqT0os38UxxHPgiGpEAaaIIRN8FYnZy5LZbtdfDrx8QiQSE7Vxp/8hMF8OBB0hIsX9aAH4FwoFnpoul/SO2cwJCIFLcrcazhejWIzbg3hAb0a0XzxaKu1UQoeT6jrO1FwX+TJbfrsB3tvaS6zuUKR8gMYiG+RCNxJnyAVn5ba0UTillKoiklbLy22RkN0SFMK8IkESFRnaDQAQWR4RgSfwX3UeEuAQNIkX9JrK50GazGfWbNOxeErPMKxLRxDzsXpJbPxatFtpsrdz6MfnXF17j1LCTWkWzSrSKDDvpNU796wsCxPZ5ZdTvGAlnJpdWkZFwRv1O+7wCiISAKui1Tg7Dm7aZckC06PG07n8GzJQT3rRbJ4cq6CEgJ+w0Io39jvexFnuwaa08YsMCZBA1uZNYnE0Lib81zr7UXoXu1Y/jv6x39B05/Pyj42MlRQAAAABJRU5ErkJggg==",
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
    },
    "light": {
        "card": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAIAAAADnC86AAABQklEQVR42u2YzU4DMQyE/Zc03fL+j4mEoNuQxDYHqm3ZghDQzXLYOeUQ5YttjWQNPj6NcCMijIGFmRkJEX4uc1f1plqqmvntBZkjEVOSKIy/4l2/Q4JBKEUpTXNu5v4lOAgP+0B/Q86EiLsgQXg81dr08rPptIvyMMT7Uq8b8DDEXZQ5OAgNKcDCGlIIQhcwIR72EbrosD83lQAgpYDLdPjTkacUAICIMApDR0VhIqQYuFe1U9EQA5Nw13LPJmYmZuwPZkZ0d1hDBCtpA2/gDbyBN/AG3sD/AGxrbCDmTqorgFWdmmp/cFOlUrVzs92hVCUzL61r0aWpmRMA5Fy7LbnunnM928ncj6fSB3w8lXcfnX1cm425Lk0dc63N5lHEa2lmfvcoYjLuLIr4kIHUps8vdpfw5Xqo34cv09cytaXjpjcAIKhbJ27tLwAAAABJRU5ErkJggg==",
        "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABcUlEQVR42u2VzW7kIBCEuxtsjFk8ef933GjGDmBsoHKw4tX+JMrM5rLS1pGWPnVBqeDnW6Q3ldLyXte85600NCamnwWCsJheD6YzndJazhGfoJC2lOswDEyN0OgDsYBkXVdrlLP9caYBMPNtWUf/BMzeilYdixDhPQxaK7VSU72dbsv14gcA/HyLS8zWPZW8TM6CCADoN1c/3BETMTMTzSFp41O4+tFIqTXGbUvL5GzDAXmXco4ANGBydktLjFupVYe4u2/eWW4A3akGONs10iGuklJmqlorekhaK6aaUpZGTGjM/BiImQmtEQvud/SHFwCEvkj/Qf8k6OEo/hJLEcLfxBIAsQhBrDUgVUp9DFRKBSlrjbixCy9LSLvc71GYQ9rDy+LGTrRS49j31s8hCR+FRR/4xHkpzHNIvfXj2Gul+Ps1nFWb4+yd0Up9pmqXkM04xbeq1ccKFz+ENK9bJWlM5VPlv1Xm+eKHY0H+qu/oFYzW7ktvqNbJAAAAAElFTkSuQmCC",
        "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABT0lEQVR42u2Vy27bMBRE71zS0SsUHAfZ5P+/zYsaTl3RlESL5HQR1GkbpGgEbwr0LHmBAwwwGIKk/CBe0nCOfozTvBQWCORXKFRoU29cW/X3VXVnrydcRcfT+DLEuq4gRVjkD0ApOs9x11eP2/b1zZIEsD94W93Xd4tr1JoNVEX4kYalpJylaNZmf/DPT44kSB6+BrFdjt51DUVIUt6leksnEAEAER8mUzlJ4emh07ik42m8TN51TeGr5EPL9USykK5rLpM/nsa4JOy/fEvcuAbGGPk8OWc/0WLRwc+QbO0ai4hYayB58LOmQmEBsE4EQFhSof7co9WQVLkR/0X/pGh1FX+rpVqFYH0tSQrUKrR3NcWklNeJUsoU07tad9s2hHOYFv18RgXCtIRw3m3bmw0bSinXqY3j4LrKGvM3U+tDrNo+xfPb1N5k/HGr7+g7ppP6RQ9xoJgAAAAASUVORK5CYII=",
        "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABf0lEQVR42u2Vza7bIBBGZ4bBYIjr5P3fMYmTgI35mS7cple3bRpZ3VTqWSGBDnwwYvA8RfhOKS3luqS65rU1QYRPiAARdrqzRhmtmOk5xc9RmNdlbcYY1kCk4feQUoI8hWQ78n33TSQiiDjdF//ltOYzQWFN2JkXIhFprRCKceN0u4yDFRE8T/ERk/XHcL9Yo7fz/5Et9ZKyH05LuB6c4VJqnHNtV2v0O4rnZQGANTrcryll2zHHJTt/QMnvWz7qWJHyh7gsFOe11qwUwS6UolpznFcSgFYL/vzU74GIrRYBINkR6VfvSPCX+C/6J0W7S/FTWRICkOLdZSkipBgByPWdUrrWtk9Ua1NKu74jZ3UMj1LbjoiIUGqL4eGsJmbleu2H45IyIryp21YuKfvh6HrNrEhEDs6E28UPpzivW0Z8yZYozqsfTuF2OTgjIrxNjIMNcWqCDTjn0mp5+fmzUtykpjiNg902/tFFfN8Z3VIuJdc155ftCJlg9N3HdvQVw1TWZPagcYwAAAAASUVORK5CYII=",
        "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABVUlEQVR42u2VTW/bMAyGRerLkO2kQtNL//9v6w5ZkWZKVMsSyR7c5dBhWWbkMmDPUQIe6CUJCkRE/aTM7ceppFynUpgFQH1BRCFC5/0Y7Gbw3pnLFVxEr2/5kGbvHVFjaur3oDZam1LmOLrHh7AcGhEBgJd9st2IMKFqxiI4f0UkIswNgVmHl316fhpFBETk++Esps+ng3d2ef8fWVKXuYYhQjvvYm/K3F6P2bvaeXuL4lIspZR39pzeylzH3sO3/bGyBalao/p7iFjAWqx4TBPRSotSSmskqsc0IbEwNfi11bcBAEyNWFBuL8zVPqK6E/9F/6Ro9Sh+GUvUCKjN6rEUEdRGI+B27LS2RLxORMRa2+3YYdyEnE+NeEVEANWIcz7FTTDemcdtWL3Y+jEO7eydQRHZxb5OKQwxv89LRrjKkii/z2GIdUq72H+u2rssf7jXd/QBYzfpVJMCyS0AAAAASUVORK5CYII=",
        "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABcklEQVR42u2VUWvcMBCEtXsryee7coSYkP//60JwGhzf6aSVrMmDqVNC6jRuXwqdJ7FafQyrgaXvQzA/lEvVMiWdVDMA85GIyDnr3c7Jzgov9bfT5apj0Aqp1fyKYowBUKupkDHo5apvoPnNMEbfnpLmcXxRTWZVqmkcX5Jm356GMc50JqJzSMfTTf/4gFqJiIjWQXMPau0fH46nm3NIRCSlTNeYQ+wrzKeId7gKPPU9GTROOMTctIdSypcoC6uU0rSHELPEpFxg/kApxjplqaAp5w12FlM5ZyLilZ/+fQFg85f0H/RPgjZH8V0smQnW2s2xBGCtZYI03pF4Vd1sxzcNCnHb2BguIrLBFAARieHSNpZFdvvG3nYdk/kSCwCTue26fWNFdgzg2Prz8Nzd3RMzgE9xcw8xd3f35+H52HoAtGyRy1VTrtb6lFLOayOz1nnvc07e8mHv5qIs14e9c7ZqKcyGiFbWEbNhKt9a9/M6egVgNeM/5bSOjAAAAABJRU5ErkJggg==",
        "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABWElEQVR42u2VzU7DMBCEdx07TmNaEQjt+79cJdRCUf69djMcAqVCotCICxJzslbyp/HuaswA6F2Dj3Xv2y70g5zXz8XMiyx1uVkubGb1qf5xenrpXhoxJg0RX1GICECI6D1XTXN7k97f5lNdTXe2u3pMci/S1JWIp4sS8U1deZExybe7eqIzgP2hJeN2j48jwMz0MwFQzA+bDYW2LJz2Ep+rDuivokzNGoGn/Z4ZS2fVoeqyhTvGeBXlxDrGmC3coep03Q7EGkRXY6YHEvlh8Ig6HgkIM+ycTIUQmFldmPQVvgBFv6R/0J8EzV7FT2updELGmNlrCcAYoxPSS5fJqIPITC9ENstSFVWxyoe+TbSeYQpAovXQt8Uq1zbVd6t8drDdlyWF1qZaASgLJ31drjesFAHfWgNAACtVrjfS12Xh3qL2U/h770O41DJjUmttCHIe/vxb39Er/Rbua8P5aDQAAAAASUVORK5CYII=",
        "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABm0lEQVR42u3VMWtTcRQF8HPu/897UJDQSIbWQSioXbKICO3k0HbJ4lDcHNp+BUH8BH4K28HNySWL7eAsbgEHhYKDDTQ0baCJvtf3v8dBEARtTXyj5wP84B4u93I4mkgQYMSnL/76Hd5/rD4PKrnwu9B4sxXv3Y4P7+PWDXOBAAmenE0AkHjxpnr5FoVnqgp5iT+HljHmuZWPH2BnI0oAwOPhOBifvyq7vUY1OaE5HAIvgyAY5Bbnrnfao2ePsuSyGLi3X3Z7DRQD0uW8XAEgUE7SUQy6vcbefhkD7bCfdg+SF6fJIV1B/MKJyeHF6e5BOuyn0Lz79EN/Dv51KuXnlKQrXJNfhHDnyfk3KSVgBggQSJydV/FoCKicUfnRV1UeDWmE8M8hZKrBgQRDTfkP/QVE1qCQMKEGSaAtNmExm3ktCVnMFpuwleUIyzlrVzTA8pXlaJurIfgYjKSmr0ZgDD7eXA22tBC214Ll88EwlUUqGCyf314LSwvBqqSt9azTHiFvSUbTlX0Rokky5K1Oe7S1nlVJ9R3/ut7Rd4e82jMgBmHmAAAAAElFTkSuQmCC",
        "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABmUlEQVR42u3VL29UURAF8HPmXt592SwkhTaIFoEoIaSKVSSkqatYBKsQTXCIZiUCU9mvQCpwONQiqMCToFaRNASD6BrSFkG32/L+zEFhCLTs8iTnA/wyOZnMUJIEAUZ83K9evavf7xWfvxRy4Xeh8eb17N6d7NH9cPtGdIEACboLAInnb85evK3O6kuqvssL/Dm0jDHloXyyHvsPcgkAWFYejFsvx4Nhu5ocmbkcAs+DIBrcLbau9Trj7cft2mUxcGd3Mhi2URyQ7s7zFQAC3Uk6ioPBsL2zO4mB/DQqH25/c6d7JV1A/DoaZRbN9HrrSrh699mH/Zx+6lMqP6t3D5flZbBbT49PpboGZoAAgcTX4zKODgUVMyqAQFXF6JBGCP8cQqYGHEgwNJT/0F9AZAMKCRMakATa0jwtZjOvJSGL2dI8bXUlwZLN2pUZYGl1JdnGWgo6ASOp6asRGINONtaSLS/GfjdnmgsBU1mkQgDTXL+bLy9Gq2ptdlu9zhjZgmRmurAvQmaSDNlCrzPe7LaqWs0d/6be0Q/zwtgkYt3bdgAAAABJRU5ErkJggg==",
        "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABgUlEQVR42u3VwWpTURgE4Jk518SkZGPdFDTBtUipNPuAG+lWKHkIH8eHCAW3xY2QfYqliGtJFLrQVCXkxsR7/3FZEW3NbZbOA3wM/MM5vPiW2zAg4v1nvHqntx/48SJs408hee+OHt3304fx4C7CIECC0685CAKDEV++yX44i6J0ucLfw1RTlm6xePa46HdtAAY/fZmLfPEaw0ljNftOBAyTV0E2CEO11u1ee/H8CcJWEo9GGE4aZZ7TYfBqBYBJg3SUeT6cNI5GSKLGUw9OVMyXUeBa4jcuChTz5eBE46l1fCar7ijXUi6rRWnVj8+k03G4KGFUjOGiPB1Hdj4TvML6dS5LlavzmUQHbhw6ZPDmkEFhQ/kP/QPE6lv85fywvInDmdJOK5RqtKtO0Uq1nVZoryNmqfoqCWZpryMd7AZjSaUKpWhTibE82A11ttnfj2yrrgxrWbSVIduq9/ejs02V4cMueu1FajZNEb6Wo03YVGo2e+3FYRdleHOP/6a+o58CPulT+yXYyQAAAABJRU5ErkJggg==",
        "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABiUlEQVR42u3VsWpUURAG4P+fc+5d2SBpDBYpxFwfQIsEIdtvI0hqIexT5CF8iiVgHQSb7TcgSaEP4I1YpJDYBMni3nvO/CkshKCJe72l/wN8zDDDDCVJEGDEp6/+9qN/+Iwv35Ik/C4kHz2Izx7j5VN78tBcIECC7gJBYDrPb96r8egpKzf4cxhKi6G09Oo5J6MgAAJTdiNfv2tnddF8/0E4BJG3QRIIwcr798ZVe/CicMmC8XCeZnXhiwXlAm9XAIgUSLkvFrO6OJynYLSzC58e53S1zAl3Eje4nJCultPjfHbhdnTqbgN5Xkn5VZpnt8HRqceTulUiBKzs/MSglE/qNp5fEmrAbgxEKjfnlzTK8c+h3NSxpRv90dBT/kN/ARHqYfyQqY/BiWab67JQUuq6irJQbq7LdqqCMXTfSoIx7FSF7W2b+ZIWOhRFiRbMl3vbZlsbNtkNcW0QIlayKIWIuDaY7IatDbPs2h/FcdXacCgaoTs5SoREs+FwXLX7o5hd/R3/vt7RNUS27CK/BFz8AAAAAElFTkSuQmCC",
        "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABoElEQVR42u3VwWoTYRQF4HPuzHSapFpoSXGRootCF9KtoSsX3Zam4KZbkVYEn8GFb2GL+ARCU3wBl3HfhdCFpV1IQoKxZDrJZO5xIwhSWzvO0vMAH1z+/9zLwTCRIMEMn0+z9x8vPx2nX76O5cJVofHBvfjRw9knjyur9yN3kCDB/rcEAIk37e/vPlyOp5F8LM/w59AiWhyH2dPNyvPWXQkA2B2MAuPrt4N2p5qnPaMLkHgdRBFwWTBbbzWTV88WcpeFAQ+Ohu1O1bIe6S5erwCQ6CLplvXanerB0TAMaCdnk/3DkbL+1P1G4jdu6q6sv384OjmbBHdWXx6fhvD0VsqvKeGymvskQOPFReLyHCgA/cSGF1l43nWguCJQeXbepZHCP4eUqQQHEgwl5T/0FxCJMp4fVqgZV/TOGktmQUQU/E6ELIgaS2braxUwLjwgCTBeX6vYzsZcgBQWFugKKVgYIN3ZmLOV5Zm97RqjxdBu1ztSoRmjxb3t2sryjE1z7W7Nt5qJR3XJjLqRI2WUZB7VW81kd2t+mqu85V/WOfoBwYvmNtgwCUAAAAAASUVORK5CYII=",
        "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABnElEQVR42u3VMWtTYRQG4Pc93725gai0hhBQadEl4ODQVdLNoY5CU3DpXEoJOPkTnAQp4j9wSMHRxTH4BzoUpypFhxBqaWnlJjffeR10rK293tH3BzwczvnO+ShJggQz7H2evP1w+nH3bP9bLhfOC433btcfPmg8fXTt/t3MHSRI0F0ASLwafH/z7iQvUvlEXuDPoaW0rJ4WG09u9Hs3JQBgMfNgfP56NBjWYj4OdAckXgRRBkRZqLd63emLzXZ0WRK4vXM4GNasGJMexYsVABKjSLoV48Gwtr1zmATy05f88bOvLrnPLiXOKc0SI9+/vBOudzZ39wM99ysqv9sFd2u4T4JubZz8iPIIlIB+1YWj42lyMIqASisCFYuDEY0U/jmkTBU4kGCoKP+hv4BIVDF+mMQqxk9baAcLKVHyORGykC60gy0vNcDMWLo1ALPlpYatr8wH5LCkxK6QgiUB+frKvHUWs/7aHNJmYlfbO1KJGdJmf22us5jZLGprtdnrTj1tSRaoSzlSgZLM01avO91abc6iqjv+VX1HPwGKZN1jNdGpiwAAAABJRU5ErkJggg==",
        "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAIklEQVR42mP8//8/AzUAEwOVwKhBowaNGjRq0KhBowaRDwAZ0QMtMPMmpAAAAABJRU5ErkJggg==",
        "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABXElEQVR42u2VUW/bMAyESYamHdneEKxZ/v/P64ah2OwYFi3r9uDWDQY0aVM/7p4ESvh4kKAjA6AXTSn7nKPP7umyfilmNtPSdraTQmWtv67OY+rGBNIMfotCRAAyGKTdmM5jem2Qc2bm331sm/LHr3POeWlLb2tpIyLfv9VdH782JQAG0A8egj3+7HAL8Q+OiU7Hdhi8CcbTND/9GcGU0vx+yspS3THo8KWSIU77OtxBWW4gpXlfhyFOOsYk84cRlxqj55Q0g2b3O+yspiZ3ZhYg06cFZCFi2kAstJH+g94FwhYcCG/xcMwiwlSYXQmgm/+2MBMmrUoVNY/xbjtVaXmH7WJEVfaVPhwCv0Tfh4Lt4RD2laqKAGiCdX08HVsRAXATt5wRkdOx7frYBHuO2jX8Y8pW2Bh9cr8CKsyq0nzyUqWudCnqul1Xain7nITBzFfGkTCYUlvp5Tj6C9Wz18qtv/cLAAAAAElFTkSuQmCC",
        "entry_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABNUlEQVR42u3VP0/DMBAF8HsXO24aIooqMbHx/T8SGwNC/E9S17Fzj6Flq4DSjrzRw0++s30GSRERkTLbW5/GmPtxQxICORQKAXTtsm38qguu0t06dtCwSY+vW+9rsoAGHFb2Fkko4HKerq8WF8sgIk5Exji9DOYqbYPUfgH9TtlbximXwfRlMGBqmxq5zHf3z01YrLpQqdpXpT9GgdnsrU8xbW9v1nh4+phm1wapa89fK/u+ANOUxyR1VfS9j8ISwtHKrlkheGF576PmQqHJKaHlQiX5/Rn9pkCSKmfKP/QPnQXa3cuTXggJQL2D4LR9Qb2DXnaNwKWU//DiAKSUBe6ya3S9ajdxGGIxMz3GUsDMhlg2cVivWpAc4/Tcz2LlonG1d0eM2lhE3bqr2qY+2/DHub6jT7/Y1Y5a3btnAAAAAElFTkSuQmCC",
        "entry_f": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABvklEQVR42u2VP2hTURTGv3PeS15eSPDPEIcmlAhCrYtKQYRODg4dhA5dHQrt4qSDIF0LbrrbLeDUzdHBKWALoZtNwCGG2MEuRfKa9N737v0cSjtosTVmEfzxcZbD+TgXPs4Vkp5QwcHAb7y377azz1+PvPcCwVkQVNUb1cKje+HKw/yVsh6Pi/NUwce2fbphBja6W09v1Xyg+A3O41Nfd7q5ct68Xonu38x7AiS3Ora6bBbXk3Zv6Jwl03PlnG33hovrSXXZbHUsSTlI3IMX3+vXosazMMprMiIAAgLwl13kpAWgFIux/vGrrPvNfHh5Kbh6+3nrS+HNE1Yuh4MhwwAqF9KRRbGgd677t83IpUY3m2auns5M5ZIRwwAXJwyQjDgzlZurp5tNo719P1tzlDMeci4EKJitud6+VwHDQEQwHiIIAxFQSZD4G44dFBPiv9E/aSSCsdN4mkkRKCGZ49iZJJE5EqLTFd3tB0KMsZYAQuz2g+mK6tJ81OrmOntpKZbM/YFL5lCKpbOXtrq5pflIVxfigh6uNWisLxfFeTiP7KT+pNOW8ygXxVi/1mBBD1cX4smd2kkdf5nUd/QDuNhvFoR4XhgAAAAASUVORK5CYII=",
        "pill": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB5klEQVR42q2V3XKjMAyFzxE2YAeS9P3fcduUxAb8o14km+2mnUnb9Ay+YAYdS1j6zD+HgP+lVVPRsKRlSaVqyRlAY0wj7DrrO2sbUngTZW7ew5ziXIy1rW19b6lKAoAqlMyFca1TWl3f+N5+blRKPcZku804pKFvnO8Et6pADMtxlqz2cDwNzjbN5SueS6tVX47LZhj7Ju1Hd6nxsv6KuNbzMsW52NNx2g+dCAGIqgJ4nuIwjNuu7Een/wJBvnuuPxHYj27blWEYn6cIQFWF5CmsbrPrm+Rdpwrijgiowruub5Lb7E5hJSlV9TUsButudKrgXZuzF6GK3egM1tewVFUzz8k7P7rmstfXRQAYXRMXP89JQlytFe+6H/nAu85aCXGVNVcrigdkRddchSTPB/19t3MIoSQl54yHlXMW/JLEGPO4izFGVC89SH47/jLPoKpKayRVPpJOqmyNiHdtSjXE5WZC7x/ZGTtxSal610rf2xDDFAt+5DTFEmLoeytCbn2X0R6meJ6gL3YQicMUM9qt74QUVd34Np4Oc7EhLpfuvJcKiRCXudh4Omx8q6qGJICn0b0cJ8W45ngXbHwHtqfRASDJK/yvqDW8i9qS1ablM9R+hL81Yhr9CP+Ua07pI/z5W9fRG88aPMN9IXlDAAAAAElFTkSuQmCC",
        "tab_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAIklEQVR42mN89/EbAzUAEwOVwKhBowaNGjRq0KhBowaRDwAISgMFNTbE3wAAAABJRU5ErkJggg==",
        "tab_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABf0lEQVR42u2VUW/bMAyEjydK9RAXiP//PxywekPtzZEocg8Oum5LgzbZ4+75+ImiSFGevn0HEBEiAsBDItC9t9YjAr9LRHJOiUkElHgdyBeHe1SL7mDKAf5N2cMCZMrdUS3czxQA8uXrKiLWPZCGYZjneee+OC6wIgBM07Rtm6BrYkQQgAesIyWd55kkybco+xm7Z57nlNQ6PACAInLa2mE8LMszSbxbJJfl+TAeTlsTEfn8tAR0235cyeKKImIYPgmMZq6quEOqauZ091rrPaBaq7szIK3V2+611761GpDL/XJDpYh/pP+gd4Bufvg/B1AQOZebmyAici6CIMlSyj3plFJIUpVmdg/IzFRJTbR6Ok5Hd/8owt2P09HqSRMZEQ9DXpd1HB8/xHL3cXxcl/VhyOcRoUATerdpmtzd3a/UPiJ2zzRNvZsmUABA9i0CwD3MIULVXFttb/wtuZSSi1mLcCXIc/for/GlFMID3pvAReTiOhK495YIirxeRz8BMmv1ph/HqFsAAAAASUVORK5CYII=",
        "tab_s": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABsklEQVR42u2VPWtTcRTGn+f870tsEuJNxSWFTqEU3RxKxE/gVpzqIv0MQnHp1EWEfAgXO7n6CcTSwVFKuVOgWWrT9FITk/tyjoOCCo30XjL628+Pw8N54WUyBVCoOSGATyf24TPiYT44z8wMf0Ny/b7f7XhPH+HxJv8s5GUyVYMQF4m+fq8fT0DxrMhMU9wEJaDzTfMnm3j1TO615Gc5v44nTvhlUOy9tfG0pumYgJFmvFlEo5kBEkTRyuzNCz5Yd4UaL64mV9/wvJ8l0wDFtZrgdggVrtlaSd+99O82IEIeHM6Seb2UBYCaoLhO5vWDw5mQcnyaH8U+5uNSlt+u+fgo9o9Pc1d/uDcYhUC6KJR/QwHdne+zzIuHappCUQ1TgGk8VO9sZEAKsKIIRJGejSiAYQmUD3jhNPwX3UbEZXgoa6ukC1h1CAijC9ZWKd2OUAJK5U5ACbodke2eM80qrwgUptl2z8nWhtfrZggjYWmZUBFGvW62teGJmu3v1FrhBK5ZyvXrsIWT/Z2amokZ2k32d127kdOPCBUouTB70gRKKP2o3cj7u67dpNkSj/+y3tEPlb3yLDhasrQAAAAASUVORK5CYII=",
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
        "64": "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",
        "256": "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",
    },
}
# <<< generated


def pick_font():
    fams = set(tkfont.families())
    for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Inter", "Ubuntu", "DejaVu Sans"):
        if f in fams:
            return f
    return "TkDefaultFont"


def draw_offscreen(root):
    """Windows only: draw the whole window off-screen first, then show it in one go.
    Without this, Windows paints each part of a page separately when you switch tabs,
    so the page seems to load in piece by piece."""
    if os.name != "nt":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        root.update_idletasks()  # make sure the real window exists
        hwnd = user32.GetParent(root.winfo_id())  # Tk's outer window
        GWL_EXSTYLE, WS_EX_COMPOSITED = -20, 0x02000000
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_COMPOSITED)
    except Exception:
        pass  # only a visual nicety: never stop the app over it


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
        s.element_create(name, "image", im[normal], *[(st, im[k]) for st, k in states],
                         border=border, padding=padding, sticky="nsew")

    def button_layout(elem):
        return [(elem, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})]

    el("Round.card", "card", border=12)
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
        img.configure(data=LOGO[mode][k])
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

    # buttons (the rounded image draws the shape; background = whatever is behind the button)
    for style, behind, fg, font, pad in (
            ("TButton", C["bg"], C["text"], (F, 10), (14, 7)),
            ("Accent.TButton", C["bg"], C["on_accent"], (F, 10, "bold"), (20, 8)),
            ("Card.TButton", C["card"], C["text"], (F, 10), (14, 7)),
            ("CardAccent.TButton", C["card"], C["on_accent"], (F, 10, "bold"), (20, 8)),
            ("Ghost.TButton", C["card"], C["muted"], (F, 10), (10, 5)),
            ("Tab.TButton", C["bg"], C["muted"], (F, 10, "bold"), (20, 7)),
            ("Seg.TButton", C["bg"], C["muted"], (F, 9, "bold"), (12, 5))):
        s.configure(style, background=behind, foreground=fg, font=font, padding=pad,
                    borderwidth=0, focusthickness=0, relief="flat")
        s.map(style, background=[("active", behind), ("pressed", behind)])
    s.map("TButton", background=[("active", C["bg"]), ("pressed", C["bg"])], foreground=[("disabled", C["muted"])])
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
    s.configure("Vertical.TScrollbar", background=C["field"], troughcolor=C["card"], bordercolor=C["card"],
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


class RuleBox:
    """Add prefix / Add suffix / Find & replace fields, inside a card."""

    def __init__(self, parent, title, on_change, hint=None):
        body = card(parent, title, hint)
        self.vars = {k: tk.StringVar() for k in RULE_KEYS}
        rows = [(("Add prefix", "pre"), ("Add suffix", "suf")),
                (("Find", "find"), ("Replace with", "repl"))]
        for r, pair in enumerate(rows):
            for c, (label, key) in enumerate(pair):
                ttk.Label(body, text=label, style="Card.TLabel").grid(row=r, column=c * 2, sticky="w",
                                                                    padx=(0 if c == 0 else 18, 8), pady=4)
                ttk.Entry(body, textvariable=self.vars[key], width=26).grid(row=r, column=c * 2 + 1, sticky="we", pady=4)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(3, weight=1)
        ttk.Button(body, text="Clear", width=6, style="Ghost.TButton", command=self.clear).grid(row=0, column=4, padx=(12, 0))
        for v in self.vars.values():
            v.trace_add("write", lambda *_: on_change())

    def get(self):
        return {k: v.get() for k, v in self.vars.items()}

    def clear(self):
        for v in self.vars.values():
            v.set("")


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
        paths = []
        if self.recursive.get():
            for root, dirs, names in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                paths += [os.path.join(root, n) for n in names]
        else:
            paths = [os.path.join(folder, n) for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n))]
        paths = sorted(p for p in paths
                       if not os.path.basename(p).startswith(".") and os.path.basename(p).lower() not in JUNK)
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
        self.rules = RuleBox(self, "Rename", self.schedule_refresh, hint="Suffixes go before the extension:  Barrel + _LOD0 = Barrel_LOD0.fbx.  Characters Windows doesn't allow become _")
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
            new = rename_file(old, r)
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
            new = safe_folder_name(apply_rename(old, r) or old)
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
        self.strip_var = tk.StringVar(value="SM_, SK_, T_, M_, MI_")
        ttk.Entry(g, textvariable=self.strip_var).grid(row=2, column=1, sticky="we", pady=3)
        ttk.Radiobutton(g, text="Prefixes I choose", variable=self.mode, value="prefix",
                        command=self.refresh).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(g, text="Prefixes", style="Card.TLabel").grid(row=4, column=0, sticky="w", padx=(26, 8), pady=2)
        self.prefix_list_var = tk.StringVar()
        ttk.Entry(g, textvariable=self.prefix_list_var).grid(row=4, column=1, sticky="we", pady=3)
        g.columnconfigure(1, weight=1)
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
                new = rename_file(old, frules) if frules else old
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
        draw_offscreen(self)
        self.undo_log = []  # (src, dst, was_copy)

        head = ttk.Frame(self, padding=(22, 16, 22, 6))
        head.pack(fill="x")
        ttk.Label(head, image=self.logo_imgs["40"]).pack(side="left", padx=(0, 10))
        ttk.Label(head, text="tidy", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="Rename files and folders, or sort files into folders",
                  style="Sub.TLabel").pack(side="left", padx=14, pady=(6, 0))

        # View switch: System / Light / Dark (remembered between runs)
        self.view_btns = {}
        for key, label in (("dark", "Dark"), ("light", "Light"), ("system", "System")):
            b = ttk.Button(head, text=label, style="Seg.TButton", takefocus=False, width=7,
                           command=lambda k=key: self.set_view(k))
            b.pack(side="right", padx=(4, 0))
            self.view_btns[key] = b
        ttk.Label(head, text="View", style="Muted.TLabel").pack(side="right", padx=(0, 6))
        ttk.Button(head, text="About", style="Seg.TButton", takefocus=False, width=7,
                   command=lambda: AboutDialog(self)).pack(side="right", padx=(0, 18))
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
        # re-check files whenever you come back to the window (e.g. after renaming in Explorer)
        self.bind("<Activate>", self.on_activate)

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
        for k, b in self.view_btns.items():
            b.state(["selected"] if k == self.view else ["!selected"])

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
