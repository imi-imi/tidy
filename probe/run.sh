#!/bin/bash
# Clicks through tidy on a Mac (real clicks) and records whether it still responds.
set -u
OUT=/tmp/probeout; mkdir -p $OUT
SET="$HOME/Library/Application Support/tidy"; mkdir -p "$SET"
echo '{"check_updates": false}' > "$SET/settings.json"   # no workflow: the first-run picker shows
python probe/driver.py $OUT > $OUT/app.log 2>&1 &
PID=$!
sleep 7
n=0
xy() { python - "$1" <<'PY'
import json, sys
d = json.load(open("/tmp/probeout/coords.json"))
k = sys.argv[1]
v = d.get(k) or next((v for key, v in d.items() if key.startswith(k)), None)
print(f"{v[0]},{v[1]}" if v else "")
PY
}
click() { p=$(xy "$1"); if [ -z "$p" ]; then echo "  (no widget '$1' on screen)"; else cliclick "c:$p"; fi; }
shot() {
  n=$((n+1)); sleep "${2:-1.5}"
  echo "=== STEP $n: $1"; tail -1 $OUT/beat.log; echo "now $(date +%s.%N | cut -c1-13)"
  kill -0 $PID 2>/dev/null || echo "APP GONE"
  if [ -n "${SHOTS:-}" ]; then screencapture -x $OUT/s$n.png && sips -Z 640 $OUT/s$n.png >/dev/null && echo "IMG $n $(base64 -i $OUT/s$n.png | tr -d '\n')"; fi
}
check_tabs() {  # click two tabs; the beat log must follow
  click "Rename Folders"; sleep 1; a=$(tail -1 $OUT/beat.log | grep -o "tab=[0-9] home=[A-Za-z]*")
  click "Rename Files"; sleep 1; b=$(tail -1 $OUT/beat.log | grep -o "tab=[0-9] home=[A-Za-z]*")
  if [ "$a" = "tab=1 home=False" ] && [ "$b" = "tab=0 home=False" ]; then echo "RESULT $1: OK"; else echo "RESULT $1: STUCK ($a / $b)"; fi
}
shot "first launch, workflow picker"
click "General"; sleep 0.5; click "Continue"; shot "picked General"
check_tabs "after workflow picker"
click "About"; shot "About open"
click "Close"; shot "About closed with Close"
check_tabs "after About Close"
click "About"; sleep 1.5; cliclick kp:esc; shot "About closed with Esc"
check_tabs "after About Esc"
click "About"; sleep 1.5; click "Home"; shot "clicked main window while About open"
click "Create Folders"; shot "clicked a tab while About open"
osascript -e 'tell application "Finder" to activate'; sleep 1
p=$(xy "Ready"); cliclick "c:$p"; shot "came back to tidy"
click "Close"; shot "closed About afterwards"
check_tabs "after About behind main"
click "About"; sleep 1.5
T=$(python -c "import json;d=json.load(open('$OUT/coords.json'));t=[v for k,v in d.items() if k.startswith('TOP')][0];print(t[0]+18, t[1]-14)")
cliclick "c:${T% *},${T#* }"; shot "About closed with red button"
check_tabs "after About red button"
click "Rename Files"; sleep 0.5; p=$(xy "Add prefix"); cliclick "c:$((${p%,*}+150)),${p#*,}" t:"T_"; click "Presets"; shot "presets menu"
click "＋  Save"; shot "save preset dialog"
sleep 1; cliclick t:"probe"; sleep 0.5; cliclick kp:return; shot "Return in save preset"
SHOTS=1 shot "after Return"
click "OK"; shot "clicked OK"
check_tabs "after Save preset"
click "Presets"; sleep 1; click "＋  Save"; sleep 1.5; cliclick kp:esc; shot "save preset cancelled"
check_tabs "after Save preset cancel"
click "Workflow"; sleep 1; click "Home"; shot "workflow menu then Home"
click "Aa"; sleep 1; click "Rename Files"; shot "Aa then tab"
for i in 1 2 3 4 5 6; do click "Rename Files"; sleep 0.15; click "Rename Folders"; sleep 0.15; click "Create Folders"; sleep 0.15; click "Duplicates"; sleep 0.15; click "Home"; sleep 0.15; done
shot "after rapid switching"
for i in 1 2 3; do click "About"; sleep 0.8; click "Close"; sleep 0.5; click "Rename Folders"; sleep 0.4; done
check_tabs "after About x3"

echo "=== big folder scenarios"
mkdir -p /tmp/big/sub; for i in $(seq 1 3000); do : > /tmp/big/IMG_$i.jpg; done; for i in $(seq 1 200); do mkdir -p /tmp/big/sub/f$i; done
cmd() { echo "$1" > $OUT/cmd.py; sleep 2; grep "CMD" $OUT/beat.log | tail -1; }
cmd 'app.show_tab(0); app.on_drop(["/tmp/big"]); app.show_tab(2); app.on_drop(["/tmp/big"]); app.show_tab(3); app.on_drop(["/tmp/big"]); app.show_tab(1); app.on_drop([os.path.join("/tmp/big/sub", n) for n in os.listdir("/tmp/big/sub")]); app.show_home()'
shot "loaded 3000 files in tabs" 4
for i in 1 2 3; do click "Rename Files"; sleep 0.6; click "Rename Folders"; sleep 0.6; click "Create Folders"; sleep 0.6; click "Duplicates"; sleep 0.6; click "Home"; sleep 0.6; done
shot "switching tabs with 3000 files"
click "Rename Files"; sleep 1
for i in 1 2 3; do osascript -e 'tell application "Finder" to activate'; sleep 1; p=$(xy "Rename Files"); cliclick "c:$p"; sleep 1.5; done
shot "switching apps away and back x3"
click "Columns"; sleep 1; click "Stacked"; sleep 1; click "Columns"; shot "layout switch with files"
click "Aa"; sleep 1; cliclick kp:esc; click "Duplicates"; shot "duplicates"
echo "=== About behind main window"
click "About"; sleep 1.5; osascript -e 'tell application "Finder" to activate'; sleep 1
osascript -e 'tell application "System Events" to set frontmost of (first process whose unix id is '$PID') to true'; sleep 1
SHOTS=1 shot "About after app switch"
p=$(xy "Home"); cliclick "c:$p"; SHOTS=1 shot "clicked main window with About open"
click "Close"; check_tabs "after About app switch"

echo "=== hidden window holding clicks"
echo 'import tkinter as tk; w = tk.Toplevel(app); w.geometry("200x100+50+50"); app.update(); w.grab_set(); w.withdraw()' > $OUT/cmd.py; sleep 2
tail -1 $OUT/beat.log | grep -o "grab=[^ ]*"
click "Rename Folders"; sleep 1; check_tabs "after hidden window held clicks (1 click lost)"
click "About"; sleep 1.5
echo 'next(w for w in app.winfo_children() if type(w).__name__ == "AboutDialog").lower(app)' > $OUT/cmd.py; sleep 1.5
SHOTS=1 shot "About pushed behind tidy"
click "Home"; SHOTS=1 shot "clicked tidy: About should be in front"
click "Close"; check_tabs "after About was behind"
SHOTS=1 shot "final"
echo "=== app log"; cat $OUT/app.log
echo "=== beat log"; grep -v "gap=0.[0-3]" $OUT/beat.log | tail -250
kill $PID
