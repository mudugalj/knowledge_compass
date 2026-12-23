"""Load or remove a cell lineage asset. The data stays in data/lineage/<name>, which git ignores.

    python -m prep.lineage cells.json --name my-lineage --workspace MAS610
    python -m prep.lineage --remove my-lineage
"""

import argparse
from pathlib import Path
import shutil

from rag_core.dataset_removal import delete_dataset, plan_removal
from rag_core.datasets import saved_datasets
from rag_core.ingest import ingest
from rag_core.lineage.load import load_file
from rag_core.secrets import load_local_env
from rag_core.workspaces import save_workspace, saved_workspaces, delete_workspace

ROOT = Path(__file__).resolve().parents[1] / "data" / "lineage"


def add(source: Path, name: str, workspace: str | None):
    for note in load_file(source, ROOT / name):
        print(note)
    ingest(str(ROOT / name), name)
    if workspace:
        parts = saved_workspaces().get(workspace, [])
        save_workspace(workspace, [*parts, name])
        print(f"Added {name} to workspace {workspace}.")


def remove(name: str):
    for workspace, parts in saved_workspaces().items():
        if name in parts:
            rest = [p for p in parts if p != name]
            save_workspace(workspace, rest) if rest else delete_workspace(workspace)
    if name in saved_datasets():
        delete_dataset(plan_removal(name))
    shutil.rmtree(ROOT / name, ignore_errors=True)
    print(f"Removed {name}: workspace entries, dataset, indexes and {ROOT / name}. Your JSON file is untouched.")


if __name__ == "__main__":
    load_local_env()
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("json", nargs="?", type=Path)
    args.add_argument("--name", default="cell-lineage")
    args.add_argument("--workspace")
    args.add_argument("--remove", metavar="NAME")
    opts = args.parse_args()
    if opts.remove:
        remove(Path(opts.remove).name)
    elif opts.json:
        add(opts.json, Path(opts.name).name, opts.workspace)
    else:
        args.error("Give a JSON file, or --remove NAME.")
