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
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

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


def rename_file(filename, r):
    stem, ext = os.path.splitext(filename)
    return (apply_rename(stem, r) or stem) + ext


def safe_folder_name(name):
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .") or "Folder"


def unique_path(path):
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{stem} ({i}){ext}"):
        i += 1
    return f"{stem} ({i}){ext}"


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
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAABZ0lEQVQ4jZ2Ty0pCYRSFv/948JaWFAaBHbCcFBRWEI6ahAS9QeFIaNojOOgNmvQGjYMoKLoMM4hCCLoMuuCgIJEiE0/Hy25QJzTyJC3Yk31Ze+3F/ysAIzqSFGEFiANenGECOaXI5O8u95RhjCQbSnYBZXeEgi5eSvU/eBBN1Jwr0N27Dgza2fGYn+XFKGf3fjRPN27/Z+geH1blrZlACRLTgTgiAHjcGonZecam+1gYTvFcC7eszG2vcr6z1pya0AX5vtm06mwc5HnyzFCuXREyAqA0CrenNBo1Hq+PEaSZwKsGIrGWjI3RIT+TS1u8VnvYzEy1NUK35f/ExU0Zo9zzZdfvPQC6OBStqj3vRED74rtN4NDjqKDaiQKn++wT/u1B1epAgSBmu/dfvDlE6paTB6YK90eyAom2KxygIOvydgXyCKnmz9QhRDRJuyrl0q3PGzxCI4YQBvQ/Bk0UJ6pBulh42P8AOfOOCimDqyQAAAAASUVORK5CYII=",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAAC70lEQVRYhdWVX2hTVxzHP+fmpqb+aaztCi2tsmitEzro6DrxQXyQQfcwFBGGG/PZgoivCntzr0P6IPo6BttTX/YXOhBB1Bf/IOJGt4ghiUuTmKYx5ia59/x8iLeLupssx1DwCwfOuef35/v7d66iCbFYLOrqnjlBHQYmgCjdQRH4UyELtlW7GI/Hi/6F8jdj7+75WDTfAYNdchqErBZ1PJ14sLhG4IXznwA7SEspEOkaCVeLmk0nHiyqWCwWrXnhv9pFfmCqj6u3V7vGAFiOhL1xq+r2zIkwKNKI8L9WyILTnw1jKRUoY7CGnFropA36SBBFpSA2EmHu2Agzezczf26ab6+EeJRVQSoA1Ktlcon7iOe2lBPFEVvBRFBpRwY3sG8yyv6P9gDLTE9tx9t5iCXnfVbcgZbGsw9v8+s3XyC6BQlhwtYifUH3yWWHn+8N0Js7z+nes1xKncPRG1s69rFt+xRbh3fzJHm/ldjWwK73UcolyBccfus9Srn+/5wDOE/zlLKP2sqpkdHxtsO1adsouz78BAk3kjW0pUrf5AnsSONcr6zy9/Xv1+TrlRKJWz9SLqTaExge3dXRdIdtxfmTO6juPMXd+qcAlAspfvn6YCdm1mB1qlB3hQs/PObaPx/geeB5oD0j3wDYJs9bKuPwngeebpw9LcbPpG36uvrR+3tTO7apqm4i0CiBYQZMqXvSVAIx9o8tXcqAqR3zDLzSA8YZMNX0dBMBjXkPmHav1v/2gNZvMgWG8/t6CUx7wBCeBvelEpjBeAo83fwSvsVT0PHPyIezmloj4RSTpmYIbdzUdwaIdKr4LHOPDf27qa4mSV/9CreS69y7oqAGh8ZuAjOda785FNywRGShUcD1XxpZUP39sahl15aAd9Y3fskoqY5bhUK8iKWPg7jrGH0di89zuVzJAshn0otYMgssr0PoGSxm85nU7wAh/2ulXIr3RsKXBbsIbAE2m0xHAFZQ3BHNvEXty3w284d/8Ry5C77fy13hNwAAAABJRU5ErkJggg==",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAADlElEQVRYhc2ZTUxcVRiGn3PuFRAGAoLUdgbo0B8mVhutrRESo9FVGxJSddy4aeJPl4079ya6060munMlurBqjL8bLUKtpklppaVFhbEMKTAj40AznXs+FwNTpnNbLt4zoe/kLObLl3fe+/28J7mjqIbqjicGjVFJpRgAtgONPnk2sIxwFcWI0jI8PTXxJSAVYtZ/icX79itRHwCHaiRoA6jTouWV1NTEuXKkLK5n72HQHwORrRFXRk4pkjN/TnzNmsBYvG8/Rp0KKq6hTnO9YGor0qiBmZnfxzWgMPI+SKTU/jufthaHpw40b5gX8jSLMh8CSu/oTgyKqCdEIMg5mIhw6MFIoNxQBx6P9uw5ohXyYtC6NzZojj/XyQvPtNO9rb6WLS5BVFJFu/deBnbdKW9fbyPHBjs53N9Ga7MDQNG4XMjG+TH9KOMLu5BKQ6iCEiEze4lfT77Dyj/XgiqcVNGuvjzIhj7naMWJN9/m1Ye/o8lZ4uTCMX7LPckNqQv4YyXMXTnDN+++FDQ97womkAl7OKQjQ3y72EK84SI/Z5/dlLA1dOw8ANpBTDFIepMblFhMkfnpC1zqfYiicTH/02UW/hoPKg4AtaNrjwTIAyByX4xHht5gZ892MoXWcvye+jrqI9sqcq/n5ikWVtZFhOzVi5z97C3ymb83ITC2O7BAPzTdqznx2tNc7nqvYlFGP3qdmbNfhKEGQIe11H29TSSiN2h2FvEM5WPEjmUHnsHbYex8jqVPW0gcbQ9dLT+4SKgOA7C0UqraesjalRASbniKko5bt3r1ugoN1waNINUVLE9ROLg2HlM8MF51zAZ36CVhVUd1Be3AFQtUxmcGSzZjo8U24CPQVgntzKD42Yy1GbSwxSI+NmNpi210wvhU0FjzQQtuLyLVNmPrJgnNUHubsYDbbPHd02LjU0HD3dXiqi22QWxLYOHfuSqBhVzaBjVakGUh3Cc/e5rsHz/geeB5kJ36nnz6l5CsgiB51dHZNQnsDv2oStP4wEEAltNnVocwNCZdBSOChBcoHsuzYzZE3aRU8pMWZYatslqENuoTBaj2+2OngP6tFlQBYWxhPtWvATGa4yC5Gr/z28zJiatfBkQDZOZS50TpJJDb6sIBOVHy/GJ6+jyAsxZdyS9daahv/RwljwGxLZGmGMVzhhbnU6M3Qz5pbR3RI0pJEmEAiNb0bwhIIYyI1sOZa6mvbr2E/gMFlmiz0LdV0AAAAABJRU5ErkJggg==",
        "64": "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",
        "256": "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",
    },
    "light": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAABeklEQVQ4jY2QMW4TQRiFv5kde0EiTgFCCKEgUSQIFDgAQqLhEDRUFPgIFJzDuQIlJWUOQLNKEUoUKSAlsSPZaGd2Z/6fAq+zgV2bJ71i5v3/m/cGgOncj8tQF1VMPibRdaxi8mWoi+ncj2mWY0qSRLRh9DNtn7sYU5Lp3I/NoqyKG0O3zxI6PWJx/InF7gc0u9lc4zK4OzK04UMsnDN2V3V5kwKHX0+Q72dMDk/5Wd+/tvDu1YC3LwdXptbuOUVzbRzskFuPXvP59AkP7424OImoWp7tWLIMnu8YVrOAorkpfa02s/wNvTzmzSRnFm/z5ePoHx1AkuBUoWV6he3HXJSXgHTr/Nlzil6L1Uas03KwW1d0TQIgRVm91J9A+xOkakMC3ZBAVhXWJQB6dFJcGvToCjgVghrNuwZePM0ZOtNfQQjmfOaLwcDud05sQBWlsLUyEVFt/uJ/KaIaYjowAD/Of41dZt5nxu5h6KzTKh6SyreQ0sGDO1uT305BPfibOJdjAAAAAElFTkSuQmCC",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADM0lEQVRYhb1Xz4sURxT+qrp6umdn193eQ2ZmFxUNCknIBhJyk3jykkPwFgRBUFBPoh5iLvkLkqgQyCGygRxy8SZ4DYKJEEQDa5RAyIKwi727o+46Y+/2TFW9l8Psj46xe3fK2f2agmq63nvf+16/6mqBDGbi1uEwlOdLypso+V5VCFFBH8DMSVvb+Y6xU6mmq3veGrr96gIx12hdSVK9RMS8nSNZ1otxo/ktM4t1AnON1hVtrC42pr6R0MbquNH8BgDETNw6HEXBjXJJDRfJSPFvkPVD/agIACDt2MWnzZXPZCmQ58u+GgYDuYMszKPvAbL5a3ocoe9FoeddVIGSE5zLk0HNxzB/XQM37iG+9RUa9VPolPcVZjfgAwfqEkoWqxD4ckL5SlWRw4CTGHb+Lman/8S4BJ7NPMTNh7/jfiKwYOqFzt8bl/juRFBIwlNeVSynmn3l5S76e45w7toCftj3OU4/vo7EDhanlcHkmTIO1vIZaGOhGN0rD/URQAVD+GnhLF7qymoRN0dUERiLUOibwRDJSqdQAQCIlwi3HiRotgMAwCDF+Pn+KFppt5UHQ4GjH/vr6yshcOR9hdpI8UuwqsDmOdVGJI59MtS9IQ36YxJPo3dxffZTAMCAL3HmSOk1GRaDAShshUEWwod85yx+/aUCplVD4t58ZBhsSYH/YWAMll6ALHXjk3N8qI1pj8aEdQWY3HxgrQTsYEuWNhSwwskHeF0BB1vmDQWconeh2FEBtgy2vDF38fFGChCBiFbnYtP1eeh2gQt7yihAjgp0u8CpEUEZBYiEYxew4z6wljVlFHAK77ITZglkSrCzO+FrSrDzCrzShm+gQPF5IA/VUQ+zCxoAUBstOflgMCQRJy7nyi+PR/jwQICPDga4dDxyOpsSoyXmny//E5bU2z3T7wNWUj0tjbEP+nTS7nkYoinZNriqtVna6ei6Yxat5sty/9jQ7ZW0/aNlMmsv5HZfhqxJ253JveO77gh0P6diZu7F1+UwPKmUiLaz7trYxTTtTO6uDX8hhOD/fMamnzQPBUpc8KT8wJOiCiG2/hNQBOaXxtp5SzxFBpf3ju+6s/boX6WRGiL64WNQAAAAAElFTkSuQmCC",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAD3ElEQVRYhdVZQW8bRRT+ZnbsteOGWBA34FDXgEhvDghUqUL0gEDiwA1UxAkJRMWJM6JSUSXaHwA9loJUwQ0hcUIgcYByQi2tgKLAgTiu4zhO69ip7V3vzHscEidp7DhrdtqIT3oHj968/fS+997srAV2oFRamXbc+DmlnIIbc7JKyQkh4O70swFm+FpTww/Motbmuvb8D3K5zOKuG8rVxplbjU7REDEx31czRHy70ZkvVxsfDia33PzM83WLiHk/reMFrfJy82Jf5tbJEYeyoB3O7z9ax+u2ytXGaQAQpdLK9NgDqcvpcTcfqm78VXDtF8hHXxqx4kZDvekttJutY1LE4+cmUvE8GAhjXLsCql0N5RvF0gfcnHTdszKm5CyECLdPdxDMfQrzz9egOzfvKUcIgVjMmRX1plcdT8UPDpW1/ifM319A3/wOorsKANAcxw16Dj8Hr+IPcxwMMVQyIYDHJyVOvqDw0IHhvj2stfyqWGv5XsKN7T3n2ODjSz/ihHMKaaeOT5bfx/fNV+BxMtTDeijkHJx/M9xY9fzAU0KIUN6aHHw1fxSd9LsoJK/im/prPeYjEfytqKGNC+Xs7SuESKhtqg+FcoAnpySurBxFYBSYRiPWw8y0A+WE3csQay2f3bgK5V5ZJZz/1sPt5SpumanN9UAb1NburqsHUxKJ+NZvAeCJRwTee9nFw2kZ6nl+V49GcCB0G3M/XcLbP7wB5i2SZ04k8WIhQtwNgjLqOKD6DYx7vyMjl8DEW8ZsZdyokCW4K8Tks5ibegxLvuoPFCFub7+yEacrx0HUumuNNjIYFdGKpAdGf1fbYLclcbRozOs1t3MtalwwoCKWYI/NgAxGl5itSYwBEluCsqAwiPoJEllR2FaTDJbYBqzUIA2QmOyMQShY6TYCEfWtRY/LdiTmAXPQksJ2TpLdBrWdk8RGEe7WJDbOYitNMiCDZIff/+AsttLEAyReP5+jxgVC30mGITMh+8bMwbS0MgklM/sRo+DpIwk8X0huvk0fn03iqZlE1LBgsCeWVlrVZCI29OIeBsTAr39564RnEpDh7uZD4Xm6qrShRQCRCUoBPHMketa2IzBmURL4uq0LjlVjBjFfE6XSyrSTTF4ec2OhPr/dL7T9oNi90z4mDx2aLJtAfx5o0973rG1YoE276+kL+XymslnK85XVi6lE/HWlnLH9zJzWpt3udL88nE2/g40vEpsoVuqnYyr2VtJVh7HH5zT7YHR8XdSBuZDLTnzUW+1jsbBQy3IsftaRctaRMisckZa4N39DEOCDuB4YqjCZa+QHp/L5TGW7z7/Kiiiyb7A81QAAAABJRU5ErkJggg==",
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

    def set_summary(self, text, missing=0):
        if missing:
            text += f"   ·   {missing} not found (shown in red, will be skipped)"
            self.missing_btn.pack(side="right", padx=(0, 10))
        else:
            self.missing_btn.pack_forget()
        self.summary.config(text=text, style="Warn.TLabel" if missing else "Summary.TLabel")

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
        return messagebox.askyesno("Confirm", f"Rename {len(self.plan)} items?")

    def copying(self):
        return False


