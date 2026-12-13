#!/bin/bash
# Clicks through tidy on a Mac and records whether it still responds.
set -u
OUT=/tmp/probe; mkdir -p $OUT
SET="$HOME/Library/Application Support/tidy"; mkdir -p "$SET"
echo '{"workflow": "general", "check_updates": false}' > "$SET/settings.json"
FAKE_UPDATE=1 python probe/driver.py $OUT > $OUT/app.log 2>&1 &
PID=$!
sleep 6
cat $OUT/coords.json; echo
c() { python -c "import json;print(','.join(map(str,json.load(open('$OUT/coords.json'))['$1'])))"; }
n=0
shot() {
  n=$((n+1)); echo "=== STEP $n: $1"; sleep "${2:-1.5}"
  tail -1 $OUT/beat.log; echo "now $(date +%s.%N | cut -c1-13)"
  if ! kill -0 $PID 2>/dev/null; then echo "APP GONE"; fi
  screencapture -x $OUT/s$n.png && sips -Z 700 $OUT/s$n.png >/dev/null && echo "IMG $n $(base64 -i $OUT/s$n.png | tr -d '\n')"
}
click() { cliclick "c:$(c $1)"; }
cliclick "c:$(c status)"; sleep 3; shot "update prompt shown while app is active" 3
osascript -e 'tell application "Finder" to activate'; sleep 1; cliclick "c:$(c status)"; shot "after switching away and back"
click tab2; shot "click dimmed app while update prompt open"
click tab1; shot "Rename Folders after update prompt"
click tab0; shot "Rename Files"
click tab1; shot "Rename Folders"
click tab2; shot "Create Folders"
click home; shot "Home"
click tab0; shot "Rename Files again"
click stacked; shot "Stacked"
click columns; shot "Columns"
click theme; shot "theme menu open"
click tab1; shot "click Rename Folders while theme menu open"
click tab2; shot "Create Folders after menu"
click text; shot "Aa menu open"
cliclick kp:esc; shot "Esc"
click tab0; shot "Rename Files after Aa"
click workflow; shot "workflow menu"
click home; shot "click Home while workflow menu open"
click tab1; shot "Rename Folders after workflow"
for i in 1 2 3 4 5; do click tab0; sleep 0.2; click tab1; sleep 0.2; click tab2; sleep 0.2; click home; sleep 0.2; done
shot "after rapid switching"
click preset; shot "presets menu (Rename Files)"
click tab2; shot "Create Folders after presets menu"
click tab0; shot "final Rename Files"
URL=$(grep -o "https://img.shields.io/badge/Download-tidy.exe[^)]*" README.md); curl -s "$URL" -o $OUT/badge.svg; grep -c "<image" $OUT/badge.svg; qlmanage -t -s 600 -o $OUT $OUT/badge.svg >/dev/null 2>&1; ls $OUT; echo "BADGE $(base64 -i $OUT/badge.svg.png | tr -d "\n")"
echo "=== app log"; cat $OUT/app.log
echo "=== beat log tail"; tail -40 $OUT/beat.log
kill $PID
