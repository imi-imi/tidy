"""Automatic checks for tidy's rename and grouping logic.

Run from the repo folder:  python -m unittest discover tests
No installs needed. GitHub runs these on every pull request.
"""
import os
import shutil
import sys
import tempfile
import types
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

try:
    import tkinter  # noqa: F401
except ImportError:  # some Pythons come without tkinter; the logic tested here doesn't need it
    for m in ("tkinter", "tkinter.font", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"):
        sys.modules[m] = types.ModuleType(m)
    tk = sys.modules["tkinter"]
    tk.Tk = tk.Toplevel = object
    sys.modules["tkinter.ttk"].Frame = object
    for sub in ("font", "ttk", "filedialog", "messagebox"):
        setattr(tk, sub, sys.modules["tkinter." + sub])

import tidy  # noqa: E402


def rules(pre="", suf="", find="", repl=""):
    return {"pre": pre, "suf": suf, "find": find, "repl": repl}


class RenameTests(unittest.TestCase):
    def test_suffix_goes_before_extension(self):
        self.assertEqual(tidy.rename_file("Barrel.fbx", rules(suf="_LOD0")), "Barrel_LOD0.fbx")

    def test_prefix(self):
        self.assertEqual(tidy.rename_file("Barrel.fbx", rules(pre="SM_")), "SM_Barrel.fbx")

    def test_prefix_not_added_twice(self):
        self.assertEqual(tidy.rename_file("SM_Barrel.fbx", rules(pre="SM_")), "SM_Barrel.fbx")

    def test_find_replace_ignores_case(self):
        self.assertEqual(tidy.rename_file("Barrel_OLD.fbx", rules(find="_old", repl="_new")), "Barrel_new.fbx")

    def test_name_never_becomes_empty(self):
        self.assertEqual(tidy.rename_file("Barrel.fbx", rules(find="Barrel")), "Barrel.fbx")

    def test_no_rules_no_change(self):
        self.assertEqual(tidy.rename_file("Barrel.fbx", rules()), "Barrel.fbx")


class GroupingTests(unittest.TestCase):
    def test_groups_by_shared_name(self):
        groups = tidy.group_similar(["SM_Barrel_01.fbx", "T_Barrel_Normal.png", "SM_Crate_02.fbx"],
                                    1, ["SM_", "T_"])
        self.assertEqual(sorted(groups), ["Barrel", "Crate"])
        self.assertEqual(sorted(groups["Barrel"]), ["SM_Barrel_01.fbx", "T_Barrel_Normal.png"])

    def test_lone_file_drops_version_number(self):
        self.assertEqual(list(tidy.group_similar(["Rock_v02.fbx"])), ["Rock"])

    def test_group_by_prefix_list(self):
        groups, left = tidy.group_by_prefix_list(["Prop_Barrel.fbx", "Env_Rock.fbx", "x.txt"], ["Prop_", "Env_"])
        self.assertEqual(groups, {"Prop": ["Prop_Barrel.fbx"], "Env": ["Env_Rock.fbx"]})
        self.assertEqual(left, ["x.txt"])


class RemapTests(unittest.TestCase):
    def test_follows_renamed_folder(self):
        old = os.path.join("a", "Props", "Barrel.fbx")
        pairs = [(os.path.join("a", "Props"), os.path.join("a", "SM_Props"))]
        self.assertEqual(tidy.remap_path(old, pairs), os.path.join("a", "SM_Props", "Barrel.fbx"))


class SafeNameTests(unittest.TestCase):
    def test_bad_characters_become_underscore(self):
        self.assertEqual(tidy.rename_file("Rock.fbx", rules(suf=":LOD0")), "Rock_LOD0.fbx")
        self.assertEqual(tidy.rename_file("Rock.fbx", rules(pre="a/b?")), "a_b_Rock.fbx")

    def test_reserved_windows_name(self):
        self.assertEqual(tidy.rename_file("Rock.fbx", rules(find="Rock", repl="CON")), "_CON.fbx")

    def test_folder_names(self):
        self.assertEqual(tidy.safe_folder_name("Props: Old "), "Props_ Old")
        self.assertEqual(tidy.safe_folder_name("..."), "Folder")


class _Quiet:
    def config(self, **_):
        pass


class _FakeApp:
    """Just enough of the window for App.execute to run without showing anything."""
    undo_btn = status = _Quiet()
    tabs = ()


class ClashTests(unittest.TestCase):
    """The preview's clash warning must match what really happens on disk."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._showinfo = getattr(tidy.messagebox, "showinfo", None)
        tidy.messagebox.showinfo = lambda *a, **k: None

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self._showinfo:
            tidy.messagebox.showinfo = self._showinfo

    def check(self, files, moves, copying=False):
        p = lambda n: os.path.join(self.dir, *n.split("/"))
        for f in files:
            os.makedirs(os.path.dirname(p(f)), exist_ok=True)
            open(p(f), "w").close()
        plan = [(p(a), p(b)) for a, b in moves]
        clashes = tidy.find_clashes(plan, copying)
        app = _FakeApp()
        tidy.App.execute(app, plan, copying)
        actual = {src: dst for src, dst, _ in app.undo_log}
        self.assertEqual({src: clashes.get(src, dst) for src, dst in plan}, actual)
        return {os.path.basename(k): os.path.relpath(v, self.dir).replace(os.sep, "/") for k, v in clashes.items()}

    def test_existing_file(self):
        self.assertEqual(self.check(["Barrel.fbx", "Barrel_old.fbx"], [("Barrel_old.fbx", "Barrel.fbx")]),
                         {"Barrel_old.fbx": "Barrel (1).fbx"})

    def test_two_files_same_new_name(self):
        self.assertEqual(self.check(["a_x.txt", "a_y.txt"], [("a_x.txt", "a.txt"), ("a_y.txt", "a.txt")]),
                         {"a_y.txt": "a (1).txt"})

    def test_name_freed_earlier_in_the_run(self):
        self.assertEqual(self.check(["A.txt", "B.txt"], [("B.txt", "C.txt"), ("A.txt", "B.txt")]), {})

    def test_create_folders_same_file_name(self):
        moves = [("x/Barrel.fbx", "Barrel/Barrel.fbx"), ("y/Barrel.fbx", "Barrel/Barrel.fbx")]
        self.assertEqual(self.check(["x/Barrel.fbx", "y/Barrel.fbx"], moves),
                         {"Barrel.fbx": "Barrel/Barrel (1).fbx"})

    def test_case_only_rename_is_not_a_clash(self):
        self.assertEqual(self.check(["rock.fbx"], [("rock.fbx", "Rock.fbx")]), {})

    def test_no_clash(self):
        self.assertEqual(self.check(["Rock.fbx"], [("Rock.fbx", "Rock_LOD0.fbx")]), {})


class PresetTests(unittest.TestCase):
    def test_save_load_delete(self):
        settings = {"view": "dark"}
        tidy.save_preset(settings, "Textures", rules(pre="T_"))
        tidy.save_preset(settings, "a meshes", rules(pre="SM_", suf="_LOD0"))
        self.assertEqual(tidy.preset_names(settings), ["a meshes", "Textures"])
        self.assertEqual(settings["presets"][0]["rules"], rules(pre="SM_", suf="_LOD0"))
        tidy.delete_preset(settings, "Textures")
        self.assertEqual(tidy.preset_names(settings), ["a meshes"])
        self.assertEqual(settings["view"], "dark")

    def test_same_name_replaces(self):
        settings = {}
        tidy.save_preset(settings, "Textures", rules(pre="T_"))
        tidy.save_preset(settings, "textures", rules(pre="TX_"))
        self.assertEqual(len(settings["presets"]), 1)
        self.assertEqual(settings["presets"][0]["rules"]["pre"], "TX_")

    def test_saved_to_settings_file(self):
        d = tempfile.mkdtemp()
        old = tidy.settings_path
        tidy.settings_path = lambda: os.path.join(d, "tidy", "settings.json")
        try:
            settings = tidy.load_settings()
            tidy.save_preset(settings, "Mine", rules(find="_Rough", repl="_Roughness"))
            tidy.save_settings(settings)
            self.assertEqual(tidy.preset_names(tidy.load_settings()), ["Mine"])
        finally:
            tidy.settings_path = old
            shutil.rmtree(d, ignore_errors=True)


class VersionTests(unittest.TestCase):
    def test_app_version_matches_version_file(self):
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
            self.assertEqual(tidy.APP_VERSION, f.read().strip(),
                             "Update APP_VERSION in tidy.py to match the VERSION file")


if __name__ == "__main__":
    unittest.main()