# ---------------------------------------------------------------- tab 1: rename files
class RenameFilesTab(Tab):
    go_text = "Rename Files"
    empty_text = "Click  ＋ Select Files  to start"

    def build(self):
        self.picker = FilePicker(self, self.load)
        self.rules = RuleBox(self, "Rename", self.schedule_refresh, hint="Suffixes go before the extension:  Barrel + _LOD0 = Barrel_LOD0.fbx")
        body = card(self, "Preview", "Green = will change.  Select rows + Delete to remove them.", fill="both", expand=True)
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
        self.set_summary(f"{len(self.plan)} of {len(self.items)} files will be renamed", missing)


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
        body = card(self, "Preview", "Green = will change.  Select rows + Delete to remove them.", fill="both", expand=True)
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
        self.set_summary(f"{len(self.plan)} of {len(self.items)} folders will be renamed", missing)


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
        ttk.Radiobutton(rb, text="Move files", variable=self.action, value="move").pack(side="left")
        ttk.Radiobutton(rb, text="Copy files", variable=self.action, value="copy").pack(side="left", padx=(16, 0))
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
        self.set_summary(f"{len(self.plan)} files into {len(groups)} folders", missing)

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
        return messagebox.askyesno("Confirm", f"{verb} {len(self.plan)} files into {folders} folders?")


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
        self.tabs[i].tkraise()
        for j, b in enumerate(self.tab_btns):
            b.state(["selected"] if j == i else ["!selected"])
        self.tabs[i].refresh_if_changed()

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
