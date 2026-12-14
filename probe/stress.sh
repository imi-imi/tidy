#!/bin/bash
# Repeats the dialog flows many times with real clicks and counts the times tidy gets stuck.
set -u
OUT=/tmp/probeout; mkdir -p $OUT
SET="$HOME/Library/Application Support/tidy"; mkdir -p "$SET"
echo '{"check_updates": false, "workflow": "general"}' > "$SET/settings.json"
python probe/driver.py $OUT > $OUT/app.log 2>&1 &
PID=$!
sleep 7
xy() { python - "$1" <<'PY'
import json, sys
d = json.load(open("/tmp/probeout/coords.json"))
k = sys.argv[1]
v = d.get(k) or next((v for key, v in d.items() if key.startswith(k)), None)
print(f"{v[0]},{v[1]}" if v else "")
PY
}
click() { p=$(xy "$1"); [ -n "$p" ] && cliclick "c:$p"; }
tops() { tail -1 $OUT/beat.log | grep -o "tops=\[[^]]*\]"; }
bad=0
click "Rename Files"; sleep 0.5; p=$(xy "Add prefix"); cliclick "c:$((${p%,*}+150)),${p#*,}" t:"T_"
for i in $(seq 1 ${N:-15}); do
  click "Presets"; sleep ${D:-0.4}; click "＋  Save"; sleep ${D:-0.4}; cliclick t:"p$i" kp:return; sleep 1
  t=$(tops)
  if [ "$t" != "tops=[]" ]; then bad=$((bad+1)); echo "SAVE $i STUCK $t"; tail -3 $OUT/beat.log | cut -c1-250
    screencapture -x $OUT/b$i.png && sips -Z 640 $OUT/b$i.png >/dev/null && echo "IMG b$i $(base64 -i $OUT/b$i.png | tr -d '\n')"
    click "Cancel"; sleep 1; echo "  after Cancel click: $(tops)"
    [ "$(tops)" != "tops=[]" ] && { cliclick kp:esc; sleep 1; echo "  after Esc: $(tops)"; }
  else echo "SAVE $i ok"; fi
  click "Rename Folders"; sleep 0.5; click "Rename Files"; sleep 0.5
done
for i in $(seq 1 ${N:-15}); do
  click "About"; sleep ${D:-0.4}; click "Close"; sleep 0.8
  t=$(tops); if [ "$t" != "tops=[]" ]; then bad=$((bad+1)); echo "ABOUT $i STUCK $t"; cliclick kp:esc; sleep 1; else echo "ABOUT $i ok"; fi
done
for i in $(seq 1 ${N:-15}); do
  click "Workflow"; sleep ${D:-0.4}; click "Rename Folders"; sleep 0.5; click "Aa"; sleep ${D:-0.4}; click "Home"; sleep 0.5
  click "Rename Files"; sleep 0.6
  l=$(tail -1 $OUT/beat.log | grep -o "tab=[0-9] home=[A-Za-z]*"); [ "$l" = "tab=0 home=False" ] && echo "MENUS $i ok" || { bad=$((bad+1)); echo "MENUS $i STUCK $l"; }
done
echo "TOTAL STUCK $bad"
echo "=== keys/clicks"; grep -E "KEY|CMD" $OUT/beat.log | tail -80
kill $PID
