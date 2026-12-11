"""
tidy
----
Three tabs: Rename Files, Rename Folders, Create Folders (group files by name similarity).

Run:  python tidy.py
Needs only Python 3.8+ (tkinter is included with the standard Windows/Mac installer).
"""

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
# Rounded UI pieces (small PNGs, made by tools/make_images.py) so the app needs no extra installs.
IMG = {
    "card": "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAIAAAADnC86AAABu0lEQVR42u2YzW7bMBCEd2ZJxTKMXttD3v8JA9MWyZ0eVNR/AVrHtnLRAroIlD5qtBJmFj9/vdtNAUw5Owk6SJPsrgIUoeg9otUqxe2SdHMJhmHjyUmXmUm6l2pmEklzT2Y55976NB2u7nMBdve3zeieIiKim8G+WpLmA+Dwljz58VB6738X8LSFlMftDmBrTdIj1HMFJbXWAI7bXUr5HAwzc/pm3EaEJOApyIvXJykiNuPW6fM5mgnAMI5feZf36z+MIwAz0czyMCRPEfFqcEQkT3kYzIwGOHNEPF3hTzWPCGc2gDlnT/7pp/YatcOT55xJ+vN6+H/7nHSCXKCtrloMJAna4kXwG6jXf64VvIJX8ApewSt4BX8bOJayeRc+V0EtYmyvg0UEI/ps7RfzegAiOmutvXUsZfkA9tZrrTSpR+UiJlcSyR7VJJpZnabWG1/vOEm23uo0/YmpkqZSlslOUylzcOHcVj36oexJzln2+dEBIHko+x7zUEAneVurZf8hRUrpeX0uACklKcr+o7V6Gnvsdj/Ot9ZaNQMI0u0B9TE/IyhFq/V4KFf5O93KcjwWTI+Om+Jf46bfGagNxSjOzZsAAAAASUVORK5CYII=",
    "btn_n_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABMklEQVR42u2VQW/CMAyF7cRuIWnLdtoO+///D9qEtnHtHRBMYhqqCse9UxQln96z9GT8+PyCq4h4t49cVd4T/K1lkTLP4zmJlJ+/t9M+tjG0jrypmtkDEBFzVe92IeX+nPrLpW/bAwA07VvXvaupqsIKqSoihtAA4DyPiOjMLMSm6Q5SZgBAxDWgyzMpc9MdQmzMzBFxDK2UAusQdzwpJYaWiF0dAhI9HsoDmRkS1SE45tpUcYOda0ZTZa4d+e12bqbIk4MX6R/0D3oJSBbZ3I9bS2QRV8qEzj1VWudKmdyUs4k8VVqRKWcnUlLuiRk2mDIj5pR7keIQMadhOB2Jq4vVlYkAgLgaTsecBkT0sekAYJ7HRbXi2hOtieO8N7V+OObhdL9Fzqkv07hmHYmU3+voGxusqdkLbVacAAAAAElFTkSuQmCC",
    "btn_n_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABE0lEQVR42u1VQW7DMAyTKctu0lcMO+3/b1uyWJa0Q7Z0GLY2SHssLzYMgyAFkEovr2/0DQBZKhhIoP/h4W7edXH37TFfblJrKYk53CPiChGDcxbJeWmt6/IlYj2knsbxHETW+3UWIooI6z2IxvEs9XQhklKGYexdiSilRDuwfutdh2GUUtaxcJHaVekQumqRCjBYJDHftHPFZmJmETAQ7jsd/ekx3BkAcFzOJgpg0IPwJHoSPYTI3Q7nY0uJu8HcE3BXaAFzh6mG2V2hNTNVuFvTJYscI8oiTRd3AxFpa/M85Syr1J2OiChnmedJW7uUvy4f4VFLQc43yz+lBOYwm6b3rfzzj9Jc3HTPOjI3V/21jj4Ba4antutDoiwAAAAASUVORK5CYII=",
    "btn_h_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABZElEQVR42u1Vy1LDMAyU5NhJmmcJpcDw/9/GsyklTRw7ljgUODAQSocje/LsrHe0h5VwfXkD7zAmyctlki6iyMD3mCZnh77btc7ZD1LleXl4VfX56uI6XRRECkBmjJTSaZodPo62fyOLogKA5vzqbHUdQmAO8DOEOQBiUZ0R4tB3iEgiUtVN3aydHQAAEY8wepM5O9TNuqobESFt4rJeeTciEfwSSOTdWNYrbWLKi2UUaRGBkyAiUaTzYklJmjHzcYG+zAjMnKQZaW1EGOBUJ0AR1toQ/BH+jf6N/sTIe4dI8wtovm2I5L0jO+yJ6NTOgggQkR321L200+Tx1NYi4jT57qUl78bd9kGbWJh/PQ6zNvFu++DdqIqisrYnxKysOQQROWa6g8zEyfbprt3cI6LK8hIAhr7jMKXpQkX6oJyNQ0pFIGHzeNtu7j9fkdH2Q9+JCBESqdlzNO67583jbb/ffZCvBrCovqE0s98AAAAASUVORK5CYII=",
    "btn_h_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABTElEQVR42u2VyW7DMAxER9TiLY7hAPmAoqf+/3+liBN5kWSyB6MN0KZpauSYuUgQqAfOgUP18vqGTxlj86J2zpE2+F08pxDCOJxSipe/X7ey2lbVlrRhZhG+AdLGVS4vitL7rvfd8kjLUddt0+4FSCnepgAQ4ZSiAE27r+v2AiqretPs4jQAUErhDi1lcRo2za6sagCkjS3LbQwTFOG/UhTDVJZbbSzleaWNFRGskohoY/O8IusyZr7P0FWPYGbrMjLGijCwlgQlwsZYwoP0BD1BDwGlFJUiQNYSRClKKVIMExGtnVmIgIhimGgc/ZyiWju1Sqk5xXH0NKfY9511Gf4Kxmv9sHVZ33dzigSg96fz8WCzYsmXO2MIgM2K8/HQ+xMA3e72AEIYeZ6dy7SxS+VNO6S1gfCpe/fn4/ct0vsuTMM962hOYfixjj4A2YumJWrCA4MAAAAASUVORK5CYII=",
    "btn_p_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABb0lEQVR42u2VTW+jQAyGbc8wfCRASdLQSun//2OrTasQpYXAwMDYe0i3h9VuNkU99jlZlvVIPvg1lg87+E1o4qzYxPEiMAb+zeictW19qgZnP5pqucwu1Wpdlo9PySIlrUDkikgHQZIs0+wOEa1t30VpmgPAfbnbljvPnnmC/yLCPCFSfrdGpK6tEVEtllmx2m4fnvreIiIiwg1cxsZxzPKVn0ZrWzJhVGxK53oigk9CRM71xaY0YURZvtY6EGGYhQhrHWT5muIkZc83bvTXHdlznKRkjBFhgJkiABRhYwzBF/Et+hZ9icg5h0gAMtcgiOScI9s1pEhE5h6tkCLbNVS/HadpRKS5R0vTNNZvR3JDf6pejImYP50kzGxMdKpe3NCrNM2tbRExywvvvchNkXIZC8OoOuyP1f49agGga2v2Po4XWhtAuB7+SKSUFvbV4efxsP/zi1jbdudGAAhJKXXtHQ1D07wenn+cz68fzV+bYqyZNAbvmQAAAABJRU5ErkJggg==",
    "btn_p_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABTklEQVR42u2Vy07EMAxFb9w8OqWdaRHDHrHi/z8LwXTa0mnSxGZRARLPoWLJWVrOkb2Ir7q5vcMLRtui3DmXZ1rja1KM3k/jcJxjeC2+Pai2TVnVWaZZWJi/EWlrrcuLi3Lo2747LMWsudwD2NVXzeV1Sok54UdEmJNSqqx2APw0AiAAZVXXzX6aTgCUUjiDpW2aTnWzL6saAGljy20dgici/BIiCsGX21obS0VRaW1EGKsQYa1NUVTk3IYTn7fQpzuCEzu3IW2WcdaaoERYG0P4I/5F/6I/EcV5VooAWWsQpSjOM3l/ooxkrUcElJH3JxrHPsZlqHWflmKcx7GnOIeha611zL++JMxsrRu6Ns6BAAx92x7u83wDQM5bcmnL8017uB/69u1m+2lkTtblWhso4FudIsoyLcLH9qE7Pr5Pkb47TOPTOXEUQ/gYR8/s16oM5dwH+gAAAABJRU5ErkJggg==",
    "acc_n_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB4ElEQVR42t3Vy2qTYRAG4Hnn+/8mIaemiib0YBSsFhVCC4ZEBIkLd+6FXkHtbQgiCF0UL0AKXoNCPSxMtWLJRiq0YIItARcNweKX/t9hXBRdaahJVr4X8PAyDDM4m58iAgARf2bicunKvelCdSJ7ToT+GIAOuq2v7Xrj07NvB58BFhEiQT4/TSARqcwvV+aXErG0tc65iP4epcaCQOmj7xtbTza2VgGQkEpnciJy5+aDWuV+FIkxWsQB6AN5b4w5YoRXL94aC0/vtl4ys0om0+XS0u0by51uFwyG6q/Q8SDAQl5rPXuh/KPX22tvquLMwt3aShRZgAGmEwcEAFFkZwrXd1ovuDS3mIinvHf/pPyqxt67RDxVmlvk4mTVWDuA8tsy1hYnq5zLFp0zw0DOmVy2yCKOho6IYyKmEYRHohCNqM7/D/lROJ4BNTwDKO50m0qFIn7QVfRKhZ1uk5v79TAIhoHCIGju17mxvaZ7h8xqAEvEMyvdO2xsrylW1otcu1TTWoMBwkkV8t7b8Wx6vf5458tzlcnk9tofxsJTs+fLUeS9t8c3sH8REccIxjOptx+fvtl8xKxUKpkBaLe13ovMVGEhEU8Tqf4nIQhisVjcOP3q3crr9w8BkAhG9Y5+AnN+6mE6mKqdAAAAAElFTkSuQmCC",
    "acc_n_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB5UlEQVR42t2Vz04TURTGz3furZ2aqZ0OCEFTVFpNwHZhKHUl+hKGF7B9C5/BmOiKBzCEZ3Dhn6ipWBPtSokhFCESF4U2mWFm7j0uGl1JwdKV3wP88jsnJ9/BteI8EQCI2EnvevnG/cvTNS9bEKG/BqBur/P9R7P9Zf1n9yvAIkIkmCsuEEhEqpX6UrnupN0kMcZEdHyUOqe1Co/679urG59XAZCQyk9MidC92w+XF+tRZOM4FDEAhoCsjeM4Yuj5uTs65W/tvASgvPzk4s0Hd5ca3YMDYjDUcAoNFgEWsmEQlK5Wg/Bod/8D+16xVmkc9gKwBjGdOiAG68NeUKs0fK/I5dJKxnGtNcA/UH6rsbUm47jl0goXZmpxkpw4zpAx4yQpzNTYy84aE4+g80fKmNjLzrKIoTNHxDAR0xjCY6EQjUnn/wfZcXAsA+rsGEBxt7etVErEjnqKVqlUt7fNnb1mSms5rhBPBklK685ek9uba0HYZ1YjSIlYZhWE/fbmmnLOKxFZKC2HQUAM0GlrQMiKTXI599XGk2+d58qfmN7db2ntl65Uo8haawblMFxExDJ07oL77tOztx8fA6zy+YsAbe28COPo0tStjOMSqeGVoHU6nXYSE75uPX3TejQof4zrHf0Cm5XltLpPHZsAAAAASUVORK5CYII=",
    "acc_h_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB60lEQVR42u3Vy2pTURQG4PWvnXO0SQw0tbYVa7CxCBkkFC1CCBlVVBwUxVkfoANBn0HQiQOhoA/QgTj3htoIEiQKQgciLbZEyMSBvcxOknPbvwMRREpC0w79H+Bjr73X2gtj46dEAIC0J08UyrML+Vz5+EheCNkz4PZOs9lqND4/+fFzDVCSIsTYxCRESF6q3pmr3Eolh8JQolh6JGHEccRrd2ofHq/UlwBQxGQyWSFvXnswf3nRDxw/iC0BoAcUWQahNeqeL5aPuBPrGzVVY1Kp9Fzl9vyVxe2dUKBGtbciIgAUaknPi4qFUrsTNVsfzdmp2YXrj7qBAEb7Ef9wAu36dur0xa/fXpsbV++ey8/4AY2q7DMArGU6mYhC6HS+GoQE9q38sTQIOZ2vJkazuTgWxWCOKBDHMprNqSXlwLGkQnBwCDLo1exR43+oP0Q5hOenUPc1Xz3aUrd2W8Zw4La0pDHc2m3pZrPuOiDtgEXRug42m3VtrC577VBVBjiUJVXFa4eN1WUjCIW8UKp4XiTo/6v9rdg4GhlOPHv78Mv6K5PJZL+3PrnueLFQ8n3ENv69C/oQtEY1O2zevH/68t191YRJpY8Bsrax0vXtmcmZdNKFwPas0klg6KgGQed5belF7R4ACnFY6+gXLEvnOx5p/78AAAAASUVORK5CYII=",
    "acc_h_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB6ElEQVR42u3Vv2tTURQH8PM9971HTJa+l0dTkNCmWoKS1h9DEulgKLgoOAodOwjm33DVVTr4BxSKu9oixkLARgfpIFRpbUgHh5TQ4cXkvXfvcRCkQ0jwtaPfP+DDPffecw4KV64RAYCImfGL5ZuP5vKVrFsgAY0M5KT346iz2/qy+bO7D7CIEAkKV6+DSERq1Xqt8jidTkURxZrGxFJk29TvDxq7Lxsf1wEIkfK8HIk8vPf0/sraMLSGoTYCAGOg2EgYGWbnVqni2LlvBw2A1ZSbvVt58mBlrXsSEVgxj1eICACDjUgQxKXiYv+XPjr+xNP+Qq1a751qVhZPIs6GAVZW71TXqvVpf4HLS6uZtG0M/ZPy1zKGMmm7vLTK87PLYSQAU6IAHEYyP7ts+W5ea2Ikc4gBrcl382xE6NwxIgzC+SFQ0qsZUeN/aDIkdAHPLyScoDNG912311FKEn9LI6KUdHsdPmw3HRsiJmFRYhwbh+0mt/Y2gn7ETAkOZUSYKehHrb0N5aSYiG6X7gRBTJg81c4qRsdZ13rdePH1+5bysjPt48+2nSsVF4dDaKP/7IIJhBjF7LnqXfPV9s5zQKkpzwdo/+D9YGDmLt/IpB0QzNgqbQuXUhyFgzcf1t/uPAMgJLiodfQb4x3f4OaATTkAAAAASUVORK5CYII=",
    "acc_p_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABxUlEQVR42u2VQW8SURDH/zNvWQrL0tA0C81CDPZCND33ZjxxN03PevNrGY0n0y/ANzDRU6OmadSWYDC0gRaysizvzXhoj7YCcvR3nbxfZt7MZKhaqwMgkELD4EE9alfKj4NCTRV/hAjJ9Odo/Kk36EyS85uHAKhaawAAtBkfPKwf+F7oJBOZ426Yc4b9zE6+9Y6+/zgCCIAJwwqgj5ovW83n1qbOTgF3E7sLVevsjMiLoyceFy6uPhKxCUphM37War5IfvWJQGTut9zWRwxIlo2r2/tzOxmNP3Op2NiND6fpJbMBGEvAzGaaXu7Gh6Vig+tRO+eHKm5Jy61LxeX8sB61eWtzz7kZiLAaRM7Ntjb3ONjYEbFEvKqHRWywscMKwT+jEF6gRwtlxlgT/0ULiXQdHmVaR1IE5iTtM3uqK46lqjB7Sdrn4fWxMXnoqgWqGpMfXh9zb9CZZxNig1V2RYjNPJv0Bh3j56GQOHqaZWMiWmZjRMQVC9WT81eD4XsThpXR+IvHher2vrWpiiPC33SiIkResRB97b477b4lMiYolQFcXH2Y26RSbvm5MkD3/z2zn/OKTtKTs9en3TcAAUrrOke/AceVy6L4kjOgAAAAAElFTkSuQmCC",
    "acc_p_cd": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB4ElEQVR42u2VQW8SQRTH/+/Nwi5LEVhZQItpDEZLPPdgPHHW9AP04s3v5c1ED6ZfgKsHE/VUg8aURFpqEcPiwi7MzvOwPVoE5OjvPr95b2bef+huswWAQALJO41bXvvGzn7OrorgjxBhFn8Pfn06H3XC6Fu6EIAqe1WAAGlUnz6487xUeGipvIjB9WQzpeLOvl96JJAg7AIEUCrCvdvPmo0jraNEz4AEoCUiEZ3omEjVbz5WcEaTj6mo0qg+aTaOptNzIhCp5Zar/ogBs5gHvnew0JMg7LLr7O75h7NoSKwAxhowsZpFwz3/0HV2ue61rWxBTLKm5colJrGyhbrX5mK+lSQxiLAZREkSF/Mtdu2aMZqIN/WwMdq1ayww+GcEhle4o5UqY2yJ/6KVRLINjzBtoygC8zS+YLaWB9DSSDHM1jS+4HF4opQN2bRBEaXscXjCg1FHzyfECpvMiiFWej4ZjDo8jfq9y+OcUxGTrOkyYpKcU+ldHk+jvip7tSD8rGD73oHWkZiECH8bQCPGEFlurto7e3M6eA2wKns+gNHkw0KHxfz9bKYA0PKzZ85mLNeY+OvZy9PBq3RXVfYq6XcUhN1R8F6MZrYzVv76AMIsHgx/vv3Sf/Fj/I5A6Uv8DZ8/yx0WCoQfAAAAAElFTkSuQmCC",
    "ghost_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAIklEQVR42mNUVNZkoAZgYqASGDVo1KBRg0YNGjVo1CDyAQCUWwCdzMg74QAAAABJRU5ErkJggg==",
    "ghost_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABTElEQVR42u2VyW7DMAxER9TiLY7hAPmAoqf+/3+liBN5kWSyB6MN0KZpauSYuUgQqAfOgUP18vqGTxlj86J2zpE2+F08pxDCOJxSipe/X7ey2lbVlrRhZhG+AdLGVS4vitL7rvfd8kjLUddt0+4FSCnepgAQ4ZSiAE27r+v2AiqretPs4jQAUErhDi1lcRo2za6sagCkjS3LbQwTFOG/UhTDVJZbbSzleaWNFRGskohoY/O8IusyZr7P0FWPYGbrMjLGijCwlgQlwsZYwoP0BD1BDwGlFJUiQNYSRClKKVIMExGtnVmIgIhimGgc/ZyiWju1Sqk5xXH0NKfY9511Gf4Kxmv9sHVZ33dzigSg96fz8WCzYsmXO2MIgM2K8/HQ+xMA3e72AEIYeZ6dy7SxS+VNO6S1gfCpe/fn4/ct0vsuTMM962hOYfixjj4A2YumJWrCA4MAAAAASUVORK5CYII=",
    "entry_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAA90lEQVR42u3VQW7DQAgFUPgwdRL5ElVXvf/V3Lj2AL8LS1FWjWN1VeVvZsWTBgnQ949PERWhqrY2wB2q8ihFVkTvC8mt3LfH4MP5ZOZVRfIhZEA7nbz5Mn9nhYhChDC7jKMqImKPIiIkI0IVl3GEmQihiuHtXFVVpTs+dYuqblXD21kV8ObW/Fnl3rLm3hxmzkPKzWKVmQOwnX35pV+AQf4oL+gF/VOoKg9P7N0OSGSGAofnlqQCmYHokT1wyCIJIHtED5C1rDOAZ61NAbCsM1kQ0cq8ThNZ7r6zX6rq7mRdp6kyRdRFKKJZMV+/9p+jrOrren+OfgB+kKOYBu2nrQAAAABJRU5ErkJggg==",
    "entry_f": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAB7UlEQVR42u1VzWsTcRCdmV3T0Hy4IWh3bRNYV7BL1RyM9eOwgqIHWwt6r1AFKf4HRa/iXe8K9uwHlQpS7EEEoaRCkFI9hAXTkKQYNqRNuya7v/EQ9VS22uQi+HjX95gZ3sygbpiIxCzCfcrJkZtH9QtKTAdGCAByfcP+Yi8urzx2v9c7cjx8ZIRZDA6MXrEeRPu1YmWpUssL4SPu7MXMRJKazKTU0c2t8ut3M6XqEiKhbpiDA9nJiadfy58WPtx1NgrMgoGDCgJEpETMuHT2flo7Pjt3o1TN4bB5ZnLixZa7/vztlGBvnxwJ7OpXXQBtr0koX7/4pD98cHbumnT5/D0jbb1cvO22nJAcZfYZeFcCsCyFPeGW1j+eOnbL9wWZ+lixnHMahZAcEezBH0OwF5IjTqNQLOdMfYyU+FCllhcsYE8QLCq1vBIfIgBm9iFwusHj6sgJAAEQugICIEGP8N/oHzXiLtL4e4WZABBR6iKTP+VUb6ypyQztNZmEpCYz9cYardrzKS2biBstr0ko/42F3PKaibiR0rKr9rzUhm/D+tW0evqz/coTriT1ERLuRkDqHLZx6yELePN+Rortj1VrK1Z2+tCBc6Xq8uZ2ue1tt/0ger7ri5YS1cetR2ntxLOFO07D7unx78k7+gGKNS7+ZykLqgAAAABJRU5ErkJggg==",
    "pill": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABsUlEQVR42q2VzW7bMBCEZ5dLUZRV20EKtIe+/9sFsRNZFMWf7cGJk9qJ4SidEymBHxfLwSz9+v0H/4qZnfON80YMswAKAKBac8lljiHGUGs9OyVn+67rfdcbsYAe9fpHjRER61rf5RTGYRyH9wdN36+PKyLabH/2P9YAai34SKpaa2VjfLcyxs4xnFdExNvtfeN9SomIiAifiIhUNaXUdh0T7XYPqhUAAwRgvblrWp9TuoI4w+WUmtavN3fHDwyoX/W+W+V8K+WNlZPvVn7VA8rMxrd9KeVLlBOrlOLbntmwc06svXzOG1VrFWudc2xdC+iCck5FAWpdyyLNO7MskaqKNGyM+T7IGMPfpJxYjP8kXtzms5bzMgdduolznr8PynnmFCeAFrdcVQFKceIYY06JeWHXmTmnFGPkWkuYhmVuOjooTEOthQEKhyGMBxH7JZaqitgwHsJheIkRAE/7x3kKYm9lqapYO0/haf/4EsSvUasxBmOsa9tjVH/2lKrKzCIyjeN+/3C6+C2zAcRprKWIWCP2EkREzMxsasmH5/3wvLs2RcZxmKbxw3FUyrVx9Bf81gD3TCCmawAAAABJRU5ErkJggg==",
    "tab_n": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAIklEQVR42mMUl5BhoAZgYqASGDVo1KBRg0YNGjVo1CDyAQCr4wB7ZO3b1QAAAABJRU5ErkJggg==",
    "tab_h": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAABd0lEQVR42u2UzW7bMBCEZ38oyXIqu4CB9tD3fzoDtZVIlsRdbg8KgrSIY8TppUDnwsvww2DJWfr2/QcAECECQFU3m6ZlVRHFW3K3YnaZxmWeXl9c3YQIZv7Sfa3qhogiIiLeBKkmSlXVbJZ5eux/llIAAkKfj5R2+4OqunuUAiJcUUSshmbTaqrOp6PlDBADwczd7iAiZvac9n0RATAzEel2B2YGggFsu31Kyd3pJuI3Grl7Smnb7QFwquqmbt3tQ5RXLGvqNlU1N+2WmK6N9qYigpiadssiGqXcEeclVJQioqyid8d5CaWijL+k/6B/EmR3leOPP2lu7G7E/LmKsLvxNA5R4nMViWkcOC/zNI9yV1EiQkSneczLzACG/pRzFpEPsSJCRHLOQ39aX41KKf356O6qulpuMgCse7k/H9e1LQ8PHUCl+DyNIqqamPn9oayGebqcT0d3X7f+CgKIImKeLmaZgACu4dzNlvnpqR+Hx4gArXb8Ajiu3UzR37rWAAAAAElFTkSuQmCC",
    "tab_s": "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAACB0lEQVR42u2Vz0sbURDH38xsotnNbrLEaIJiFyvGS/MPiIWWouRce/Ba/CfyF+SfqGcPttBb0BYKFQ+9phSMbdNFsAatbLNNNpDd96aHWCn1ByZ67Of8nQ+8ecMMTOSmhBAAxCyFEPenHz0oPB2z5+yUwyz+AUB4LfeHt/+x/urrwbu/C2EiNwWAzMrQs6WHlVnnCSFFUkrZE5dBFNeIpJJf3LfV9+VOcNIvh3x+WrHKZYvPSi/SVj7odpgVAALgpSJm1Q/oCeOnf7RZXWue1BAQWbCRyKyU1s1kvt32ARBRu8oihDgPtNu+mcyvlNaNRIYFIzMvL1ZsK9cNfNJi4saQFusGvm3llhcrzIzO5EJhZikIOgNZzl1B0CnMLDmTC1icX0UkFkoMBQuFSMX5VRzPFCIpr2nK9QBgJOV4poB2ypGydxuRlD075SBfHLshHsiM4o74L7qBCABubwEA9FouUZx52MlmRRT3Wi4en9Y1otuINKLj0zrW9jaUkjBss0CgUrK2t4Hu4W69sa3rhozCQS0yCnXdqDe23cNdBICtnbLnNxO6NZBLRmFCtzy/ubVTBgAyzXQvDA6+f5i999gyx8Kwd7bMr/hNZtUPGIbp/zp6WV3zWi4CkpE0AbDdaX76/DptOtnMXDw2Kv7choto2shIfBSQ9htvNqvPvda3s+V/V+foN94CAzV9NL6uAAAAAElFTkSuQmCC",
    "chk_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABHUlEQVR42tVUTU/CQBScedu00I9gAjFGLxpO+v//EgeJkgawtITd8YCX0m4MwYuTPc17mZ03m318Wb4CAGBGwgShD4JCCOGSv0ACwDlXzeZpmhEIQE+KMEDA8dju6o0PPirkLFncP0o6NDtJAAc9IjnNq8XD08f7yvtxLfe8fKNxu/2UACiEIPXOmWwPTZZNXJJ2bUNyxFGaTfb72lnyM8pID0iYWfO1z4uSNCkMe4wkfsmxP2WkYrgKJPgXQoqbv9JRHP9dKBr11Y4Ujdskxa8ZWlLs2ezYtXle+nCSBGiIMxlCyIuy6zopjH4RVxRVUc2yLA/+RNLMWR8knXNldUezerNWxFPiw+ljvapm82le3bRGAHjv6836xsX2DRqMq9HssXYcAAAAAElFTkSuQmCC",
    "chk_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABJ0lEQVR42tWUwU7DMBBEZ9eJTWhTGgri0BPixP//FQil0JDUrrzLIa2IaBwUceLJJ0sej8e7S49PzwAAEBOBAYXiGwJAClEZ7o6QATDGlKtb6woiKAAdnCEiQBXBt/v3OkpMCbHh7O5+uyzXAEQB7W2cl6K3siirzcPWGJMUKteVyfOua0SiyggqIhK7tslzu1xVZ5cXQs4tQvBEps8jATGbEIJzBRGrjuTFzIRfcjyjACh1G2MORJTyPU9I0+bnCU3w34UoXSIzw9Zk3CyiU5WIHw2sqW9j7z+tdaoRU3WpItFa632nKqMtku13tbNFUSxD8DrWJv2mu7o+Hn3zUZ8eeIG5qTaHriEik+VMJ//DWmYCgEO73729TIyRDECMcVe//nGwfQETs5Hc/MvgbgAAAABJRU5ErkJggg==",
    "chk_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACZklEQVR42q2Uu2tVQRDGv5nd87j3esUnBIOSBLWQIGhhbBK0iYWKFr4KOyv/hfwVlrbWKRTBZxrFF0SFaBMwmoQLUVGDmnjuOWfP7oxFhJjkRi38mPLjm9nf7g717d6nqgAimxpOFEpYlgIEClJWvgBAREvmtbKqWq9tG9h/eVfXYWNSgdJvTiUwKISi9fHZ+KurWfFlvSzq7x86M3yta3tPuwhQBa2xKEBUS82n+dbo3YvtfB6EtVnm9LErvTsPLyx+V4ggiKwo1QCEEHxeZFs2d0HT2fcPmc3aIO7rPpKXubExEROYaEUB7EpmZsNxnrue7sHI1kUC0erJ2UYp1uGnCmb07eWqAhEAMiZmth3NrBrQAQzYoMj1wIA9fyk5NGjLUpmXgHXuygAvk6elzmBG0UbvHjN0LMrb2nonzOvNvRz0SyKoHKoKzPAejSYdPxsbg/s3qtZMiBP61yA2OHEuHhi0iwsqglMX4s1b6cUT//pl2NAkCfizLABiuAJ9e7n/oAHMj0XduIl69vDMlIzdrOoNiOCvYkBUECd490buXq8AnDwfDw1H2Q+9PerY4B/FRAZQVSQJnj+q7t1wS9RvjbpvXzWKVjGmjlcMwPqqMFEChSoaTRp/7H0FAG8nQ1qjlYfSEJyI7zzR9NyDWlIL3qlKCFKv68S4mxh3caoioioKUZUgrlaLZ+ceVb7d8YuYUj707Di6bUtXEMNkiG2S2Di2RJbZMlsmyyZqNuqf51tjT0e8zzu+SdNo1qda94jSNG764Moqcy4rXeaqzFVZ6TPv20UxPzl9Z+zxyJ/WyP9abD8B0l5XEd+eQ9UAAAAASUVORK5CYII=",
    "rad_off": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABqUlEQVR42q1UwbLaMAxcyZEDgZAAj8u7dXrq//9TZ9qUkMBLADu2esgMPTSEttM9SR55tZYl0afPXwAAICJVHQ0mBhA1Pk5GYwbJw1LVROw6L8WmDACIgHf3j0szeIdX+EVUlIcsWw3Bu9s1BA/AGLFpeji8933XNtULIiICsH97T0Ta9hhjIGIiAAgh3O89s9kUexH5UX2deSOr6mazEyunugKU2RARQAAREbMB9FRXInZT7FV1TDxBlIhdZqu2qZnH+7+DmKltj9lqLYk8VZTn5RCGGIdnqcZfizGEYVhttqM7QWTThbvfiHi+lkTs3E3EEvGkKCbiEMKMnAdCCISncYz/BFaNxpiXjQvAGKN4GsfufrPpQjXOs6hGaxfeO9U4XezLpUlMwpzMiFJVZmOSpDufRneCaPDu2ndFuYtRgUkujVGLYt93H37wTxuSiM7n2ju/3R0AijGojoyqqjEGgLa7g/fu3B5nRsSU2zcAfX8xRvK8EGsBApSIRdJstc6W62vfnepvfzr9bVN1XbvOS7tYMpaPNXKqq79bI0Q0eNfU3/9tsf0EZoLteStFgrIAAAAASUVORK5CYII=",
    "rad_hov": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABf0lEQVR42q1Uy46cMBDsagyLGR67mznsdZVT/v+nomSyM4DBDGO6c0AhyQqGJEqdSrZU3VV2N14/fiIiIgKgqjMBmIhUZTmZyR2YhamqiZM8r+IkZQYRiehtHJyrw22kPfwUqh6P2aEEYwqTqBARc5Tlpc2Kvmvqy2lHCAARfTi+pLYYhn7xQkRBpxBuAIry2Rjz7fT5jkdW1aJ4slnhvfsREJbUZu69s1lRls+quty+FzImOeSl9/0c8CoAHgZ/KCpj4s2O8rIi5t1HUVUwH/JqMf5eKHmwIYSthn9FCCFJHoD1qhxxpCK7KgBUFBxtFWT6T+BJJvC+nKqCoTJtZcnj1RtjdsMmImPMOF5VZT1s19Qkshs2ABXpXD13tyIUwti5xtpMVbZ9SZrarq3nj75uDUDbnn3fWpvP1ZaCC7c2933bNG93RiR6fDoSUd87AGmamTgGgUAAosjEScIcde5yfvvyp9NfX05d1/y+Rqar6/56jQAIt/Fy/vpvi+07yJfeWgVf+ioAAAAASUVORK5CYII=",
    "rad_on": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACpElEQVR42q2UzW9MYRTGn3Pe99750NJRYzrFZHTapIiWSnzuxEY0ka6E8DfwB/AH2FlaigRh62tlI1IhCGLhI2L0axTVtFTvve99z7GYxKKd2uhZnzz5neec89DW2jYAADGxqAfAbDK2DUCc/hLxAJiMqACKlcs2VQAV9evX1Qb7T5aLA7mwE8BiMtP49vrV2xs/5j7+bVtJiHpq20EgmIND53b1n8pmss5BJAXAbIMAURy9fHt99MUlhVfFSlqm0LmRiI8fvjzYfzxJXJxE4h3IK3yaJomLAe7ZsndDYee7T3eJiKg1kekobDgweHb3jpH5n/NEZIwBsUvIezKWmVlVojjq7upTDccbo0SmJRQX1vXs6j/9a2GR2TCzS6CKSo0rNVaFS8DMzGZhYXFo+5nC2qqqJ+IWRMNHLnaXBpyLjTEuQbGLRk5nDh0OBvbYaq9pjMvPOVhLImkulxdP9amHzKy6FIq3dO1zLmEmVRiD4RPhpgqLQASbKjx8IjQGqiAi59Lu0h5rMiKy3CrOZztFUmJ2CTZXuVRmETCDGSIolXlzlV0CZhLRXKZgTaa1R1il4t/RDLNVkSDERF2mG9JkaXJNN2SiLkEIEWWmxXg29THQ4gR4/MuTIAhFlAje487NZHJMmqNNjsmdm4n3IIKqBoGdmn6e+ril2TQ0dOzk0VsgUpXm+o1Fd4UBTI2JTxGEEBEiZuZrt0dm5+tErCpL15/N28Dme6v7oygCyFoCMPtd52bVWBgLERHx7e1tT19f+fD5PpFZrgLArO8sTX59WuwYLJf6XOpFUqjaAMaqiogKs2lva3tff/Tg8XkiWvnXCkVA3326R5QpFwfyuTVEIcBE1tpsLpvx4p+9ufpg9AIg/3ha2lrb9jcf/itGVivY/gCPU1qE0ghf1wAAAABJRU5ErkJggg==",
    "chk_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABEklEQVR42tWUTUvDQBCG33d2g8mm9RNpkSIIvfn//4y3glBQEWmTtWB2xkMLGpK0CLn4sKed4WF22BnO5gsAAESEFDMD8YOBpJmqKo7iAXjvr2/v8iIIqADsV5wQQGG7WL+/rpvUDIq8yxb3S5CfcWtmaNVzqIpkKKehnD6vnpqm3+Uelo8+85vNmxkAU1Wz1tlf7mKdF4XLzmK1IdlTUSinVfXhJDs8pScHJMS5WFchlCJONXVzhGSrKSfgUEDwFziWyGjjiI7w30W0sZo9/FM6U3pSNSSK9TaESdIvMwOsy/5SUwrlJMZaNfWOiPPOX1ze5HmpqSEp4qQNSefc5PwK4Mt6NbRPOJsvRlkjHGuxfQM2DKN7xB/9fwAAAABJRU5ErkJggg==",
    "chk_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABG0lEQVR42tWUUUsCURCFz5m7ruveXVbyoQIJgnro//8iXyokUtSreXNnesgedN0lQYI+5vnjMJwZXt+MAQCgCCkwwxGkmZoqOkkAJElyNbrNfCGkAQcukoCafYTl+9vrrt61idywGo3vHn1ZqaqBBA8ADRQyLypfVmE505Zo7v7haeDLzSYAgMEawMxMP+M2ywakrMOCZFMkuR/GuBVxANs3QBEXY8x9KeKsuUdARAjDrzCczLIX4RyIC4msPfx5og7+u+hPlq1qXU08zHOyinvROszTtK9ao6uXplqnaboOS9X6ZC1d4npFUWUDr6oghceAFEo/y2PcTl8mrUeb+2K1mpPier39tZgBP0N8v5GwmE2fJx1vhJd6bF8fk5N+ipkqPwAAAABJRU5ErkJggg==",
    "chk_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACY0lEQVR42q2US08UURCFT9W93T09wxCVYCBRkOfKjZjIAiEmxkfiK5ooLtz5B+Sn6F9wyUKiYnwENRE2iAnRBVEZCRM3CokCM9PTffvecjEGxBmQhV9qeXKq6twHtbUfFhEAng6VCkSECJuIgIisjU0aASCimrgeLSK5bOvJ43e6Dg0pFQoEfyoJBLI2Wvo6PTN3txSt7ORFPT0Dty6Ptx/srlQtREB1EgGIwoz6trJ8f+JqubIKQr2Xunb+Xk/n0NrGGuAcrHPbSsQC1to0isotB9oIYaE4xazqjXRv5+kojrT2N3f5iySGHwDwoyjp6Tjle7nElOsXZM8LsUN+ImBGdz8bAyIApHVApBuKWcQ2GANghWokxwb16O3gxLCOY2GuRdO4KwO8lTzVOoMZ1Qq6+tTIOS+qSLHgmHeae8voN87BJDAGzEhT5PJ04bqvFJ5PmOKS9QPaqxErXLzhDw7rjXVxDldu+vtbaG4mff/ONuXJWeyOBkCMpIrufj46oABV2pDmfXSkj5c+uxcPTTYH5/BPGHDi4AcofHJPHxgAl0b9kbNeuSRPxhNW2CNMpAARQRDg7RvzbCKppT45nvz8IZ63LWMianjEALQxkfYyEIggl6fZ6TQ1ALC4YDMhbV9K0jQWSRtPtLg8FQZhmiYizlqXzcr8bDI/m/gZcc6JOIETcdYmYegXiq8TU274RNR6VOjtONPa0m6dYlLEOgi072sizayZNZNm5eWbst9XlidfjRkTNbyTyg/UwpdJojAMmlObxKYUx+U4KSe1MmVjKlF19cPHR49fju32jfyvj+0XKQVcGDOhHC4AAAAASUVORK5CYII=",
    "rad_off_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABoElEQVR42q1UXW/bMAw8Uo4sOx+OnaRdh+5t+/+/aMCAFQ3aJHacbInsRuIehOSltvuw3hMlUMfDkSLdf3kEAICIRCQEzAqA9+52E4IBRLdIRHRs5vmdSVImAuBF7Pm0r17bxuIjRFc5WK4ep1nu3FvbNM69AVBqlKTpZPrjWFfbzdOwpoiIAHz99j2OzaHeee+IgiA455rmxKxm2UIb8/z7ZxDeScQislg+GGOqcgMIsyIigAC6miVVuTFxslg+iEgo3EGkYzPN8npfMof370HMVNe72TzX2vQqyot75y7eX/pKha5579zFzYu7cOwgStJx21giHm4KEbetNUlKxJ2imFk55wbk3BDSej3CJ4G9d0qpDwcXQEjrNft8+qtjI+KHWUS81saeTyK+2+yqfFEqYo4GRIkIs1KR2pevfTPJbWOPdZXNC+8F6OQS7yXLFod91ba212wi2m3X1tq8WAF0/fECiIh47wDKi5VtzrvtemANqPFkBuDPoYyUnmXFSGuAACHi0ShOx5MkmRzr6mX9a7gfdNtHAP5njdBnLbZ/vHvwcIdSSKwAAAAASUVORK5CYII=",
    "rad_hov_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAABiUlEQVR42q2US3PiQAyEuzWD8QsDAbLUvi77///UnqgEglkc22tsaQ+u9QnjQ6KTakrVkj5NNb/svwMAQNLM+oTiAJh2w0ufPAg/ZGYWzMPVahdGiTgBoJ3W1XuevzZ/a0yFS9MMAInd87fn/c8wjgEaANA5HyVJttx456vyOiG0WCxJfv3xK1tum6Zubzc17SdU7brbTU0X2XoeRsU1JzkmJGb2tNmn6aosCwAUGapJUgRAWRZputps9mY2piVBEC7X26oqRWS0m0hdV8un7SwIx6jLerOjyORRTJXiVuttP+kdoTBetG37YHn837Nt2yhKyPtdxTtvqpPXJWlq4twoI3xSSNu1lGk5M6NQu24Udl1evfeTsGHmva+qdzO9D/t8ejXVSdgUMe3y87Gf7o5Q09SX8zGKYh1HrqphGF3ejremHoVN8u10KIo8jtP+vwwNzaw/aBynRZGfTocHNuCSNANQ/DkLJU4WPpgRBEHSOT+bByLucn55Ofx+jJGDHwH4iI3ws4ztH9SP24jQPk7uAAAAAElFTkSuQmCC",
    "rad_on_bg": "iVBORw0KGgoAAAANSUhEUgAAABgAAAASCAIAAADOjonJAAACq0lEQVR42q2UTW+UZRSG73M/zzvfYwpUZ4YZxsZWCQTQgoWYJmBISDDBBRhlY6LyH9DfwF8gLNAd7jAYdgZi/AzIQiIkFFKHlpGkoUJpeed93uccF5OwgCkbOeuT+1znPh/SaHYAAEKhWgRAumJSBzAIK6oRAMWpKWBYP/xQBTC1OL7hzT07Pms3pyvFcQBrg6XFf65dvf710vKtp2nrCUmzuQUCijuw76t3d35eKpZCgGoOgPRJgnSQXvnz7OXfTqlFM6yn5Wr1MRF+8sE3u3d8lGVhMEhVAyQaYp5nWTaAcGrivdfGp/+aOw9AZDSRq9bq+2e+nHn740crj0TEOQdhyCRGcZ50NNN0kLZbW4HC/MKPIm4kFDdtmJrZeeLx6hrpSIYMZuhOsjtJM4QMJEm3urq2d9eJjWOTZlGEI4g+PHSq03onhNQ5FzK82pSjnxZnDya79viJKde/qysP4b1ojOVK1VRu934gafYsFF9vz4aQkTSDczhyvNDuUhWqaHd55HjBOZhBKCHkW1p7vSuqqjxnFavlcdVcyJChM8FGi6ogQUIVjRY7EwwZSFG1Snmjd6XRHuElBVefLJHeVJMCFub1fl+HLEOu+31dmNekAFUjZe3JgzymwIgV4N+LPyVJQVVFECMunMsWezpsbbGnF85lMUIEppYk/m7/9zwORpot27e9/8Wx7yEws+H4ncfmLgHc62nMkRQwdJfkmW8PP/j3tgjN9Nnx0+dJUt36xmyapoB4LwCWl+zhsjkP56GqqrFer/38x+kbc9+JuOdVALh6fazX/6WxaXe7+VbIo8YcMJ/AeTNVVSVdvVa7eefyxUsnX3C3rlZ7BbAbc+dFSu3mdKVSFSkAFPHel8rlYtT467UzFy+dNNMXHK00mp2ndf7XG3lZj+0/HsdamivzZLoAAAAASUVORK5CYII=",
}


