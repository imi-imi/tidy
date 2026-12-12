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
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAABxUlEQVQ4jZ2TzWsTURTFf28ymtF8KKXWkJpAxyJ2YYm6qGC3sQh1YSgILl256b/QhX+CC6FbIUuXpYhFEKFQuylWqII0JWhIqSEfJpnpvGmuu3aSdFrwXO7icc89777z3lMA2YmpvAivgBxgcTZcYEsplsqlnQ8qm53K95S8B9Q5jYMQQ9RcJJ4cKQKZwepFK86thws0qyWOfO80ASXIpAHkEGEw7ZkC9wpL2DOFoVog7xqCWMJJoITZXAKMKJ4GjCgSHpYpIsczXTAVLxcyPJ+/yeuv93E9GLudJ5ocx9ddvn98g+42+85hEhDQWnj76TLRB4u0EndAQyw1TSw1DUBle43a3pd+I1JpWxiAdXWcp88KNNKL7G0U+b31Dt9p0a2Xh5w0haF+nMYv1r95TIxGaDeqNCvboXfZ50EQWgueht4RhHGGPAjisFPH8wAzQRjnzAk6+ztoDUn7CfHSZ3y3jm7v4zu1Pp4avZ5xwt5/dm6ZK/bj47XXKvOjOBukuJFYLDkP3DhNoLW7itf5g+/7HLYPaPxcwalunOwOm2pkLJ1Xov7rM2HIo4jT+bt7yUqsYzCJcA0wz2l0UWyqHi9qB5W1fx2p2rmY2PMbAAAAAElFTkSuQmCC",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADhklEQVRYhb2WX2hbdRTHP7/fvWnTpElaXZZ23aZLG1anKOLmmA8DQR2VOfShCB36sDfHntzDfBzswTdfBIXpi4hQQdAHB1OqCBPxYYh/sLXrzGpcAunapklNm6S59/iQJmnsmt6b1H4vBw78zp/v79zf73eOYgOi0WiobHecF9TLwGEgxM4gC0wr5HNTl96Px+PZ6oKqKgcODb8gNp8Ae3Yo6Va4Z4saSyWmJmoE1pNfA8z/OXkVZVvUSCoxNaGi0WioZHlu78LO/4s5r8eKGb5A5E3gpV1ODuC3LJ01gqEH3gEG3HhGho7y/PmrDJ8cI5O6RX4x1RoFRUCryml3heOjlwnsjRHYG+P46OXWkgMIh01bJOjEVikQqeidgQiWVdeluuAePdqp5ckn60+CZTdKO9AIbCemVlwc24epFQhYVqM4ibFlbGHr8vm8midifs6d6eOpR7r58Moxxm9oPIZV27kok3DsRIPfP/OzrGScHcxtHx4R8Ph6ANhz6BiPdp8iseqrnQEMH8+c+6jRx7a4+elFkr9ec0CgyQFaWbX48bcchegpBmOzfBC/gCXG9tvCYODxMyR/+XJ7Ak7Ob2r6B75IXqBkOUleQXrmRpOfW4fqG4g6ukPB/iME+x8DpTk9epbZwhEArLUCU9evNNjm526R+fsnR0RNRzSBXGqSXGqSwf1dPNcX5uO/HmbF8lFeK3H35rizIPcj0OwW3A+3767w3tRrYPoAKNvgNkYDgVZ8iyUP5vokYVffgZYJtOBt2aDsut4OA0e3YBMBC5RV19soQPN3YCusFQsoz3oPM7poJUYVjpvRRpTyi7U+YIuHju5I6wQE999y+veGZtQ7/EoLUSqf4feHXE8UojShodOIVKrv33eCju5+jM4A3p5B/P1H6QwcpLh0B6R5v1bhyEHXP1Bpg6FXv8bbO9TUbnFynOR3l5raaBHJighuxLbKJK6/QWk1t2k42Sj+A882j4VkNDDttgIAhcVp/vzsRXKJ7zcNKFXJzn7bvJLCtHowvP8tpXi7FRJVdPQM0hV5Gk/wIVAKKa9SXJohP/sVYpe39BO4pHp7oyFtlmaAcDsk3EPSSooxncnEs2h7DKTc1nDnTtbQnJ2fn1/WAAvp1ARaRoC5Xdh6Gs3IQjr5DUBtxFnNL8e7vJ6rgpkFAkA34N2hpEsofhabdzWl1xfupf+oLvwL1c0MWeYUA7kAAAAASUVORK5CYII=",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEQUlEQVRYhc2ZX2xTdRTHP+f2snVr95cV2NYwtvB3IAQVkClqQoJBZnwwVcSYSNTImw8mPht88El9MoYETXzxQaIPoKJR0ZgMmSYo2dCFsGVj3WBsrKNdW9Y/9/gALZTW7Hb34vjenId7+rvffu8553fuua1QDFnZvr7bsiQkQhfQDFSXWOcGEijjCKfF0GOXhga+AbRAzJ0nwfZ1m0XlKLDtHgmaB/K7GvpaeGigL+/Ji2tbuxeMLwD/4ojLIyZCaHR44HtyAoPt6zZjSc99IC6HmFjSNTr6T78BCJYeAfXfTP99YTUq1ieASMvK9c8IenyxQ1YSYnWbgj7vlKe183E6tu0jPn2Z/p8+JZWIuiNQJWSC7nTC0dK5i92HjoDc3G/L1uzguw/2uyMQ7TJQaXZSLqu2dmOpYFlgWdDUthV/Y9ClUpQWU7HKbsIioLfaqbHES9Yq/NxTUYUW9tuFwmeUe4W3wuCRTTX5c0vJRy9nbqJsgVvW+Ni+8bZAtYoFqivBywlUxa4JyivdAUK7l+KvMkAVy4LsXVYO53xm2rnZthWVvLAnwFM76tnQfrNkf/tsJz1DAc6lvFy5K60djx0kFZ8u8GXm4oz+eZx4JFxWBKU5uNpWQqq9Bk9ua+L9tzZRU5Hgq/ED9EYeZTZTa/vL0snrnPpwLzdik7av8dTUNLxjizyjTOlalj14kGS2ii/HXmQuW1lWxgzTS2ziAtHxv20LtJXiHBKRMfqn15PKmgverbGp4bIakMdfay+CAJlUnMnJSVi2i4wZQBWELJbOv9eSsatc/PkjLvedKOuGZEVLx4KbgscQDh8+xF/yOtF0Xd7f8/FeZicuLJS2AGX3wTtR4/PQUJWk3owUNmoX+6Dp5JEUiaU5+sdW6levKvDrrcMNmE4J5lKeog3jYgAxnbLlniSFTvdUmk6ZVIsHBM3PS85RVh8shWyJCcY9eWA6HT0yqURRisXwujbSON4k6WS0KIJLfAGntHkYTqfy5MxI0bjlb9nu2gtoWfNgKYuPny0aWBs791NZt8qVeVACy1c6KxYRNrx0isqGjgK3lY4zc/FbElf7wUphVNRieuuYHeslOvKLfXrHAoHGjQdofeI92+sv97zL1LmjttYaiiYUZ8e1858zM/RDUar/yxo6X7bLHTdQxp1XsxL+8U1mBk/aEpi5EbPLPe7x+eoeBt3iIMMAqJUiOvg1c9eH8fiCeKqXl6z7bDrBlV/fJh0bmZ9T9Lg0LW/tRqW8KdIGTH8z3qUPYFYFkCXVWKlZsskpklfPkr1xzRaHKPsEkKWBYA/g6Dca16H0XpsK7zQAtQzeALVdGP+DxdQ0XgXUAIhMhPtUjBAQW+zAATEVfW76yqXzAJ6cNxmPDnor608g+hAQXBRpwhmynmenp8JnbrtKLGtoan1aREMoXUDrPf0bAsIop9UwjkUmwyfvntT+BZTWXblCV9DGAAAAAElFTkSuQmCC",
        "64": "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",
        "256": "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",
    },
    "light": {
        "16": "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABmJLR0QA/wD/AP+gvaeTAAAB3klEQVQ4jZWRvWuTURTGf+e+b5pYE21p8TPgoBgdOogoCl3c3cRdt0Y3/wtBQSqim3+AQycLghRRtEPFoRFCHYqTEbTRNknfz3uPQ8zHW18FH3iG83HPeZ5zAWh3wnoQJetxasPUOv0X49SGQZSstzthncHj1FpnndP/YWqta3fCupnwTR1EVGGc3RCW3qd0w2x+QBCZ8MyC74s53U9k8fxDwuKLmDhWrl8q/NkA+MbUjKJFVWVEh/36jiByuMQRRI5sfYxo0QcYCnAJUfMpO80lmlv3sGmVVx9jvmxZShPCjStFDkxKVsXIEyAFPk/d5GHzBGvbRwFLY9PS2OyX52se506O7KiC9IJYjTGZqa0fltcrb3jw9izX5vdz9UKJ8qRQnfEyfc65PQp+48iUR1A5TxIHzJSFWtUfbhyHKviDg+yFOsGmFnX59f4AzVcAUNkn2MSy3Ulz6yMF478whlPHfGxiWV7tcvFMkYNlj8PThunK6A4KyM+dKDSeFPM23Fn8xsu13WFcPeSzfP/4MHZWIz+1+qlgZC5vwN1bszxb6bDa2KXTUy7PlTJ2Eqcb0mqH9ZIvj0RE8ob8DaqqvTi9LQCt772678mCJ6aGkGtnzHhk1W1E1j6pzlYe/wKe42kk2CRXcgAAAABJRU5ErkJggg==",
        "32": "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABmJLR0QA/wD/AP+gvaeTAAADwklEQVRYhb1XTWwbRRT+ZnZ2vU7suBEEVzVp1UKI1IORggAhVYS/CwdAhQMSx6pHkJoKIcGJwq0pFKlXwgFOIBSpUAk49NIqSKiCqC0SiJZawjR26lK3Xv+sd2fmcXAc2yFeezcJ3+hJs9p5b96+9+Z9swxdyBecWdvmxyxhZC3TSDPGRrENIKJa01ernlSXXV9/sveB5IWNC1ix5Jyuuf5drYl2Ump1v1woVT4iIrbuQLHknPal8nd687b4UvmFUuUUALB8wZkdH4+djVsitR3hHhaup8q3K42XhRXjx+KmSIH+z+0B2zTGbcM4LmKCZ8PufeUvjVPf+QCAt180kd3LIzkRM3mWm0KkQUAYmT/nIVdUyBUV5s95oXS7xRBGWjCO0eEiQABahVu6p0GaOvNI3w8YnCU4YbihikudJ62h14S0HtLC5oMPFS4loX89AygJEECaQGpNNEVOAQgQ7fmmkA1Q+Sr0tS9A/yyjdH4OtyfegKEOQGsbAOD7wKXrskdt8n6O9K7BhUkABII8IADEcLcOpAAs5yQWf3JRd2m9Bmou8Nan1R41zoETr4/ihaw50IPgCIg4MPE4Pq9O4xmniBPXP4Ak0eXd5lAK+P7nJp4f4EArAgOMAcDMlI2FK0fhKQ5AB65t44lHjIF2AYA5NY+EGJyvazclfvtbQmngh/OXsHznIAAgZgFzr/SS5kO7BbL7RR9LHUipMXjVGqYyAlMZAXJySF79Cn+Uj6OqkhCM4fBT9rBm/gNBBFCYTpLYj5O5d1HxBQANTTycfheIMHwEutGUJki1aoHU1lisdQpC2tCq1QVb8/D6baydgsCD2MeDTh+AjqDf5UJwH+gDy+iEvuFGJyMChuSCDZIawToZNT2FUllF5gIeRW960uyQkSJ8+2M9Mh8Fc0EfzGZtfHOx0//PfF1GftXDzLQNSzA4dcLYCMNzM3EYButviAB2p+KSMMJdqZQGXntvBTcKfuC6V2cTeP/IfX3fS6XBtaZa2LBxDpx8cwKJGOtJxUa5uBycGk1wuNJUjJK8qYyJLz/cgycP2q0LyiZyKBsPtCF9dYvdvOUsjo7EDofKwQbkCj5++d1FftUHAbAthocftPDsYyMQATVQrTcX2Y0V5+lk3DhrCrFrK06Ehe/Lcr0hX+IH9iQvNNzmZ4q03MrlMsyQWkm36S3sy4wtMaD1c5ov3puP2/YRIdj4jn65VGXX9RYmd6feYYxRT4L+XKkcigk2Z3D+qMFZGowltmVXoqpUalVpuqwlPt6XGVtqv/oXfdiiKZP6rqgAAAAASUVORK5CYII=",
        "40": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAABmJLR0QA/wD/AP+gvaeTAAAEjklEQVRYhc1ZW2gcVRj+zpkzM7tJ9pImi01iksUK0oc0XopYEJUKacGHPgi1fRBFFAoi6kN9qFAv2Pgo+FBfStMX0woWFB+kGLBgUCq0tFQlFGKTrJs0aW67ye7s7Mw5vw+5bDa7SWYzo+kH38OeOfOdb/7/nH/OnGVYh1Rquk0zjV4htH2mrrUKwWOMwVzfLwgQwXZdlbEdOe668pZbsE91dCTGN7whPZn5ZCZjjUqlSBH9r5RK0WzGGklPZj6qbm4q21ew3ZxSRDtJq+Dk0lPZ8xWRWzKn6EGgVSjm0pOZ0wDAUqnptrpo/WA8YiaDnmN+MJctjOWzuQOCGUZvrN5IgnbaUjniDWZHwXbPCF3wbjDmy9+1YYmBPxV2RxmOPqMhEmL+HTIGXde6haGLFj8614YlPugvrj7g9RGJs68HU5UMwVuF0FiMfIRv4LaEUiWB26MS47OElkb/URQajwnG2DYelwAsGbBsBaVU2VXLKV33A8ZYiC8NVgOlBbr/++pvIgKpctasuQk5EVAL1cwfkFPXS22q0iAR1aS5GXmtqZXDX0ONfAdyckst1SIYYMkSK8HcFLkU1N3LoPTPoMwQACD7fQ/uai+Cz/aAVFdZ94uDRcTry+dgncFw6AkdLY3eY0IAWHbRJtMQW/d2LTjjvyD768eI8Hmc/ecdXJk7jHmn0fOA0TBD//sRNEW9mbSLLgS8RBAARBhDdBA/pMbRHbmJS/eOLV/wns9MjvDbHRcv7Tc83+MhdCXsbuS4sfg0bCVA2yye7c21lR+xtJq9DdYcYXjzyB5885O5XE4AjUlI0ra8tynCcew5E/s6hefxQADLLNhkGFsPUF1A4seLX+HLW4cw6+xabe4/Gceelm1qrkGxKGstM+vgLKIB02gSU1BKrTJIiBoyXAk9hiuFtzG0UF6sVoqsX1Cti6QaimSAVKFSOSB4K9SboPT+XdMGCsTjUgT95qOKweByTP5TvLJhKG/0q1qC9zfJBjD1SoOWE0yKUSrU2xdoCFUanJ6XAOn+3RHA/W4pH06I5f1fiTfu2IFtWf0VagBdjxgV+8HLVxcxNun6jyAANjNfIF3f/muJCDhyKo3Re+WGwiGOnv1h7O00oQuGBUshm5N46rEQnu0Ke9J2HAk2M2/5MggA315dxKd9M577nzzeiFcPRz0Z5ERk+3IH4OXnG/DC46Hq3ydVeGkg60mXQAXuSsr4/bABgM9PJHDwybAng/Uh7klXushwV6qNDwxrQF2I44t3H0LviQT2dlYunBWGDIb3jsY9aTpSjrOxyeyFaJ35GlgA5ylrMDkr8dffNmYyLvI2oT7M0RzT0PWoiV1RD3OeCNmc3cdSqek2LRwerDP1B+r4LW87o8XF/AHe3t6clo57wXFlPtgzge3TcWW+WHDPJZOJidW8jkzMn68PGa8IodXtZORcV+bzVrG/szX+Ftaf8IxOzJ3Whf5G2BSdQRz+1AaCZbujriPPdbTGPltprXAxNna/lXTjjMZ5t8Z5K9NYnOO/+RtCATYUzTlSTZCSN5XtfJhMJibW9vkX8PfThOvHEMYAAAAASUVORK5CYII=",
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
