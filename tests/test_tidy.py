"""Automatic checks for tidy's rename and grouping logic.

Run from the repo folder:  python -m unittest discover tests
No installs needed. GitHub runs these on every pull request.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

try:
    import tkinter  # noqa: F401
except ImportError:  # some Pythons come without tkinter; the logic tested here doesn't need it
    for m in ("tkinter", "tkinter.font", "tkinter.ttk", "tkinter.filedialog"):
        sys.modules[m] = types.ModuleType(m)
    tk = sys.modules["tkinter"]
    tk.Tk = tk.Toplevel = object
    sys.modules["tkinter.ttk"].Frame = object
    for sub in ("font", "ttk", "filedialog"):
        setattr(tk, sub, sys.modules["tkinter." + sub])

import tidy  # noqa: E402


def rules(pre="", suf="", find="", repl="", types="", all="", num="", order=""):
    return {"pre": pre, "suf": suf, "find": find, "repl": repl, "types": types, "all": all, "num": num, "order": order}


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


def case_sensitive(folder):
    """True if this folder's disk tells barrel.txt and BARREL.txt apart (Linux; Windows and Macs usually don't)."""
    probe = os.path.join(folder, "case_probe.txt")
    open(probe, "w").close()
    try:
        return not os.path.exists(os.path.join(folder, "CASE_PROBE.TXT"))
    finally:
        os.remove(probe)


class ClashTests(unittest.TestCase):
    """The preview's clash warning must match what really happens on disk."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def check(self, files, moves, copying=False):
        p = lambda n: os.path.join(self.dir, *n.split("/"))
        for f in files:
            os.makedirs(os.path.dirname(p(f)), exist_ok=True)
            open(p(f), "w").close()
        plan = [(p(a), p(b)) for a, b in moves]
        clashes = tidy.find_clashes(plan, copying)
        log, _errors, _stopped = tidy.run_plan(plan, copying)
        actual = {src: dst for src, dst, _ in log}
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

    def test_case_only_rename_keeps_the_other_file(self):
        """On a disk that tells capitals apart, img_1.jpg -> IMG_1.jpg must not replace a separate IMG_1.jpg."""
        if not case_sensitive(self.dir):
            self.skipTest("this disk doesn't tell capitals apart, so the two files can't both exist")
        for name, text in (("img_1.jpg", "lower"), ("IMG_1.jpg", "upper")):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write(text)
        self.assertEqual(self.check([], [("img_1.jpg", "IMG_1.jpg")]), {"img_1.jpg": "IMG_1 (1).jpg"})
        contents = {}
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name)) as f:
                contents[name] = f.read()
        self.assertEqual(contents, {"IMG_1.jpg": "upper", "IMG_1 (1).jpg": "lower"})

    def test_no_clash(self):
        self.assertEqual(self.check(["Rock.fbx"], [("Rock.fbx", "Rock_LOD0.fbx")]), {})


class UpdateCheckTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(tidy.version_tuple("v1.3.1"), (1, 3, 1))
        self.assertTrue(tidy.newer_release(("1.4.0", "u"), "1.3.1"))
        self.assertTrue(tidy.newer_release(("1.3.10", "u"), "1.3.9"))
        self.assertIsNone(tidy.newer_release(("1.3.1", "u"), "1.3.1"))
        self.assertIsNone(tidy.newer_release(("1.2.0", "u"), "1.3.1"))
        self.assertIsNone(tidy.newer_release(None, "1.3.1"))

    def test_offline_is_silent(self):
        import urllib.request
        real = urllib.request.urlopen
        def fail(*a, **k):
            raise OSError("no network")
        urllib.request.urlopen = fail
        try:
            self.assertIsNone(tidy.fetch_latest(timeout=1))
        finally:
            urllib.request.urlopen = real


class FileTypeFilterTests(unittest.TestCase):
    def test_all_files_comes_first_on_windows(self):
        with mock.patch.object(tidy, "IS_MAC", False):
            self.assertEqual(tidy.file_types()[0], ("All files", "*"))

    def test_mac_has_no_filter_so_any_file_can_be_picked(self):
        # Tk on Mac only lets you pick files that match the listed types, so PDFs were greyed out.
        with mock.patch.object(tidy, "IS_MAC", True):
            self.assertEqual(tidy.file_types(), [])


class FolderListingTests(unittest.TestCase):
    def test_files_in_folder_skips_hidden_and_junk(self):
        d = tempfile.mkdtemp()
        try:
            for n in ("a.fbx", "b.png", ".hidden", "Thumbs.db", os.path.join("sub", "c.tga")):
                os.makedirs(os.path.dirname(os.path.join(d, n)), exist_ok=True)
                open(os.path.join(d, n), "w").close()
            names = lambda ps: sorted(os.path.relpath(p, d).replace(os.sep, "/") for p in ps)
            self.assertEqual(names(tidy.files_in_folder(d)), ["a.fbx", "b.png"])
            self.assertEqual(names(tidy.files_in_folder(d, recursive=True)), ["a.fbx", "b.png", "sub/c.tga"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


@unittest.skipUnless(os.name == "nt", "Windows only")
class DragDropTests(unittest.TestCase):
    """Fake a File Explorer drop (a real WM_DROPFILES message) onto the real window."""

    def drop(self, app, paths):
        import ctypes
        from ctypes import wintypes
        k32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = (ctypes.c_void_p,)
        k32.GlobalUnlock.argtypes = (ctypes.c_void_p,)
        user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        names = ("\0".join(paths) + "\0\0").encode("utf-16-le")
        header = (20).to_bytes(4, "little") + bytes(8) + bytes(4) + (1).to_bytes(4, "little")  # DROPFILES, wide
        data = header + names
        h = k32.GlobalAlloc(0x0042, len(data))
        ptr = k32.GlobalLock(h)
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(h)
        user32.PostMessageW(app.winfo_id(), 0x0233, h, 0)
        import time
        end = time.time() + 2  # tidy picks up drops on a 150 ms timer
        while time.time() < end:
            app.update()
            time.sleep(0.02)

    def test_drop_files_and_folder(self):
        d = tempfile.mkdtemp()
        app = tidy.App()
        try:
            for n in ("Barrel.fbx", "Crate.fbx", os.path.join("tex", "T_Barrel.png")):
                os.makedirs(os.path.dirname(os.path.join(d, n)), exist_ok=True)
                open(os.path.join(d, n), "w").close()
            # tidy opens on Home, where a drop asks which tool to use instead of loading anything
            self.drop(app, [os.path.join(d, "Barrel.fbx"), os.path.join(d, "tex")])
            self.assertEqual(app.files_tab.items, [])
            app.home.menu.close()
            app.show_tab(0)
            self.drop(app, [os.path.join(d, "Barrel.fbx"), os.path.join(d, "tex")])
            got = sorted(os.path.basename(p) for p in app.files_tab.items)
            self.assertEqual(got, ["Barrel.fbx", "T_Barrel.png"])
            app.show_tab(1)  # Rename Folders takes only folders
            self.drop(app, [os.path.join(d, "Crate.fbx"), os.path.join(d, "tex")])
            self.assertEqual([os.path.basename(p) for p in app.folders_tab.items], ["tex"])
        finally:
            app.destroy()
            shutil.rmtree(d, ignore_errors=True)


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


class SettingsFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = tidy.settings_path
        self.path = os.path.join(self.dir, "tidy", "settings.json")
        tidy.settings_path = lambda: self.path

    def tearDown(self):
        tidy.settings_path = self.old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_two_windows_keep_each_others_presets(self):
        a, b = tidy.load_settings(), tidy.load_settings()  # two tidy windows open
        tidy.update_settings(a, lambda s: tidy.save_preset(s, "From A", rules(pre="A_")))
        tidy.update_settings(b, lambda s: tidy.save_preset(s, "From B", rules(pre="B_")))
        tidy.update_settings(a, lambda s: s.update(view="dark"))  # A closes later
        self.assertEqual(tidy.preset_names(tidy.load_settings()), ["From A", "From B"])

    def test_damaged_file_falls_back_to_backup(self):
        s = {}
        tidy.update_settings(s, lambda d: tidy.save_preset(d, "Keep me", rules(pre="K_")))
        tidy.update_settings(s, lambda d: d.update(view="light"))  # second save makes the backup
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('{"presets": [')  # half-written file
        self.assertEqual(tidy.preset_names(tidy.load_settings()), ["Keep me"])
        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(self.path), "settings.damaged.json")))

    def test_bad_presets_are_skipped(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"presets": [{"rules": {}}, "junk", {"name": "Good", "rules": {}}]}, f)
        self.assertEqual(tidy.preset_names(tidy.load_settings()), ["Good"])


class UndoHelperTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_undo_never_moves_into_a_new_folder_with_the_old_name(self):
        old, new = os.path.join(self.dir, "Props"), os.path.join(self.dir, "Props_old")
        os.mkdir(new)
        os.mkdir(old)  # a new folder took the old name after the rename
        with self.assertRaises(FileExistsError):
            tidy.move_back(new, old)
        self.assertEqual(os.listdir(old), [])
        self.assertTrue(os.path.isdir(new))

    def test_case_only_rename_puts_name_back_if_it_fails(self):
        src = os.path.join(self.dir, "barrel.fbx")
        open(src, "w").close()
        real = os.rename
        calls = []

        def flaky(a, b):
            calls.append(b)
            if len(calls) == 2:
                raise PermissionError("file is open")
            real(a, b)
        tidy.os.rename = flaky
        try:
            with self.assertRaises(PermissionError):
                tidy.rename_case_only(src, os.path.join(self.dir, "Barrel.fbx"))
        finally:
            tidy.os.rename = real
        self.assertEqual(os.listdir(self.dir), ["barrel.fbx"])

    def test_case_only_rename_works(self):
        src, dst = os.path.join(self.dir, "barrel.fbx"), os.path.join(self.dir, "Barrel.fbx")
        with open(src, "w") as f:
            f.write("mesh")
        self.assertTrue(tidy.is_case_only_rename(src, dst))
        tidy.rename_case_only(src, dst)
        self.assertEqual(os.listdir(self.dir), ["Barrel.fbx"])
        with open(dst) as f:
            self.assertEqual(f.read(), "mesh")

    def test_case_only_rename_never_replaces_another_file(self):
        if not case_sensitive(self.dir):
            self.skipTest("this disk doesn't tell capitals apart, so the two files can't both exist")
        src, dst = os.path.join(self.dir, "barrel.fbx"), os.path.join(self.dir, "Barrel.fbx")
        for path, text in ((src, "lower"), (dst, "upper")):
            with open(path, "w") as f:
                f.write(text)
        self.assertFalse(tidy.is_case_only_rename(src, dst))
        with self.assertRaises(FileExistsError):
            tidy.rename_case_only(src, dst)
        self.assertEqual(sorted(os.listdir(self.dir)), ["Barrel.fbx", "barrel.fbx"])
        with open(dst) as f:
            self.assertEqual(f.read(), "upper")


