"""Temporary end-to-end check of tidy's self-update on a real frozen exe (PyInstaller onefile)."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tidy_update_funcs as t  # noqa
MARK = "__MARK__"
log = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "log.txt")
with open(log, "a") as f:
    f.write(f"{MARK} started frozen={getattr(sys, 'frozen', False)} target={t.install_target()}\n")
if MARK == "v1" and len(sys.argv) > 1:
    target = t.install_target()
    t.swap_in(target, sys.argv[1])
    with open(log, "a") as f:
        f.write("v1 swapped\n")
    t.restart_into(target)
    time.sleep(2)
