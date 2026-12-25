#!/usr/bin/env bash
# Train one MAS610 run and keep the log. Never overwrites a trained adapter.
#   bash finetune/train.sh                          # run3 settings (refuses: run3 is already trained)
#   FT_RUN=run4 bash finetune/train.sh              # a new run; see `python -m finetune.settings`
# Settings: FT_RUN, FT_BASE, FT_ADAPTERS (finetune/settings.py), FT_CONFIG (default finetune/configs/run3.yaml).
# The base model, data and adapter folder given here replace the ones written in the config file.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
CONFIG=${FT_CONFIG:-finetune/configs/run3.yaml}
setting() { "$PY" -c "from finetune import settings; print(settings.$1())"; }
RUN=$(setting run)
BASE=$(setting base)
OUT=$(setting adapter)
DATA=$(setting data_dir)
REPORTS=$(setting reports_dir)

if [ -e "$OUT/adapters.safetensors" ]; then
  echo "$OUT already holds a trained adapter. Choose a new name, e.g. FT_RUN=run5, or move that folder away." >&2
  exit 1
fi
[ -d "$BASE" ] || { echo "Base model folder not found: $BASE (set FT_BASE)." >&2; exit 1; }
[ -f "$DATA/train.jsonl" ] || { echo "No training data in $DATA. Run: FT_RUN=$RUN $PY -m finetune.build_data" >&2; exit 1; }

mkdir -p "$OUT" "$REPORTS"
echo "Training $RUN: base $BASE, data $DATA, adapter $OUT, config $CONFIG"
"$PY" -m mlx_lm lora -c "$CONFIG" --model "$BASE" --data "$DATA" --adapter-path "$OUT" 2>&1 \
  | tee "$REPORTS/${RUN}_training.log"
"$PY" -m finetune.loss_curve "$REPORTS/${RUN}_training.log"