class UndoStepsTests(unittest.TestCase):
    """Undo runs as a background job: it puts moves back, sends copies to the Trash, and can be cancelled."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.trash = os.path.join(self.dir, "_trash")
        os.mkdir(self.trash)
        self._move_to_trash = tidy.move_to_trash
        tidy.move_to_trash = self.fake_trash
        self.trash_works = True

    def tearDown(self):
        tidy.move_to_trash = self._move_to_trash
        shutil.rmtree(self.dir, ignore_errors=True)

    def fake_trash(self, path):
        if not self.trash_works:
            raise OSError("This drive has no Recycle Bin")
        shutil.move(path, os.path.join(self.trash, os.path.basename(path)))

    def p(self, name):
        return os.path.join(self.dir, *name.split("/"))

    def make(self, name, text="data"):
        os.makedirs(os.path.dirname(self.p(name)), exist_ok=True)
        with open(self.p(name), "w") as f:
            f.write(text)

    def read(self, name):
        with open(self.p(name)) as f:
            return f.read()

    def run_and_undo(self, plan, copying=False, stop=None):
        log, errors, _ = tidy.run_plan([(self.p(a), self.p(b)) for a, b in plan], copying)
        self.assertEqual(errors, [])
        return log, tidy.undo_steps(log, stop)

    def test_moves_go_back_and_the_made_folder_goes(self):
        self.make("Barrel_01.fbx")
        self.make("Barrel_02.fbx")
        log, (restored, left, errors, stopped) = self.run_and_undo(
            [("Barrel_01.fbx", "Barrel/Barrel_01.fbx"), ("Barrel_02.fbx", "Barrel/Barrel_02.fbx")])
        self.assertEqual((left, errors, stopped), ([], [], False))
        self.assertEqual(sorted(os.listdir(self.dir)), ["Barrel_01.fbx", "Barrel_02.fbx", "_trash"])
        self.assertEqual(sorted(restored), sorted((dst, src) for src, dst, _c in log))

    def test_copies_go_to_the_trash_not_deleted_for_good(self):
        self.make("rock.fbx", "mesh")
        _log, (restored, left, errors, _stopped) = self.run_and_undo([("rock.fbx", "Rock/rock.fbx")], copying=True)
        self.assertEqual((restored, left, errors), ([], [], []))
        self.assertEqual(os.listdir(self.trash), ["rock.fbx"])  # can still be got back
        self.assertFalse(os.path.exists(self.p("Rock")))
        self.assertEqual(self.read("rock.fbx"), "mesh")  # the original is untouched

    def test_no_trash_deletes_only_an_unchanged_copy(self):
        self.trash_works = False  # like a USB stick
        self.make("same.png", "pixels")
        self.make("edited.png", "pixels")
        log, _errors, _ = tidy.run_plan([(self.p("same.png"), self.p("out/same.png")),
                                         (self.p("edited.png"), self.p("out/edited.png"))], copying=True)
        with open(self.p("out/edited.png"), "w") as f:
            f.write("painted over after copying")
        _restored, left, errors, _stopped = tidy.undo_steps(log)
        self.assertEqual(left, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("edited.png", errors[0])
        self.assertEqual(os.listdir(self.p("out")), ["edited.png"])  # the changed copy was kept
        self.assertEqual(self.read("out/edited.png"), "painted over after copying")

    def test_copy_already_gone_counts_as_undone(self):
        self.make("a.txt")
        log, _errors, _ = tidy.run_plan([(self.p("a.txt"), self.p("b.txt"))], copying=True)
        os.remove(self.p("b.txt"))
        self.assertEqual(tidy.undo_steps(log), ([], [], [], False))

    def test_cancel_stops_between_items_and_keeps_the_rest_for_later(self):
        for n in ("a", "b", "c"):
            self.make(n + ".txt")
        plan = [(self.p(n + ".txt"), self.p(n + "_new.txt")) for n in ("a", "b", "c")]
        log, _errors, _ = tidy.run_plan(plan)
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 1  # let one item go back, then press Cancel
        restored, left, errors, stopped = tidy.undo_steps(log, stop)
        self.assertTrue(stopped)
        self.assertEqual(errors, [])
        self.assertEqual(restored, [(self.p("c_new.txt"), self.p("c.txt"))])  # newest first
        self.assertEqual(left, log[:2])  # Undo again finishes these
        self.assertEqual(tidy.undo_steps(left)[1:], ([], [], False))
        self.assertEqual(sorted(os.listdir(self.dir)), ["_trash", "a.txt", "b.txt", "c.txt"])

    def test_taken_old_name_is_reported_not_replaced(self):
        self.make("Props.txt", "old")
        log, _errors, _ = tidy.run_plan([(self.p("Props.txt"), self.p("Props_v2.txt"))])
        self.make("Props.txt", "someone made a new one")
        restored, left, errors, stopped = tidy.undo_steps(log)
        self.assertEqual((restored, left, stopped), ([], [], False))
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.read("Props.txt"), "someone made a new one")
        self.assertEqual(self.read("Props_v2.txt"), "old")


class VersionTests(unittest.TestCase):
    def test_app_version_matches_version_file(self):
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
            self.assertEqual(tidy.APP_VERSION, f.read().strip(),
                             "Update APP_VERSION in tidy.py to match the VERSION file")


if __name__ == "__main__":
    unittest.main()


class TypePrefixAndDateTests(unittest.TestCase):
    TYPES = "SM_ .fbx .obj, T_ .png .tga"

    def test_parse_type_prefixes(self):
        self.assertEqual(tidy.parse_type_prefixes("SM_ .fbx obj, T_ .PNG, lonely"),
                         {".fbx": "SM_", ".obj": "SM_", ".png": "T_"})

    def test_prefix_by_type(self):
        self.assertEqual(tidy.rename_file("Barrel.fbx", rules(types=self.TYPES)), "SM_Barrel.fbx")
        self.assertEqual(tidy.rename_file("Barrel_Normal.PNG", rules(types=self.TYPES)), "T_Barrel_Normal.PNG")
        self.assertEqual(tidy.rename_file("Barrel.wav", rules(types=self.TYPES)), "Barrel.wav")

    def test_frame_numbers_stay_at_the_end(self):
        self.assertEqual(tidy.rename_file("AGM_067_0010_plate.1001.exr", rules(suf="_v001")),
                         "AGM_067_0010_plate_v001.1001.exr")
        self.assertEqual(tidy.rename_file("Barrel.0001.png", rules(pre="T_")), "T_Barrel.0001.png")
        self.assertEqual(tidy.rename_file("Barrel_v001.nk", rules(suf="_v001")), "Barrel_v001.nk")

    def test_prefix_by_type_skips_files_that_have_it(self):
        self.assertEqual(tidy.rename_file("SM_Barrel.fbx", rules(types=self.TYPES)), "SM_Barrel.fbx")
        self.assertEqual(tidy.rename_file("sm_Barrel.fbx", rules(types=self.TYPES)), "sm_Barrel.fbx")

    def test_date_uses_the_files_date(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "IMG_0042.CR3")
            open(p, "w").close()
            stamp = 1773489600  # 2026-03-14 12:00 UTC
            os.utime(p, (stamp, stamp))
            day = tidy.time.strftime("%Y-%m-%d", tidy.time.localtime(stamp))
            r = rules(pre="{date}_", find="IMG_")
            self.assertEqual(tidy.rename_file("IMG_0042.CR3", r, p), f"{day}_0042.CR3")
            # running it again doesn't add the date twice
            self.assertEqual(tidy.rename_file(f"{day}_0042.CR3", r, p), f"{day}_0042.CR3")
        finally:
            shutil.rmtree(d)



def exif_block(taken="2024:07:21 18:30:05", saved="2025:01:01 10:00:00", order="<"):
    """A small Exif (TIFF) block like a camera writes: DateTime in the first tag folder,
    DateTimeOriginal in the Exif folder it points to."""
    import struct
    head = (b"II" if order == "<" else b"MM") + struct.pack(order + "HI", 42, 8)
    ifd0_at, exif_at = 8, 8 + 2 + 2 * 12 + 4
    text_at = exif_at + 2 + 12 + 4
    ifd0 = struct.pack(order + "H", 2)
    ifd0 += struct.pack(order + "HHII", 0x0132, 2, 20, text_at)            # DateTime
    ifd0 += struct.pack(order + "HHII", 0x8769, 4, 1, exif_at) + b"\0" * 4  # pointer to the Exif folder
    exif = struct.pack(order + "H", 1) + struct.pack(order + "HHII", 0x9003, 2, 20, text_at + 20) + b"\0" * 4
    return head + ifd0 + exif + saved.encode() + b"\0" + taken.encode() + b"\0"


class DateTakenTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        tidy._taken_cache.clear()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, name, data, stamp=1773489600):  # file date 2026-03-14
        p = os.path.join(self.dir, name)
        with open(p, "wb") as f:
            f.write(data)
        os.utime(p, (stamp, stamp))
        return p

    def jpeg(self, name, block):
        app1 = b"Exif\0\0" + block
        import struct
        return self.write(name, b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
                          + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + b"\xff\xda\x00\x02")

    def test_reads_date_taken_from_jpeg(self):
        self.assertEqual(tidy.date_taken(self.jpeg("IMG_1.jpg", exif_block())), "2024-07-21")
        self.assertEqual(tidy.date_taken(self.jpeg("IMG_2.jpg", exif_block(order=">"))), "2024-07-21")

    def test_reads_tiff_based_raw_files(self):
        self.assertEqual(tidy.date_taken(self.write("DSC_1.NEF", exif_block() + b"\0" * 64)), "2024-07-21")

    def test_finds_exif_inside_other_files(self):
        # HEIC/PNG/CR3 keep an Exif block somewhere near the start
        heic = self.write("IMG_1.HEIC", b"\0\0\0\x18ftypheic" + b"\0" * 900 + b"Exif\0\0" + exif_block())
        cr3 = self.write("IMG_2.CR3", b"\0\0\0\x18ftypcrx " + b"\0" * 300 + b"CMT2" + exif_block())
        self.assertEqual(tidy.date_taken(heic), "2024-07-21")
        self.assertEqual(tidy.date_taken(cr3), "2024-07-21")

    def test_no_exif_or_broken_exif_gives_none(self):
        self.assertIsNone(tidy.date_taken(self.write("plain.jpg", b"\xff\xd8\xff\xda")))
        self.assertIsNone(tidy.date_taken(self.write("broken.jpg", b"\xff\xd8\xff\xe1\xff\xffExif\0\0MM\0*\xff\xff")))
        self.assertIsNone(tidy.date_taken(self.write("empty.jpg", b"")))
        self.assertIsNone(tidy.date_taken(os.path.join(self.dir, "gone.jpg")))

    def test_date_from_choices(self):
        p = self.jpeg("IMG_0042.jpg", exif_block())
        r = rules(pre="{date}_", find="IMG_")
        modified = tidy.time.strftime("%Y-%m-%d", tidy.time.localtime(1773489600))
        today = tidy.time.strftime("%Y-%m-%d")
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", r, p), "2024-07-21_0042.jpg")  # Date taken is the default
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", r, p, "modified"), f"{modified}_0042.jpg")
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", r, p, "today"), f"{today}_0042.jpg")

    def test_date_created_and_missing_count(self):
        p = self.jpeg("IMG_0042.jpg", exif_block())
        clip = self.write("clip.mov", b"no exif here")
        r = rules(pre="{date}_")
        created = tidy.file_created(p)
        self.assertRegex(created, r"^\d{4}-\d\d-\d\d$")
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", r, p, "created"), f"{created}_IMG_0042.jpg")
        self.assertEqual(tidy.missing_date_taken([p, clip], r, "taken"), 1)
        self.assertEqual(tidy.missing_date_taken([p, clip], r, "modified"), 0)  # only counts with Date taken
        self.assertEqual(tidy.missing_date_taken([p, clip], rules(pre="x_"), "taken"), 0)  # only when {date} is used

    def test_date_taken_falls_back_to_date_modified(self):
        p = self.write("clip.mov", b"no exif here")
        modified = tidy.time.strftime("%Y-%m-%d", tidy.time.localtime(1773489600))
        self.assertEqual(tidy.rename_file("clip.mov", rules(pre="{date}_"), p, "taken"), f"{modified}_clip.mov")

class TypeDropdownTests(unittest.TestCase):
    def test_ticks_round_trip_as_preset_text(self):
        m = {".png": "T_", ".fbx": "SM_", ".obj": "SM_", ".sbsar": "M_"}
        text = tidy.join_type_prefixes(m)
        self.assertEqual(text, "SM_ .fbx .obj, T_ .png, M_ .sbsar")
        self.assertEqual(tidy.parse_type_prefixes(text), m)

    def test_typed_prefixes_are_kept(self):
        m = tidy.parse_type_prefixes("SK_ .fbx, T_ .png")
        self.assertEqual(tidy.join_type_prefixes(m), "T_ .png, SK_ .fbx")

    def test_none_ticked_is_off(self):
        self.assertEqual(tidy.join_type_prefixes({}), "")


class RenameAllTests(unittest.TestCase):
    """Rename all: every name becomes one base name plus a number."""
    setUp, tearDown = DateTakenTests.setUp, DateTakenTests.tearDown
    write, jpeg = DateTakenTests.write, DateTakenTests.jpeg

    def test_base_name_and_number(self):
        r = rules(all="BirthdayParty")
        self.assertEqual(tidy.rename_file("IMG_4410.JPG", r, n=1, total=3), "BirthdayParty_001.JPG")
        self.assertEqual(tidy.rename_file("random (2).jpeg", r, n=12, total=40), "BirthdayParty_012.jpeg")

    def test_more_digits_for_many_files(self):
        self.assertEqual(tidy.number_text(7, 1500, "_001"), "_0007")
        self.assertEqual(tidy.number_text(7, 20, "_01"), "_07")
        self.assertEqual(tidy.number_text(7, 20, "-001"), "-007")
        self.assertEqual(tidy.number_text(7, 20, " 001"), " 007")
        self.assertEqual(tidy.number_text(7, 20, ""), "_007")  # empty = the first style

    def test_prefix_suffix_and_date_still_apply(self):
        r = rules(all="Party", pre="{date}_", suf="_edit")
        self.assertEqual(tidy.apply_rename("DSC_1", r, "2026-03-14", n=2, total=9), "2026-03-14_Party_002_edit")
        types = rules(all="Crate", types="SM_ .fbx, T_ .png")
        self.assertEqual(tidy.rename_file("old.fbx", types, n=1, total=2), "SM_Crate_001.fbx")

    def test_find_replace_is_not_used(self):
        r = rules(all="Party", find="Party", repl="X")
        self.assertEqual(tidy.rename_file("a.jpg", r, n=1, total=1), "Party_001.jpg")

    def test_blank_base_name_changes_nothing(self):
        self.assertEqual(tidy.rename_file("a.jpg", rules(all="   "), n=1, total=1), "a.jpg")

    def test_numbers_in_name_order(self):
        paths = [self.write(n, b"x") for n in ("IMG_10.jpg", "IMG_2.jpg", "img_1.jpg")]
        order, nums = tidy.numbering(paths, rules(all="P"))
        self.assertEqual([os.path.basename(p) for p in order], ["img_1.jpg", "IMG_2.jpg", "IMG_10.jpg"])
        self.assertEqual(nums[order[2]], (3, 3, False))

    def test_numbers_oldest_first(self):
        late = self.jpeg("A.jpg", exif_block(taken="2024:07:21 20:00:00"))
        early = self.jpeg("B.jpg", exif_block(taken="2024:07:21 09:15:00"))
        no_exif = self.write("C.png", b"x", stamp=1000000000)  # 2001: date modified, so it comes first
        order, nums = tidy.numbering([late, early, no_exif], rules(all="P", order="taken"))
        self.assertEqual(order, [no_exif, early, late])
        self.assertEqual(nums[late], (3, 3, False))

    def test_image_sequence_shares_one_number(self):
        paths = [self.write(n, b"x") for n in ("plate.1001.exr", "plate.1002.exr", "ref.jpg")]
        order, nums = tidy.numbering(paths, rules(all="Shot"))
        self.assertEqual(sorted(nums.values()), [(1, 2, True), (1, 2, True), (2, 2, False)])
        self.assertEqual(tidy.rename_file("plate.1002.exr", rules(all="Shot"), n=1, total=2), "Shot_001.1002.exr")

    def test_missing_files_get_no_number(self):
        here = self.write("a.jpg", b"x")
        order, nums = tidy.numbering([here, os.path.join(self.dir, "gone.jpg")], rules(all="P"))
        self.assertEqual(nums, {here: (1, 1, False)})

    def test_lone_name_ending_in_dot_number_is_not_a_frame(self):
        p = self.write("WhatsApp Image 2025-06-14 at 17.12.03.jpeg", b"x")
        _order, nums = tidy.numbering([p], rules(all="Party"))
        self.assertEqual(tidy.rename_file(os.path.basename(p), rules(all="Party"), p, "taken", *nums[p]),
                         "Party_001.jpeg")

    def test_off_without_a_base_name(self):
        paths = ["b", "a"]
        self.assertEqual(tidy.numbering(paths, rules()), (["b", "a"], {}))

    def test_numbered_names_never_clash(self):
        paths = [self.write(n, b"x") for n in ("x.jpg", "y.jpg", "z.jpg")]
        r = rules(all="Party")
        order, nums = tidy.numbering(paths, r)
        plan = [(p, os.path.join(self.dir, tidy.rename_file(os.path.basename(p), r, p, "taken", *nums[p])))
                for p in order]
        self.assertEqual(tidy.find_clashes(plan), {})
        self.assertEqual(len({d for _s, d in plan}), 3)


class WorkflowTests(unittest.TestCase):
    def test_workflows_are_well_formed(self):
        ids = [w["id"] for w in tidy.WORKFLOWS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(tidy.DEFAULT_WORKFLOW, ids)
        for w in tidy.WORKFLOWS:
            self.assertIn(w["group"], tidy.WORKFLOW_GROUPS)
            self.assertIn(w["folders"]["group_by"], ("similar", "prefix"))
            if w["starter"]:
                self.assertTrue(set(w["starter"]["rules"]) <= set(tidy.RULE_KEYS), w["id"])

    def test_switching_workflow_loads_its_starter(self):
        self.assertEqual(tidy.starter_rules("photo"), rules(pre="{date}_", find="IMG_"))
        self.assertEqual(tidy.starter_rules("3d")["types"], tidy.get_workflow("3d")["starter"]["rules"]["types"])
        self.assertEqual(tidy.starter_rules("general"), rules())  # General has none: boxes are emptied

    def test_last_setup_is_restored(self):
        self.assertIsNone(tidy.last_setup({}))
        self.assertIsNone(tidy.last_setup({"last_rules": rules(), "last_preset": None}))
        saved = {"last_rules": {"pre": "SM_"}, "last_preset": "My meshes"}
        self.assertEqual(tidy.last_setup(saved), (rules(pre="SM_"), "My meshes"))

    def test_vfx_groups_by_shot_and_keeps_shot_numbers(self):
        files = ["AGM_067_0010_comp_v001.nk", "AGM_067_0010_plate.1001.exr", "AGM_067_0010_plate.1002.exr",
                 "AGM_067_0020_comp_v003.nk", "AGM_067_0020_light_v002.0001.exr"]
        groups = tidy.group_similar(files, tidy.get_workflow("vfx")["folders"]["parts"])
        self.assertEqual(sorted(groups), ["AGM_067_0010", "AGM_067_0020"])
        self.assertEqual(len(groups["AGM_067_0010"]), 3)

    def test_picker_tiles_stay_balanced(self):
        def rows(n):
            layout = tidy.tile_layout(list(range(n)), 2)
            self.assertEqual(sorted(i for i, *_ in layout), list(range(n)))
            per_row = {}
            for _i, _w, r, _c, span in layout:
                per_row[r] = per_row.get(r, 0) + span
            return list(per_row.values())
        self.assertEqual(rows(4), [2, 2])
        self.assertEqual(rows(5), [2, 2, 2])  # first tile spans the top row
        self.assertEqual(rows(3), [2, 2])

    def test_unknown_workflow_falls_back_to_general(self):
        self.assertEqual(tidy.get_workflow("gone")["id"], "general")

    def test_presets_are_filtered_by_workflow(self):
        settings = {}
        tidy.save_preset(settings, "Old one", rules(pre="A_"))          # saved before Workflows existed
        tidy.save_preset(settings, "Mine 3D", rules(pre="B_"), "3d")
        tidy.save_preset(settings, "Mine photo", rules(pre="C_"), "photo")
        names = [p["name"] for p in tidy.presets_for(settings, "3d")]
        self.assertEqual(names[0], tidy.get_workflow("3d")["starter"]["name"])  # starter comes first
        self.assertEqual(names[1:], ["Mine 3D", "Old one"])
        self.assertEqual([p["name"] for p in tidy.presets_for(settings, "general")], ["Old one"])
        everything = [p["name"] for p in tidy.presets_for(settings, "general", show_all=True)]
        self.assertTrue({"Old one", "Mine 3D", "Mine photo"} <= set(everything))
        self.assertEqual(len([p for p in tidy.presets_for(settings, "general", True) if p.get("starter")]),
                         len([w for w in tidy.WORKFLOWS if w["starter"]]))

    def test_photo_starter_groups_by_day(self):
        files = ["2026-03-14_0001.CR3", "2026-03-14_0001.jpg", "2026-03-14_0002.CR3", "2026-03-21_0001.CR3"]
        f = tidy.get_workflow("photo")["folders"]
        groups = tidy.group_similar(files, f["parts"])
        self.assertEqual(sorted(groups), ["2026_03_14", "2026_03_21"])
        self.assertEqual(len(groups["2026_03_14"]), 3)

    def test_audio_groups_by_ucs_category(self):
        files = ["DOORWood_Creak_RK_Lib.wav", "DOORWood_Slam_RK_Lib.wav", "FOOTGravel_Run_RK_Lib.wav"]
        groups = tidy.group_similar(files, tidy.get_workflow("audio")["folders"]["parts"])
        self.assertEqual(sorted(groups), ["DOORWood", "FOOTGravel_Run_RK_Lib"])


class FolderBarTests(unittest.TestCase):
    def test_one_folder(self):
        a = os.path.join("proj", "Barrel")
        self.assertEqual(tidy.folder_summary([os.path.join(a, "x.fbx"), os.path.join(a, "y.png")]), (a, a))

    def test_several_folders_show_the_shared_parent(self):
        text, folder = tidy.folder_summary([os.path.join("proj", "A", "x.fbx"), os.path.join("proj", "B", "y.fbx")])
        self.assertEqual(folder, "proj")
        self.assertTrue(text.startswith("2 folders inside"))

    def test_nothing_loaded(self):
        self.assertEqual(tidy.folder_summary([]), (None, None))

    def test_default_layout_is_known(self):
        self.assertIn(tidy.DEFAULT_LAYOUT, tidy.LAYOUTS)


class TextSizeTests(unittest.TestCase):
    def tearDown(self):
        tidy.TEXT.update(factor=1.0, screen=1.0)

    def test_saved_sizes_snap_to_a_step(self):
        self.assertEqual(tidy.text_percent(100), 100)
        self.assertEqual(tidy.text_percent(114), 110)
        self.assertEqual(tidy.text_percent(999), 150)
        self.assertEqual(tidy.text_percent(None), tidy.DEFAULT_TEXT_PERCENT)
        self.assertEqual(tidy.text_percent([1]), tidy.DEFAULT_TEXT_PERCENT)
        self.assertEqual(tidy.text_percent("something-new"), tidy.DEFAULT_TEXT_PERCENT)

    def test_old_named_sizes_still_load(self):
        self.assertEqual(tidy.text_percent("small"), 90)
        self.assertEqual(tidy.text_percent("default"), 100)
        self.assertEqual(tidy.text_percent("larger"), 130)

    def test_steps_are_even_and_include_recommended(self):
        steps = tidy.TEXT_STEPS
        self.assertIn(tidy.DEFAULT_TEXT_PERCENT, steps)
        self.assertEqual(len({b - a for a, b in zip(steps, steps[1:])}), 1)

    def test_every_step_makes_text_visibly_bigger(self):
        sizes = []
        for p in tidy.TEXT_STEPS:
            tidy.set_text_percent(p)
            sizes.append(-tidy.fs(10))
        self.assertTrue(all(b > a for a, b in zip(sizes, sizes[1:])), sizes)
        self.assertEqual(tidy.pt(10), 12)

    def test_screen_scale_reads_safely(self):
        ratio = tidy.windows_scale_ratio()
        self.assertTrue(0.5 <= ratio <= 2.5)
        if os.name != "nt":
            self.assertEqual(ratio, 1.0)


class UpdatePromptTests(unittest.TestCase):
    def test_download_is_the_file_for_this_computer(self):
        url = tidy.download_url("9.9.9", "https://example/page")
        if tidy.IS_MAC:
            self.assertTrue(url.endswith("/releases/download/v9.9.9/tidy.dmg"))
        elif os.name == "nt":
            self.assertTrue(url.endswith("/releases/download/v9.9.9/tidy.exe"))
        else:
            self.assertEqual(url, "https://example/page")


class FakeResponse(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class SelfUpdateTests(unittest.TestCase):
    """One-click update: download, check, swap in, and fall back when it can't work."""

    def setUp(self):
        import urllib.request
        self.real_urlopen = urllib.request.urlopen
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import urllib.request
        urllib.request.urlopen = self.real_urlopen
        shutil.rmtree(self.tmp, ignore_errors=True)

    def serve(self, data):
        import urllib.request
        urllib.request.urlopen = lambda *a, **k: FakeResponse(data)

    def test_release_files_are_read(self):
        self.serve(json.dumps({"tag_name": "v9.9.9", "html_url": "page", "assets": [
            {"name": "tidy.exe", "browser_download_url": tidy.UPDATE_PREFIX + "v9.9.9/tidy.exe",
             "digest": "sha256:ABC", "size": 3},
            {"name": "tidy.dmg", "browser_download_url": tidy.UPDATE_PREFIX + "v9.9.9/tidy.dmg", "size": 5}]}).encode())
        version, page, files = tidy.fetch_latest()
        self.assertEqual((version, page), ("9.9.9", "page"))
        self.assertEqual(files["tidy.exe"], (tidy.UPDATE_PREFIX + "v9.9.9/tidy.exe", "abc", 3))
        self.assertIsNone(files["tidy.dmg"][1])

    def test_download_is_checked(self):
        import hashlib
        data = b"new tidy" * 1000
        self.serve(data)
        dest = os.path.join(self.tmp, "new.exe")
        seen = []
        tidy.download_update(tidy.UPDATE_PREFIX + "v9/tidy.exe", dest, hashlib.sha256(data).hexdigest(), len(data),
                             progress=seen.append)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(seen[-1], 1.0)

    def test_wrong_or_short_download_is_thrown_away(self):
        self.serve(b"something else")
        dest = os.path.join(self.tmp, "new.exe")
        with self.assertRaises(IOError):
            tidy.download_update(tidy.UPDATE_PREFIX + "v9/tidy.exe", dest, "0" * 64)
        self.assertFalse(os.path.exists(dest))
        with self.assertRaises(IOError):
            tidy.download_update(tidy.UPDATE_PREFIX + "v9/tidy.exe", dest, None, 999)
        self.assertFalse(os.path.exists(dest))

    def test_only_tidy_releases_are_downloaded(self):
        with self.assertRaises(ValueError):
            tidy.download_update("https://example.com/tidy.exe", os.path.join(self.tmp, "x"))

    def test_running_from_source_offers_a_normal_download(self):
        self.assertIsNone(tidy.install_target())

    def test_swap_puts_the_new_version_in_place(self):
        target = os.path.join(self.tmp, "tidy.exe")
        new = os.path.join(self.tmp, "tidy-update.exe")
        for path, text in ((target, "old"), (new, "new")):
            with open(path, "w") as f:
                f.write(text)
        tidy.swap_in(target, new)
        with open(target) as f:
            self.assertEqual(f.read(), "new")
        self.assertFalse(os.path.exists(new))
        tidy.remove_path(tidy.old_copy_path(target))
        self.assertEqual(os.listdir(self.tmp), ["tidy.exe"])

    def test_failed_swap_keeps_this_copy(self):
        target = os.path.join(self.tmp, "tidy.exe")
        with open(target, "w") as f:
            f.write("old")
        with self.assertRaises(OSError):
            tidy.swap_in(target, os.path.join(self.tmp, "missing.exe"))
        with open(target) as f:
            self.assertEqual(f.read(), "old")

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_running_exe_can_be_swapped_on_windows(self):
        """A running .exe can't be overwritten, but tidy renames it aside first. Check that with a real running program."""
        import subprocess
        import venv
        venv.create(os.path.join(self.tmp, "env"), with_pip=False)
        exe = os.path.join(self.tmp, "env", "Scripts", "python.exe")
        proc = subprocess.Popen([exe, "-c", "import time; time.sleep(60)"])
        try:
            new = os.path.join(self.tmp, "env", "Scripts", "tidy-update.exe")
            shutil.copy2(exe, new)
            with self.assertRaises(OSError):  # what a plain overwrite would hit
                shutil.copyfile(new, exe)
            tidy.swap_in(exe, new)  # still running, and swapped anyway
            self.assertIsNone(proc.poll())
            self.assertTrue(os.path.exists(exe) and not os.path.exists(new))
            out = subprocess.run([exe, "-c", "print('ok')"], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.stdout.strip(), "ok")  # the swapped-in copy opens
        finally:
            proc.kill()
            proc.wait()

    @unittest.skipUnless(sys.platform == "darwin", "Mac only")
    def test_app_comes_out_of_a_dmg_and_swaps_in_on_mac(self):
        import subprocess
        def fake_app(folder, text):
            macos = os.path.join(folder, "tidy.app", "Contents", "MacOS")
            os.makedirs(macos)
            shutil.copyfile("/bin/sleep", os.path.join(macos, "tidy"))  # (system file flags can't be copied)
            os.chmod(os.path.join(macos, "tidy"), 0o755)
            with open(os.path.join(folder, "tidy.app", "Contents", "version.txt"), "w") as f:
                f.write(text)
            return os.path.join(folder, "tidy.app")
        installed = fake_app(os.path.join(self.tmp, "Applications"), "old")
        stage = os.path.join(self.tmp, "stage")
        fake_app(stage, "new")
        dmg = os.path.join(self.tmp, "tidy.dmg")
        subprocess.run(["hdiutil", "create", "-volname", "tidy", "-srcfolder", stage, "-format", "UDZO", dmg],
                       check=True, capture_output=True)
        proc = subprocess.Popen([os.path.join(installed, "Contents", "MacOS", "tidy"), "60"])
        try:
            staged = os.path.join(self.tmp, "Applications", ".tidy-update.app")
            tidy.app_from_dmg(dmg, staged)
            tidy.swap_in(installed, staged)
            self.assertIsNone(proc.poll())
            with open(os.path.join(installed, "Contents", "version.txt")) as f:
                self.assertEqual(f.read(), "new")
            self.assertTrue(os.path.isdir(tidy.old_copy_path(installed)))
        finally:
            proc.kill()
            proc.wait()


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make(self, rel, data, age=0):
        path = os.path.normpath(os.path.join(self.dir, rel))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        t = 1_700_000_000 - age * 86400
        os.utime(path, (t, t))
        return path

    def test_same_contents_are_found_whatever_the_name(self):
        big = os.urandom(200_000)  # bigger than the first 64 KB check
        a = self.make("Barrel.fbx", big, age=10)
        b = self.make("Exports/Barrel_final.fbx", big, age=1)
        c = self.make("small.png", b"abc")
        d = self.make("Old/small copy.png", b"abc")
        self.make("other.png", b"abd")  # same size, different contents
        self.make("other2.fbx", big[:-1] + bytes([big[-1] ^ 1]))  # differs only after the first 64 KB (always: the last byte is flipped)
        self.make("empty1.txt", b"")
        self.make("empty2.txt", b"")  # empty files aren't copies
        groups = [g for _k, g in tidy.find_duplicates(tidy.files_in_folder(self.dir, True))]
        self.assertEqual(sorted(groups), sorted([[a, b], [c, d]]))

    def test_the_original_name_is_kept_then_the_oldest(self):
        new_original = self.make("Crate.blend", b"x" * 10, age=1)
        old_copy = self.make("Crate (1).blend", b"x" * 10, age=30)
        older = self.make("Backup/Crate.blend", b"x" * 10, age=40)
        (_k, group), = tidy.find_duplicates([old_copy, new_original, older])
        self.assertEqual(group, [older, new_original, old_copy])

    def test_same_file_loaded_twice_is_not_a_copy(self):
        a = self.make("a.txt", b"hello")
        self.assertEqual(tidy.find_duplicates([a, a, os.path.join(self.dir, ".", "a.txt")]), [])

    def test_copy_names(self):
        for name in ("a (1).png", "a - Copy.png", "a_copy.png", "a copy 2.jpg", "Barrel copy (2).fbx", "a Kopie.txt"):
            self.assertTrue(tidy.looks_like_copy(name), name)
        for name in ("acopy.png", "Copyright.txt", "a_v001.exr", "photocopy.jpg", "a (final).png"):
            self.assertFalse(tidy.looks_like_copy(name), name)

    def test_scan_can_be_stopped(self):
        self.make("a.bin", b"same")
        self.make("b.bin", b"same")
        self.assertEqual(tidy.find_duplicates(tidy.files_in_folder(self.dir), stop=lambda: True), [])

    def test_sizes_read_well(self):
        self.assertEqual(tidy.human_size(500), "500 bytes")
        self.assertEqual(tidy.human_size(1536), "1.5 KB")
        self.assertEqual(tidy.human_size(12.2 * 1024 * 1024), "12.2 MB")

    @unittest.skipUnless(os.name == "nt" or sys.platform == "darwin", "Recycle Bin / Trash is Windows and Mac only")
    def test_trash_moves_the_file_out_but_keeps_it(self):
        # the runner's temp folder is on a normal drive, so this really goes to the Recycle Bin / Trash
        path = self.make("tidy-trash-test.txt", b"put me back")
        tidy.move_to_trash(path)
        self.assertFalse(os.path.exists(path))

    def test_trash_refuses_a_missing_file(self):
        with self.assertRaises(OSError):
            tidy.move_to_trash(os.path.join(self.dir, "not-here.txt"))