C = {
    "bg":      "#17181c",
    "card":    "#212329",
    "field":   "#2b2e36",
    "hover":   "#353945",
    "border":  "#3a3e4a",
    "text":    "#eceef2",
    "muted":   "#8d93a1",
    "accent":  "#8b7cf6",
    "accent2": "#a294ff",
    "accent_dim": "#5b4fc4",
    "green":   "#5ee29b",
    "stripe":  "#25272e",
    "red":     "#ff6b7a",
}


def pick_font():
    fams = set(tkfont.families())
    for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Inter", "Ubuntu", "DejaVu Sans"):
        if f in fams:
            return f
    return "TkDefaultFont"


def apply_theme(root):
    F = pick_font()
    root.configure(bg=C["bg"])
    # set the default fonts (not *Font, which would override every ttk style font)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=F, size=10)
        except tk.TclError:
            pass
    # dropdown lists inside file dialogs etc.
    root.option_add("*TCombobox*Listbox.background", C["field"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])

    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=C["bg"], foreground=C["text"], fieldbackground=C["field"],
                bordercolor=C["border"], lightcolor=C["border"], darkcolor=C["border"],
                troughcolor=C["card"], focuscolor=C["accent"], font=(F, 10),
                selectbackground=C["accent_dim"], selectforeground="#ffffff", insertcolor=C["text"])

    # frames & labels
    s.configure("TFrame", background=C["bg"])
    s.configure("Card.TFrame", background=C["bg"])        # rounded panel sits on the window color
    s.configure("CardIn.TFrame", background=C["card"])
    s.configure("TLabel", background=C["bg"], foreground=C["text"])
    s.configure("Card.TLabel", background=C["card"], foreground=C["text"])
    s.configure("CardTitle.TLabel", background=C["card"], foreground=C["text"], font=(F, 11, "bold"))
    s.configure("CardHint.TLabel", background=C["card"], foreground=C["muted"], font=(F, 9))
    s.configure("Muted.TLabel", background=C["bg"], foreground=C["muted"], font=(F, 9))
    s.configure("Title.TLabel", background=C["bg"], foreground=C["text"], font=(F, 18, "bold"))
    s.configure("Sub.TLabel", background=C["bg"], foreground=C["muted"], font=(F, 10))
    s.configure("Pill.TLabel", background=C["bg"], foreground=C["accent2"], font=(F, 9, "bold"), padding=(12, 5))
    s.configure("Summary.TLabel", background=C["bg"], foreground=C["muted"], font=(F, 10))
    s.configure("Warn.TLabel", background=C["bg"], foreground=C["red"], font=(F, 10))

    # buttons
    s.configure("TButton", background=C["bg"], foreground=C["text"], borderwidth=0,
                focusthickness=0, padding=(14, 7), relief="flat")
    s.map("TButton", background=[("active", C["bg"]), ("pressed", C["bg"])])
    s.configure("Accent.TButton", background=C["bg"], foreground="#ffffff", font=(F, 10, "bold"), padding=(20, 8))
    s.map("Accent.TButton", background=[("active", C["bg"]), ("pressed", C["bg"])])
    # same buttons, for use on top of a panel
    s.configure("Card.TButton", background=C["card"])
    s.map("Card.TButton", background=[("active", C["card"]), ("pressed", C["card"])])
    s.configure("CardAccent.TButton", background=C["card"], foreground="#ffffff", font=(F, 10, "bold"), padding=(20, 8))
    s.map("CardAccent.TButton", background=[("active", C["card"]), ("pressed", C["card"])])
    s.configure("Ghost.TButton", background=C["card"], foreground=C["muted"], padding=(10, 5))
    s.map("Ghost.TButton", background=[("active", C["card"]), ("pressed", C["card"])],
          foreground=[("active", C["text"])])

    # inputs
    s.configure("TEntry", background=C["card"], fieldbackground=C["field"], foreground=C["text"], borderwidth=1,
                bordercolor=C["field"], lightcolor=C["field"], darkcolor=C["field"], padding=(8, 5))
    s.map("TEntry", background=[("readonly", C["card"])],
          fieldbackground=[("readonly", C["field"])], bordercolor=[("focus", C["accent"]), ("readonly", C["field"])],
          lightcolor=[("focus", C["accent"]), ("readonly", C["field"])])
    s.configure("TEntry", padding=(10, 6))
    s.configure("TSpinbox", fieldbackground=C["field"], foreground=C["text"], background=C["field"],
                arrowcolor=C["text"], bordercolor=C["field"], lightcolor=C["field"], darkcolor=C["field"],
                padding=(6, 4), arrowsize=12)
    s.map("TSpinbox", bordercolor=[("focus", C["accent"])])

    for w in ("TCheckbutton", "TRadiobutton"):
        s.configure(w, background=C["card"], foreground=C["text"], indicatorbackground=C["field"],
                    indicatorforeground="#ffffff", indicatorrelief="flat", indicatormargin=(0, 0, 8, 0),
                    upperbordercolor=C["border"], lowerbordercolor=C["border"], focusthickness=0, padding=(0, 3))
        s.map(w, background=[("active", C["card"])],
              indicatorbackground=[("selected", C["accent"]), ("active", C["hover"])])
    s.configure("Bar.TCheckbutton", background=C["bg"])
    s.map("Bar.TCheckbutton", background=[("active", C["bg"])])

    # notebook
    s.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(0, 0, 0, 0),
                bordercolor=C["bg"], lightcolor=C["bg"], darkcolor=C["bg"])
    s.configure("TNotebook.Tab", background=C["bg"], foreground=C["muted"], padding=(20, 9),
                borderwidth=0, bordercolor=C["bg"], lightcolor=C["bg"], darkcolor=C["bg"], font=(F, 10, "bold"))
    s.map("TNotebook.Tab", background=[("selected", C["accent"]), ("active", C["field"])],
          foreground=[("selected", "#ffffff"), ("active", C["text"])],
          lightcolor=[("selected", C["accent"])], bordercolor=[("selected", C["accent"])],
          padding=[("selected", (20, 9))], expand=[("selected", (0, 0, 0, 0))])

    # tree
    s.configure("Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                rowheight=28, borderwidth=0, relief="flat")
    s.map("Treeview", background=[("selected", C["accent_dim"])], foreground=[("selected", "#ffffff")])
    s.configure("Treeview.Heading", background=C["field"], foreground=C["muted"], relief="flat",
                borderwidth=0, font=(F, 9, "bold"), padding=(8, 6))
    s.map("Treeview.Heading", background=[("active", C["hover"])])
    s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

    # scrollbar
    s.configure("Vertical.TScrollbar", background=C["field"], troughcolor=C["card"], bordercolor=C["card"],
                lightcolor=C["field"], darkcolor=C["field"], arrowcolor=C["muted"], gripcount=0, arrowsize=12)
    s.map("Vertical.TScrollbar", background=[("active", C["hover"])])
    s.configure("TSeparator", background=C["border"])
    round_corners(root, s, F)
    return F


def round_corners(root, s, F):
    """Swap the square ttk pieces for rounded images (9-slice: corners stay round at any size)."""
    im = {k: tk.PhotoImage(master=root, data=v) for k, v in IMG.items()}
    root._round_imgs = im  # keep references alive

    def el(name, normal, states=(), border=8, padding=0):
        # border = how much of each corner is kept round; padding = inner space (styles add their own)
        s.element_create(name, "image", im[normal], *[(st, im[k]) for st, k in states],
                         border=border, padding=padding, sticky="nsew")

    # panels
    el("Round.card", "card", border=12)
    s.layout("Card.TFrame", [("Round.card", {"sticky": "nsew"})])

    # buttons
    def button_layout(elem):
        return [(elem, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})]
    for where in ("bg", "cd"):
        el("Round.btn_" + where, "btn_n_" + where, [("pressed", "btn_p_" + where), ("active", "btn_h_" + where)])
        el("Round.acc_" + where, "acc_n_" + where, [("pressed", "acc_p_" + where), ("active", "acc_h_" + where)])
    el("Round.ghost", "ghost_n", [("pressed", "btn_p_cd"), ("active", "ghost_h")])
    s.layout("TButton", button_layout("Round.btn_bg"))
    s.layout("Card.TButton", button_layout("Round.btn_cd"))
    s.layout("Accent.TButton", button_layout("Round.acc_bg"))
    s.layout("CardAccent.TButton", button_layout("Round.acc_cd"))
    s.layout("Ghost.TButton", button_layout("Round.ghost"))
    s.map("TButton", foreground=[("disabled", C["muted"])])

    # text boxes
    el("Round.entry", "entry_n", [("focus", "entry_f")], border=7)
    s.layout("TEntry", [("Round.entry", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])

    # counter pill
    el("Round.pill", "pill", border=11)
    s.layout("Pill.TLabel", [("Round.pill", {"sticky": "nsew", "children": [
        ("Label.padding", {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})]})])

    # tabs
    el("Round.tab", "tab_n", [("selected", "tab_s"), ("active", "tab_h")], border=9)
    s.layout("TNotebook.Tab", [("Round.tab", {"sticky": "nsew", "children": [
        ("Notebook.padding", {"sticky": "nsew", "children": [("Notebook.label", {"sticky": ""})]})]})])
    s.layout("Tab.TButton", button_layout("Round.tab"))
    s.configure("Tab.TButton", background=C["bg"], foreground=C["muted"], font=(F, 10, "bold"), padding=(20, 7))
    s.map("Tab.TButton", background=[("active", C["bg"]), ("pressed", C["bg"])],
          foreground=[("selected", "#ffffff"), ("active", C["text"])])
    s.configure("TNotebook", tabmargins=(0, 0, 0, 0))
    s.configure("TNotebook.Tab", padding=(20, 7))
    s.map("TNotebook.Tab", padding=[("selected", (20, 7))])

    # checkboxes and radio buttons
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
    tree.tag_configure("changed", foreground=C["green"])
    tree.tag_configure("stripe", background=C["stripe"])
    tree.tag_configure("folder", font=(pick_font(), 10, "bold"))
    tree.tag_configure("empty", foreground=C["muted"])
    tree.tag_configure("missing", foreground=C["red"])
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


# ---------------------------------------------------------------- main window
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("tidy")
        h = min(900, self.winfo_screenheight() - 90)
        self.geometry(f"1000x{h}")
        self.minsize(860, 680)
        apply_theme(self)
        self.undo_log = []  # (src, dst, was_copy)

        head = ttk.Frame(self, padding=(22, 16, 22, 6))
        head.pack(fill="x")
        ttk.Label(head, text="tidy", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="Rename files and folders, or sort files into folders",
                  style="Sub.TLabel").pack(side="left", padx=14, pady=(6, 0))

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
        self.bind("<Activate>", lambda e: self.current_tab().refresh_if_changed() if e.widget is self else None)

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
        self.status.config(text="✓  " + msg.splitlines()[0])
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
        self.status.config(text="↶  " + msg)
        messagebox.showinfo("Undone", msg)


if __name__ == "__main__":
    App().mainloop()
