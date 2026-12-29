#!/bin/bash
# Dry run with mock image tools, in a sandbox next to this file. Usage: bash tests/dryrun.sh 1
# One full dry run in a fresh root. Usage: run.sh <n>
set -u
N=${1:-1}; T="$(cd "$(dirname "$0")" && pwd)"; SB="$T/../sb.py"
export HOME=$T/home_$N PATH=$T/bin:$PATH FLAGDIR=$T/flags_$N  # sandbox: never touches your real ~/.claude
rm -rf "$HOME" "$T/root_$N" "$FLAGDIR"; mkdir -p "$HOME" "$FLAGDIR"
chmod +x "$T/bin/google-chrome" 2>/dev/null
R=$T/root_$N; sb(){ python3 "$SB" --root "$R" "$@"; }
sb init >/dev/null; sb preflight >/dev/null
sb split $T/batch.txt; sb split $T/batch.txt   # 2nd split must create nothing
for J in 1 2 3; do
  F=$(ls -d $R/0$J-*)
  sb stage $J reference >/dev/null
  python3 $T/mock_maker.py "$F"
  sb time $J >/dev/null; sb stage $J timing >/dev/null; sb stage $J frames >/dev/null
  sb render $J >/dev/null; sb export $J >/dev/null
  sb qa $J | python3 -c "import json,sys;d=json.load(sys.stdin);print('QA',$J,d['score'],d['failed'])"
  sb stage $J board >/dev/null; sb stage $J review >/dev/null
  sb stage $J images 2>&1 | grep -q REFUSED && echo "gate ok $J"
  sb stage $J approved 2>&1 | grep -q REFUSED && echo "user-only gate ok $J"
  sb stage $J approved --by-user >/dev/null; sb stage $J images >/dev/null
  if [ $J = 1 ]; then CRASH_AFTER=2 python3 $T/mock_gen.py $SB $R $J $F; echo "crashed rc=$?"; fi
  python3 $T/mock_gen.py $SB $R $J $F
  sb stage $J videos --note "no video tool in dry run" >/dev/null; sb stage $J pushed >/dev/null
done
sb next | python3 -c "import json,sys;print('stages',[j['stage'] for j in json.load(sys.stdin)])"