class SafeCancelTests(unittest.TestCase):
    """Cancel stops between files (or inside a big copy) and never leaves anything half done."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, name, size=1):
        p = os.path.join(self.dir, name)
        with open(p, "wb") as f:
            f.write(os.urandom(size))
        return p

    def test_stops_between_files(self):
        srcs = [self.make(f"f{i}.txt") for i in range(5)]
        plan = [(s, s.replace(".txt", "_new.txt")) for s in srcs]
        calls = []
        log, errors, stopped = tidy.run_plan(plan, stop=lambda: len(calls) >= 2,
                                             progress=lambda d, t: calls.append(d))
        self.assertTrue(stopped)
        self.assertEqual(len(log), 2)
        self.assertEqual(sorted(os.listdir(self.dir)), ["f0_new.txt", "f1_new.txt", "f2.txt", "f3.txt", "f4.txt"])

    def test_finishes_without_stop(self):
        src = self.make("a.txt")
        log, errors, stopped = tidy.run_plan([(src, os.path.join(self.dir, "b.txt"))])
        self.assertEqual((len(log), errors, stopped), (1, [], False))

    def test_cancelled_big_copy_leaves_no_half_file(self):
        src = self.make("big.bin", tidy.COPY_CHUNK * 2 + 10)
        dst = os.path.join(self.dir, "out", "big.bin")
        reads = []

        def stop():
            reads.append(1)
            return len(reads) > 2  # partway through the copy
        log, errors, stopped = tidy.run_plan([(src, dst)], copying=True, stop=stop)
        self.assertTrue(stopped)
        self.assertEqual(log, [])
        self.assertFalse(os.path.exists(dst))
        self.assertTrue(os.path.exists(src))

    def test_big_copy_matches(self):
        src = self.make("big.bin", tidy.COPY_CHUNK + 5)
        dst = os.path.join(self.dir, "copy.bin")
        tidy.copy_file(src, dst, stop=lambda: False)
        with open(src, "rb") as a, open(dst, "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_copy_never_overwrites(self):
        src = self.make("big.bin", tidy.COPY_CHUNK + 5)
        dst = self.make("there.bin", 3)
        with self.assertRaises(FileExistsError):
            tidy.copy_file(src, dst, stop=lambda: False)
        self.assertEqual(os.path.getsize(dst), 3)

    def test_big_job_warning(self):
        self.assertFalse(tidy.is_big_job(10, 1000))
        self.assertTrue(tidy.is_big_job(10, 3 * 1024 ** 3))
        self.assertTrue(tidy.is_big_job(1200, 0))
        self.assertEqual(tidy.job_stats(1200, 512 * 1024 ** 2), [("1,200", "files"), ("0.50 GB", "in total")])
        self.assertEqual(tidy.job_stats(1500, 0, "folders"), [("1,500", "folders")])

    def test_scan_size_counts_only_files_to_read(self):
        a, b, c = self.make("a", 10), self.make("b", 10), self.make("c", 7)
        todo = tidy.same_size_groups([a, b, c])
        self.assertEqual(tidy.scan_size(todo), (2, 20))

    def test_stop_inside_one_big_file(self):
        data = os.urandom(tidy.HEAD + (3 << 20))
        paths = []
        for n in ("x.bin", "y.bin"):
            paths.append(os.path.join(self.dir, n))
            with open(paths[-1], "wb") as f:
                f.write(data)
        checks = []

        def stop():
            checks.append(1)
            return len(checks) > 6  # past the 64 KB pass, partway through a full read
        self.assertEqual(tidy.read_duplicates(tidy.same_size_groups(paths), stop=stop), [])


class DuplicateMatchTests(unittest.TestCase):
    """Find copies by: Same contents (exact), name, size, date taken, and any mix of them."""
    setUp = DuplicateTests.setUp
    make = DuplicateTests.make

    def test_same_size_alone_never_counts_by_default(self):
        """Two different photos of the same size are not copies unless Same size is the only thing ticked."""
        a = self.make("IMG_1.jpg", os.urandom(90_000))
        b = self.make("IMG_2.jpg", os.urandom(90_000))
        self.assertEqual(tidy.find_duplicates([a, b]), [])
        (_k, group), = tidy.find_duplicates([a, b], by=("size",))
        self.assertEqual(sorted(group), sorted([a, b]))

    def test_match_by_name(self):
        a = self.make("Photos/IMG_0042.jpg", b"one", age=5)
        b = self.make("Downloads/IMG_0042 (1).JPG", b"different contents", age=1)
        c = self.make("Downloads/IMG_0042.CR2", b"raw")  # a RAW and its JPEG aren't copies of each other
        self.make("Other.jpg", b"one")
        (_k, group), = tidy.find_duplicates([a, b, c], by=("name",))
        self.assertEqual(group, [a, b])  # the one without (1) stays
        self.assertEqual(tidy.name_key(b), "img_0042.jpg")
        self.assertEqual(tidy.name_key(self.make("Rock_Albedo copy.png", b"x")), "rock_albedo.png")

    def test_ticks_combine(self):
        """Every ticked box must match: same name AND same contents leaves out a same-named different file."""
        a = self.make("A/Barrel.fbx", b"mesh")
        b = self.make("B/Barrel.fbx", b"mesh")
        c = self.make("C/Barrel.fbx", b"mesh but newer")
        d = self.make("D/Crate.fbx", b"mesh")  # same contents, other name
        e = self.make("E/Crate.fbx", b"mesh")
        groups = tidy.find_duplicates([a, b, c, d, e], by=("contents", "name"))
        self.assertEqual(sorted(sorted(g) for _k, g in groups), [sorted([a, b]), sorted([d, e])])
        self.assertEqual(len({k for k, _g in groups}), 2)  # each group has its own key
        same_name_size = tidy.find_duplicates([a, b, c], by=("name", "size"))
        self.assertEqual([sorted(g) for _k, g in same_name_size], [sorted([a, b])])

    def test_match_by_date_taken(self):
        tidy._taken_cache.clear()
        jpeg = DateTakenTests.jpeg
        writer = type("W", (), {"write": lambda _s, n, data: self.make(n, data)})()
        a = jpeg(writer, "IMG_1.jpg", exif_block())
        b = jpeg(writer, "edited/IMG_1_edit.jpg", exif_block() + b"edited pixels")
        c = jpeg(writer, "IMG_2.jpg", exif_block(taken="2024:07:21 18:30:06"))
        d = self.make("no_date.jpg", b"no exif here")
        e = self.make("no_date2.jpg", b"no exif here")  # no date taken: left out, even if identical
        (_k, group), = tidy.find_duplicates([a, b, c, d, e], by=("taken",))
        self.assertEqual(sorted(group), sorted([a, b]))

    def test_clean_match(self):
        self.assertEqual(tidy.clean_match([]), ("contents",))
        self.assertEqual(tidy.clean_match(["taken", "bogus", "name"]), ("name", "taken"))
        a, b = self.make("x.bin", b"1234"), self.make("y.bin", b"1234")
        self.assertEqual(tidy.scan_size(tidy.match_groups([a, b], ("contents", "taken"))), (0, 0))


class WindowPlaceTests(unittest.TestCase):
    """Where the window opens: the way it was left, but always fully on a screen that's connected now."""
    SCREEN = [(0, 0, 1920, 1040)]  # a 1080p screen without its taskbar
    TWO = [(0, 0, 1920, 1040), (1920, 0, 1280, 984)]

    def test_first_launch_is_the_default_size_centred(self):
        w, h, x, y = tidy.place_window(None, self.SCREEN)
        self.assertEqual((w, h), tidy.WINDOW_DEFAULT)
        self.assertEqual(x, (1920 - w) // 2)

    def test_default_is_smaller_than_before(self):
        self.assertLess(tidy.WINDOW_DEFAULT[1], 940)
        self.assertGreaterEqual(tidy.WINDOW_DEFAULT[0], tidy.WINDOW_MIN[0])
        self.assertGreaterEqual(tidy.WINDOW_DEFAULT[1], tidy.WINDOW_MIN[1])

    def test_opens_where_it_was_left(self):
        saved = {"w": 1300, "h": 800, "x": 200, "y": 90}
        self.assertEqual(tidy.place_window(saved, self.SCREEN), (1300, 800, 200, 90))

    def test_stays_on_the_second_screen(self):
        saved = {"w": 1000, "h": 760, "x": 2100, "y": 50}
        self.assertEqual(tidy.place_window(saved, self.TWO), (1000, 760, 2100, 50))

    def test_screen_unplugged_brings_it_back_to_the_main_screen(self):
        saved = {"w": 1000, "h": 760, "x": 2100, "y": 50}
        w, h, x, y = tidy.place_window(saved, self.SCREEN)
        self.assertEqual((w, h), (1000, 760))
        self.assertTrue(0 <= x and x + w <= 1920 and 0 <= y and y + h + 40 <= 1040)

    def test_partly_off_screen_slides_back(self):
        w, h, x, y = tidy.place_window({"w": 1000, "h": 760, "x": 1500, "y": 600}, self.SCREEN)
        self.assertEqual((w, h, x, y), (1000, 760, 920, 240))

    def test_bigger_than_the_screen_shrinks_to_fit(self):
        # e.g. saved on a big monitor, now on a laptop where Windows' 125% scale leaves 1536x824
        w, h, x, y = tidy.place_window({"w": 1900, "h": 1000, "x": 0, "y": 0}, [(0, 0, 1536, 824)])
        self.assertEqual((w, h, x, y), (1536, 784, 0, 0))

    def test_never_smaller_than_the_minimum(self):
        w, h, _x, _y = tidy.place_window({"w": 300, "h": 200, "x": 10, "y": 10}, self.SCREEN)
        self.assertEqual((w, h), tidy.WINDOW_MIN)

    def test_broken_or_old_settings_use_the_default(self):
        for saved in ({}, {"w": "big"}, "1000x700", [1, 2], {"w": 1000, "h": 700}):
            self.assertEqual(tidy.place_window(saved, self.SCREEN)[:2], tidy.WINDOW_DEFAULT)

    def test_left_of_the_main_screen(self):
        two = [(0, 0, 1920, 1040), (-1280, 100, 1280, 984)]
        self.assertEqual(tidy.place_window({"w": 1000, "h": 760, "x": -1200, "y": 150}, two), (1000, 760, -1200, 150))


class RenameOrderTests(unittest.TestCase):
    """Renames that hand names to each other (renumbering, find and replace on v1 -> v2 -> v3)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def p(self, name):
        return os.path.join(self.dir, name)

    def make(self, *names):
        for n in names:
            with open(self.p(n), "w") as f:
                f.write(n)  # each file holds its first name, so the tests can tell who ended up where

    def holds(self, name):
        with open(self.p(name)) as f:
            return f.read()

    def test_a_name_being_given_up_is_free(self):
        self.make("v1.txt", "v2.txt")
        plan = [(self.p("v1.txt"), self.p("v2.txt")), (self.p("v2.txt"), self.p("v3.txt"))]
        self.assertEqual(tidy.find_clashes(plan), {})
        log, errors, stopped = tidy.run_plan(plan)
        self.assertEqual((errors, stopped), ([], False))
        self.assertEqual(sorted(os.listdir(self.dir)), ["v2.txt", "v3.txt"])
        self.assertEqual((self.holds("v2.txt"), self.holds("v3.txt")), ("v1.txt", "v2.txt"))

    def test_renumbering_files_that_already_have_numbers(self):
        self.make("a.txt", "b.txt", "shot_001.txt")
        r = rules(all="shot")
        ordered, nums = tidy.numbering([self.p(n) for n in os.listdir(self.dir)], r)
        plan = [(p, self.p(tidy.rename_file(os.path.basename(p), r, p, "taken", *nums[p]))) for p in ordered]
        self.assertEqual(tidy.find_clashes(plan), {})
        tidy.run_plan(plan)
        self.assertEqual(sorted(os.listdir(self.dir)), ["shot_001.txt", "shot_002.txt", "shot_003.txt"])
        self.assertEqual(self.holds("shot_003.txt"), "shot_001.txt")

    def test_a_long_chain_in_the_worst_order(self):
        names = [f"f_{i:03d}.txt" for i in range(1, 301)]
        self.make(*names)
        plan = [(self.p(f"f_{i:03d}.txt"), self.p(f"f_{i + 1:03d}.txt")) for i in range(1, 301)]
        log, errors, _stopped = tidy.run_plan(plan)
        self.assertEqual((len(log), errors), (300, []))
        self.assertEqual(self.holds("f_301.txt"), "f_300.txt")
        self.assertFalse(os.path.exists(self.p("f_001.txt")))

    def test_two_files_swap_names_and_undo_swaps_them_back(self):
        self.make("a.txt", "b.txt")
        plan = [(self.p("a.txt"), self.p("b.txt")), (self.p("b.txt"), self.p("a.txt"))]
        self.assertEqual(tidy.find_clashes(plan), {})
        log, errors, _stopped = tidy.run_plan(plan)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.txt", "b.txt"])  # no temporary name left behind
        self.assertEqual((self.holds("a.txt"), self.holds("b.txt")), ("b.txt", "a.txt"))
        self.assertEqual(tidy.real_steps(log), 2)  # the hop isn't counted as an item
        for start in ("a.txt", "b.txt"):  # the lists can follow each file to its new name
            other = "b.txt" if start == "a.txt" else "a.txt"
            self.assertEqual(tidy.remap_path(self.p(start), [(s, d) for s, d, _c in log]), self.p(other))
        restored, left, errors, _stopped = tidy.undo_steps(log)
        self.assertEqual((left, errors), ([], []))
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.txt", "b.txt"])
        self.assertEqual((self.holds("a.txt"), self.holds("b.txt")), ("a.txt", "b.txt"))

    def test_three_files_trade_names_in_a_circle(self):
        self.make("a.txt", "b.txt", "c.txt", "d.txt")
        plan = [(self.p("a.txt"), self.p("b.txt")), (self.p("b.txt"), self.p("c.txt")),
                (self.p("c.txt"), self.p("a.txt")), (self.p("d.txt"), self.p("e.txt"))]
        log, errors, _stopped = tidy.run_plan(plan)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.txt", "b.txt", "c.txt", "e.txt"])
        self.assertEqual([self.holds(n) for n in ("a.txt", "b.txt", "c.txt")], ["c.txt", "a.txt", "b.txt"])
        tidy.undo_steps(log)
        self.assertEqual([self.holds(n) for n in ("a.txt", "b.txt", "c.txt", "d.txt")],
                         ["a.txt", "b.txt", "c.txt", "d.txt"])

    def test_a_name_taken_by_a_file_that_stays_still_clashes(self):
        self.make("a.txt", "b.txt")
        plan = [(self.p("a.txt"), self.p("b.txt"))]
        self.assertEqual(tidy.find_clashes(plan), {self.p("a.txt"): self.p("b (1).txt")})
        tidy.run_plan(plan)
        self.assertEqual(sorted(os.listdir(self.dir)), ["b (1).txt", "b.txt"])

    def test_two_files_wanting_one_freed_name(self):
        self.make("a.txt", "b.txt", "c.txt")
        plan = [(self.p("a.txt"), self.p("c.txt")), (self.p("b.txt"), self.p("c.txt")), (self.p("c.txt"), self.p("d.txt"))]
        clashes = tidy.find_clashes(plan)
        log, _errors, _stopped = tidy.run_plan(plan)
        self.assertEqual(clashes, {self.p("b.txt"): self.p("c (1).txt")})
        self.assertEqual({s: d for s, d, _c in log}[self.p("b.txt")], self.p("c (1).txt"))  # as the preview said

    def test_copies_are_not_reordered(self):
        self.make("a.txt", "b.txt")
        out = os.path.join(self.dir, "out")
        plan = [(self.p("a.txt"), os.path.join(out, "b.txt")), (self.p("b.txt"), os.path.join(out, "a.txt"))]
        log, errors, _stopped = tidy.run_plan(plan, copying=True)
        self.assertEqual(([s for s, _d, _c in log], errors), ([self.p("a.txt"), self.p("b.txt")], []))

    def test_cancel_waits_until_no_file_is_under_a_temporary_name(self):
        self.make("a.txt", "b.txt", "c.txt")
        plan = [(self.p("a.txt"), self.p("b.txt")), (self.p("b.txt"), self.p("a.txt")), (self.p("c.txt"), self.p("d.txt"))]
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 1  # Cancel is pressed right after the first check

        log, _errors, stopped = tidy.run_plan(plan, stop=stop)
        self.assertTrue(stopped)
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.txt", "b.txt", "c.txt"])  # swap finished, c untouched
        self.assertEqual(self.holds("a.txt"), "b.txt")


class NameShapeTests(unittest.TestCase):
    def test_a_decimal_is_not_a_frame_number(self):
        self.assertEqual(tidy.rename_file("report 2.5.pdf", rules(suf="_final")), "report 2.5_final.pdf")
        self.assertEqual(tidy.rename_file("Screenshot at 17.12.03.jpeg", rules(pre="x_")), "x_Screenshot at 17.12.03.jpeg")

    def test_frame_numbers_and_blender_numbers_still_stay_at_the_end(self):
        self.assertEqual(tidy.rename_file("plate.1001.exr", rules(suf="_v001")), "plate_v001.1001.exr")
        self.assertEqual(tidy.rename_file("Barrel.001.fbx", rules(suf="_v1")), "Barrel_v1.001.fbx")

    def test_tar_gz_counts_as_one_extension(self):
        self.assertEqual(tidy.rename_file("backup.tar.gz", rules(suf="_v1")), "backup_v1.tar.gz")
        self.assertEqual(tidy.rename_file("Backup.TAR.GZ", rules(pre="old_")), "old_Backup.TAR.GZ")
        self.assertEqual(tidy.split_ext(".tar.gz"), (".tar", ".gz"))  # a file named only ".tar.gz" keeps a name
        self.assertEqual(tidy.split_ext("photo.jpg"), ("photo", ".jpg"))

    def test_too_long_names(self):
        self.assertFalse(tidy.too_long("a" * 251 + ".txt"))
        self.assertTrue(tidy.too_long("a" * 252 + ".txt"))

    def test_update_now_needs_a_checksum(self):
        self.assertTrue(tidy.can_update_in_place("C:/tidy.exe", ("https://x", "ab12", 10)))
        self.assertFalse(tidy.can_update_in_place("C:/tidy.exe", ("https://x", None, 10)))
        self.assertFalse(tidy.can_update_in_place(None, ("https://x", "ab12", 10)))
        self.assertFalse(tidy.can_update_in_place("C:/tidy.exe", None))


class SelfCheckTests(unittest.TestCase):
    def test_every_page_opens_in_every_theme_and_layout(self):
        """Opens the real window, so it only runs where there's a screen (skipped on a server without one)."""
        try:
            root = tidy.tk.Tk()
            root.destroy()
        except Exception:
            self.skipTest("no screen to open a window on")
        real = tidy.settings_path
        self.assertEqual(tidy.self_check(), 0)
        self.assertIs(tidy.settings_path, real)  # your own settings file is back in use afterwards


class SortByDateAndTypeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def make(self, name, day):
        import time
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            f.write(name)
        t = time.mktime(time.strptime(day + " 12:00:00", "%Y-%m-%d %H:%M:%S"))
        os.utime(p, (t, t))
        return p

    def test_a_folder_per_month_day_or_year(self):
        a, b, c = self.make("a.jpg", "2026-03-14"), self.make("b.jpg", "2026-03-20"), self.make("c.mov", "2025-12-31")
        base = lambda groups: {k: sorted(os.path.basename(p) for p in v) for k, v in groups.items()}
        self.assertEqual(base(tidy.group_by_date([a, b, c], "month")[0]),
                         {"2026-03": ["a.jpg", "b.jpg"], "2025-12": ["c.mov"]})
        self.assertEqual(sorted(tidy.group_by_date([a, b, c], "day")[0]), ["2025-12-31", "2026-03-14", "2026-03-20"])
        self.assertEqual(base(tidy.group_by_date([a, b, c], "year")[0]), {"2026": ["a.jpg", "b.jpg"], "2025": ["c.mov"]})

    def test_a_file_that_is_gone_is_left_out_not_guessed(self):
        a = self.make("a.jpg", "2026-03-14")
        gone = os.path.join(self.dir, "gone.jpg")
        groups, left = tidy.group_by_date([a, gone])
        self.assertEqual((list(groups), left), (["2026-03"], [gone]))

    def test_by_type(self):
        groups = tidy.group_by_type(["a.JPG", "b.cr3", "clip.mov", "song.wav", "notes.pdf", "Barrel.fbx",
                                     "old.zip", "backup.tar.gz", "thing.xyz", "README"])
        self.assertEqual(groups, {"Images": ["a.JPG", "b.cr3"], "Video": ["clip.mov"], "Audio": ["song.wav"],
                                  "Documents": ["notes.pdf"], "3D": ["Barrel.fbx"],
                                  "Archives": ["old.zip", "backup.tar.gz"], "Other": ["thing.xyz", "README"]})

    def test_no_ending_is_listed_under_two_kinds(self):
        seen = [e for _name, exts in tidy.FILE_KINDS for e in exts.split()]
        self.assertEqual(len(seen), len(set(seen)))


class FolderAndTimeTokenTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        import time
        os.makedirs(os.path.join(self.dir, "Wedding"))
        self.path = os.path.join(self.dir, "Wedding", "IMG_0042.jpg")
        with open(self.path, "w") as f:
            f.write("x")
        t = time.mktime(time.strptime("2026-03-14 18:05:09", "%Y-%m-%d %H:%M:%S"))
        os.utime(self.path, (t, t))

    def test_folder_becomes_the_folder_the_file_is_in(self):
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", rules(pre="{folder}_"), self.path), "Wedding_IMG_0042.jpg")

    def test_folder_is_empty_without_a_path(self):
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", rules(pre="{folder}x_")), "x_IMG_0042.jpg")

    def test_time_is_the_files_own_time_with_dashes(self):
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", rules(suf="_{time}"), self.path, "modified"),
                         "IMG_0042_18-05-09.jpg")
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", rules(pre="{date}_{time}_"), self.path, "taken"),
                         "2026-03-14_18-05-09_IMG_0042.jpg")  # no camera date in this file: date modified

    def test_time_counts_as_using_the_date(self):
        self.assertTrue(tidy.uses_date(rules(suf="_{time}")))
        self.assertTrue(tidy.uses_date(rules(pre="{date}_")))
        self.assertFalse(tidy.uses_date(rules(pre="{folder}_")))
        self.assertEqual(tidy.missing_date_taken([self.path], rules(suf="_{time}"), "taken"), 1)

    def test_all_three_work_in_rename_all(self):
        r = rules(all="{folder}_{date}")
        self.assertEqual(tidy.rename_file("IMG_0042.jpg", r, self.path, "modified", 3, 20), "Wedding_2026-03-14_003.jpg")


class SharePresetsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.file = os.path.join(self.dir, "tidy presets.json")

    def write(self, data):
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_export_then_import_on_another_computer(self):
        mine = {"presets": []}
        tidy.save_preset(mine, "Client delivery", rules(pre="ACME_", suf="_v01"), "general")
        tidy.save_preset(mine, "Textures", rules(types="T_ .png"), "3d")
        self.assertEqual(tidy.export_presets(mine, self.file), 2)
        theirs = {"presets": []}
        self.assertEqual(tidy.import_presets(theirs, tidy.read_presets_file(self.file)), (2, 0))
        self.assertEqual(theirs["presets"], mine["presets"])

    def test_same_name_replaces_or_is_kept(self):
        theirs = {"presets": []}
        tidy.save_preset(theirs, "client DELIVERY", rules(pre="old_"))
        incoming = [{"name": "Client delivery", "rules": rules(pre="new_")}, {"name": "Extra", "rules": rules(suf="_x")}]
        kept = json.loads(json.dumps(theirs))
        self.assertEqual(tidy.import_presets(kept, incoming, replace=False), (1, 0))
        self.assertEqual([(p["name"], p["rules"]["pre"]) for p in kept["presets"]], [("client DELIVERY", "old_"), ("Extra", "")])
        self.assertEqual(tidy.import_presets(theirs, incoming, replace=True), (1, 1))
        self.assertEqual([(p["name"], p["rules"]["pre"]) for p in theirs["presets"]], [("Client delivery", "new_"), ("Extra", "")])

    def test_other_files_are_refused(self):
        for data in ({"presets": []}, [1, 2], {"kind": "tidy presets", "presets": "no"}, {"workflow": "general"}):
            self.write(data)
            with self.assertRaises(ValueError):
                tidy.read_presets_file(self.file)
        with open(self.file, "w") as f:
            f.write("not json at all")
        with self.assertRaises(ValueError):
            tidy.read_presets_file(self.file)
        with self.assertRaises(ValueError):
            tidy.read_presets_file(os.path.join(self.dir, "missing.json"))

    def test_odd_presets_are_cleaned_up(self):
        self.write({"kind": "tidy presets", "version": 1, "presets": [
            {"name": "Good", "rules": {"pre": "A_", "suf": 5, "surprise": "x"}, "workflow": "made-up", "extra": 1},
            {"name": "  ", "rules": {}}, {"rules": {"pre": "x"}}, "junk", {"name": "No rules"}]})
        got = tidy.read_presets_file(self.file)
        self.assertEqual([p["name"] for p in got], ["Good", "No rules"])
        self.assertEqual(got[0], {"name": "Good", "rules": rules(pre="A_")})  # unknown Workflow: shows everywhere
