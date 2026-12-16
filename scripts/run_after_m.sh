#!/usr/bin/env bash
# Wait until experiment M (run_sweep.sh) has finished, then run experiment T and
# analyse it. Start it inside its own tmux session:
#   tmux new -s task
#   bash $REPO/scripts/run_after_m.sh                 # start as soon as M ends
#   NOT_BEFORE=06:00 bash $REPO/scripts/run_after_m.sh # and not before 06:00
set -u
GAIA="${GAIA:-/home/user/Desktop/gaia-experiment-main}"
REPO="${REPO:-/home/user/Desktop/test}"
NOT_BEFORE="${NOT_BEFORE:-}"
LOG="$HOME/exp_task_$(date +%m%d_%H%M).log"

echo "[$(date '+%F %T')] 실험 M(run_sweep.sh)이 끝나기를 기다리는 중..." | tee -a "$LOG"
while pgrep -f "bash [^ ]*run_sweep\.sh" >/dev/null; do sleep 60; done
echo "[$(date '+%F %T')] 실험 M 종료: $(find "$GAIA/output/ma" -name agent_c0.json | wc -l)회 결과" | tee -a "$LOG"

if [[ -n "$NOT_BEFORE" ]]; then
  target=$(date -d "$NOT_BEFORE" +%s); now=$(date +%s)
  if (( target > now )); then
    echo "[$(date '+%F %T')] $NOT_BEFORE 까지 대기" | tee -a "$LOG"
    sleep $((target - now))
  fi
fi

mn -c >/dev/null 2>&1
cd "$REPO/scripts" || exit 2
MANIFEST="$REPO/scripts/manifest_task/manifest.json" OUT_ROOT="$GAIA/output/task" \
  ./run_sweep.sh 2>&1 | tee -a "$LOG"
python3 analyze_task.py --results "$GAIA/output/task" --out "$REPO/report_task" 2>&1 | tee -a "$LOG"
echo "[$(date '+%F %T')] 실험 T 종료" | tee -a "$LOG"
