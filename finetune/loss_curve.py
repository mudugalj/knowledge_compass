"""Turn an mlx_lm training log into finetune/reports/run3_loss.csv and run3_loss.md (table plus a text chart).

    python -m finetune.loss_curve finetune/reports/run3_training.log
"""

import re
import sys
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def parse(text: str):
    train, val = [], []
    for line in ANSI.sub("", text).splitlines():
        m = re.match(r"\s*(\d+)\s+val\s+([\d.]+)", line)
        if m:
            val.append((int(m[1]), float(m[2])))
            continue
        m = re.match(r"\s*(\d+)\s+([\d.]+)\s+[▲▼=]?\s*([\d.]+)", line)
        if m:
            train.append((int(m[1]), float(m[2])))
    return train, val


def main(path: str) -> None:
    log = Path(path)
    train, val = parse(log.read_text(errors="replace"))
    out = log.parent
    rows = sorted({i for i, _ in train} | {i for i, _ in val})
    t, v = dict(train), dict(val)
    (out / "run3_loss.csv").write_text("iteration,train_loss,val_loss\n" + "\n".join(
        f"{i},{t.get(i, '')},{v.get(i, '')}" for i in rows) + "\n")
    lines = ["# mas610-run3 loss curve", "", f"From `{log.name}`. Train loss is the mean over each 50-iteration report; "
             "validation loss is on 100 validation examples.", "", "| Iteration | Train loss | Validation loss |",
             "| --- | --- | --- |"]
    lines += [f"| {i} | {t.get(i, '')} | {v.get(i, '')} |" for i in rows if i in v or i % 200 == 0]
    if val:
        best = min(val, key=lambda x: x[1])
        lines += ["", f"Lowest validation loss: **{best[1]:.3f}** at iteration {best[0]}.", "", "```text"]
        top = max(x for _, x in val)
        for i, x in val:
            lines.append(f"{i:>5} val {x:6.3f} " + "█" * max(1, round(40 * x / top)))
        lines.append("```")
    (out / "run3_loss.md").write_text("\n".join(lines) + "\n")
    print(f"{len(train)} train points, {len(val)} validation points -> {out / 'run3_loss.md'}")


if __name__ == "__main__":
    main(sys.argv[1])
