#!/bin/bash
# Real-input scenarios: window move/resize, trackpad scrolling, hovering, Finder drag and drop, idle.
set -u
OUT=/tmp/probeout; mkdir -p $OUT
SET="$HOME/Library/Application Support/tidy"; mkdir -p "$SET"
echo '{"workflow": "general"}' > "$SET/settings.json"   # update check on, like a normal install
mkdir -p /tmp/big /tmp/dnd; for i in $(seq 1 3000); do : > /tmp/big/IMG_$i.jpg; done; for i in 1 2 3; do echo $i > /tmp/dnd/drop_$i.png; done
python probe/driver.py $OUT > $OUT/app.log 2>&1 &
PID=$!
sleep 8
n=0
xy() { python - "$1" <<'PY'
import json, sys
d = json.load(open("/tmp/probeout/coords.json"))
k = sys.argv[1]
v = d.get(k) or next((v for key, v in d.items() if key.startswith(k)), None)
print(f"{v[0]} {v[1]}" if v else "")
PY
}
click() { p=$(xy "$1"); [ -n "$p" ] && cliclick "c:${p% *},${p#* }" || echo "  (no '$1')"; }
win() { python -c "import json;d=json.load(open('/tmp/probeout/coords.json'));print(*d['WIN'])"; }
shot() {
  n=$((n+1)); sleep "${2:-1.5}"
  echo "=== STEP $n: $1"; tail -1 $OUT/beat.log | cut -c1-220; echo "now $(date +%s.%N | cut -c1-13)"
  kill -0 $PID 2>/dev/null || echo "APP GONE"
  if [ -n "${SHOTS:-}" ]; then screencapture -x $OUT/s$n.png && sips -Z 640 $OUT/s$n.png >/dev/null && echo "IMG $n $(base64 -i $OUT/s$n.png | tr -d '\n')"; fi
}
alive() {
  click "Rename Folders"; sleep 1; a=$(tail -1 $OUT/beat.log | grep -o "tab=[0-9] home=[A-Za-z]*")
  click "Rename Files"; sleep 1; b=$(tail -1 $OUT/beat.log | grep -o "tab=[0-9] home=[A-Za-z]*")
  if [ "$a" = "tab=1 home=False" ] && [ "$b" = "tab=0 home=False" ]; then echo "RESULT $1: OK"; else echo "RESULT $1: STUCK ($a / $b)"; SHOTS=1 shot "stuck: $1" 0; fi
}
echo 'app.show_tab(0); app.on_drop(["/tmp/big"])' > $OUT/cmd.py; sleep 2
shot "3000 files loaded"
read X Y W H <<< "$(win)"
python probe/mouse.py drag $((X+W/2)) $((Y-12)) $((X+W/2+120)) $((Y+60)); shot "moved window by title bar"
alive "after moving window"
read X Y W H <<< "$(win)"
python probe/mouse.py drag $((X+W-3)) $((Y+H-3)) $((X+W-160)) $((Y+H-120)) 40; shot "resized smaller"
read X Y W H <<< "$(win)"
python probe/mouse.py drag $((X+W-3)) $((Y+H-3)) $((X+W+140)) $((Y+H+100)) 40; shot "resized bigger"
alive "after resizing"
read X Y W H <<< "$(win)"
for d in -8 8 -30 30; do python probe/mouse.py scroll $((X+W*3/4)) $((Y+H/2)) $d 60; done; shot "trackpad scrolling the list"
python probe/mouse.py scroll $((X+W/4)) $((Y+H/2)) -10 60; shot "scrolling the rules side"
alive "after scrolling"
click "Home"; sleep 1
python probe/mouse.py hover $((X+100)) $((Y+150)) $((X+300)) $((Y+150)) $((X+500)) $((Y+150)) $((X+700)) $((Y+150)) $((X+400)) $((Y+400)); shot "hovering over Home"
python probe/mouse.py scroll $((X+W/2)) $((Y+H/2)) -20 40; shot "scrolling on Home"
alive "after Home hover"
click "Aa"; sleep 1
python probe/mouse.py scroll $((X+W-100)) $((Y+120)) -5 20; shot "scroll on text size popup"
cliclick kp:esc; sleep 0.5; click "Rename Files"; alive "after text size popup"
echo "=== Finder drag and drop"
osascript <<'OSA'
tell application "Finder"
  activate
  set w to make new Finder window to (POSIX file "/tmp/dnd" as alias)
  set current view of w to icon view
  set bounds of w to {900, 400, 1400, 800}
end tell
OSA
sleep 2
P=$(osascript -e 'tell application "Finder" to get position of item "drop_1.png" of window 1' | tr -d ' ')
B=$(osascript -e 'tell application "Finder" to get bounds of window 1' | tr -d ' ')
echo "icon $P window $B"
IX=$(( ${P%,*} + 900 )); IY=$(( ${P#*,} + 400 + 52 ))
read X Y W H <<< "$(win)"
SHOTS=1 shot "Finder beside tidy" 0.5
python probe/mouse.py drag $IX $IY $((X+W/2)) $((Y+H/2)) 40 0.5; SHOTS=1 shot "dropped a file from Finder"
grep "Added\|status" $OUT/app.log | tail -2
p=$(xy "Rename Files"); cliclick "c:${p% *},${p#* }"; sleep 1
alive "after Finder drop"
python probe/mouse.py drag $IX $IY $((X+W/2)) $((Y+H/2)) 40 0.5; sleep 0.3
python probe/mouse.py drag $IX $IY $((X+200)) $((Y+60)) 40 0.5; shot "two more drops, one on the header"
alive "after more drops"
python probe/mouse.py drag $IX $IY $((X+W/2)) $((Y+H/2)) 20 0.1; python probe/mouse.py drag $((X+W/2)) $((Y+H/2)) 1300 700 20 0.1
shot "dragged over tidy and back out to Finder"
alive "after drag over and out"
echo "=== idle 90s"; sleep 90; alive "after 90s idle"
osascript -e 'tell application "Finder" to activate'; sleep 30
p=$(xy "Rename Files"); cliclick "c:${p% *},${p#* }"; sleep 1; alive "after 30s in background"
SHOTS=1 shot "final"
echo "=== slow beats"; grep -E "gap=([1-9]|0\.[5-9])" $OUT/beat.log | cut -c1-200 | tail -40
grep -E "CMD|ERROR" $OUT/beat.log | tail; echo "=== app log"; cat $OUT/app.log | tail -30
kill $PID
