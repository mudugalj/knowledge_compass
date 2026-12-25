#!/usr/bin/env bash
# Train mas610-run3 and keep the log. Never touches the earlier adapters.
#   bash finetune/train.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-/Users/jayaprakash/Documents/Codex/2026-12-21/.venv-rag/bin/python}
OUT=/Users/jayaprakash/Documents/ChatGPT/LLM_FineTuning/adapters/mas610-run3
if [ -e "$OUT/adapters.safetensors" ]; then
  echo "$OUT already holds a trained adapter; move it away first." >&2
  exit 1
fi
mkdir -p finetune/reports
"$PY" -m mlx_lm lora -c finetune/configs/run3.yaml 2>&1 | tee finetune/reports/run3_training.log
"$PY" -m finetune.loss_curve finetune/reports/run3_training.log
