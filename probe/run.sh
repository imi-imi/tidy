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
click "Rename Files"; sleep 0.5; click "Presets"; shot "presets menu"
click "＋  Save"; shot "save preset dialog"
cliclick t:"probe"; cliclick kp:return; shot "saved preset"
check_tabs "after Save preset"
click "Presets"; sleep 1; click "＋  Save"; sleep 1.5; cliclick kp:esc; shot "save preset cancelled"
check_tabs "after Save preset cancel"
click "Workflow"; sleep 1; click "Home"; shot "workflow menu then Home"
click "Aa"; sleep 1; click "Rename Files"; shot "Aa then tab"
for i in 1 2 3 4 5 6; do click "Rename Files"; sleep 0.15; click "Rename Folders"; sleep 0.15; click "Create Folders"; sleep 0.15; click "Duplicates"; sleep 0.15; click "Home"; sleep 0.15; done
shot "after rapid switching"
for i in 1 2 3; do click "About"; sleep 0.8; click "Close"; sleep 0.5; click "Rename Folders"; sleep 0.4; done
check_tabs "after About x3"
SHOTS=1 shot "final"
echo "=== app log"; cat $OUT/app.log
echo "=== beat log tail"; tail -5 $OUT/beat.log
kill $PID
