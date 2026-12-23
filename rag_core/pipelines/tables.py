"""A folder tree of job files -> seven tables. Folder name = module, `<module>.properties` = run order."""

import argparse
import re
from pathlib import Path

import pandas as pd

from .parse import is_job_file, parse_job

TABLES = ("jobs", "sources", "steps", "columns", "edges", "tables", "sequence")


def read_sequence(module_dir: Path) -> list[str]:
    """Job names in run order from `job=a.json, b.json` in any `*.properties` file."""
    order = []
    for properties in sorted(module_dir.glob("*.properties")):
        for line in properties.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*job\s*=\s*(.*)", line)
            if match:
                order += [Path(name.strip()).stem for name in match[1].split(",") if name.strip()]
    return order


def module_name(root: Path, folder: Path) -> str:
    relative = folder.relative_to(root)
    return relative.as_posix() if relative.parts else root.name


def parse_folder(root: Path) -> dict[str, pd.DataFrame]:
    """Parse every job file under `root`. Each folder holding jobs is a module. An unreadable file becomes a row
    in `jobs` that says why, instead of stopping the run."""
    root = Path(root)
    rows: dict[str, list[dict]] = {name: [] for name in TABLES}
    folders = sorted({p.parent for p in root.rglob("*.json") if is_job_file(p)})
    for folder in folders:
        module, order = module_name(root, folder), read_sequence(folder)
        for position, job in enumerate(order, start=1):
            rows["sequence"].append({"module": module, "position": position, "job": job,
                                     "file_found": (folder / f"{job}.json").is_file()})
        for path in sorted(p for p in folder.glob("*.json") if is_job_file(p)):
            try:
                parsed = parse_job(path, module)
            except (ValueError, KeyError, TypeError) as error:
                rows["jobs"].append({"module": module, "job": path.stem, "issues": f"could not read: {error}"})
                continue
            parsed["job_row"]["run_order"] = order.index(path.stem) + 1 if path.stem in order else None
            rows["jobs"].append(parsed["job_row"])
            for name in ("sources", "steps", "columns", "edges", "tables"):
                rows[name] += parsed[name]
    columns = {"sequence": ["module", "position", "job", "file_found"]}
    return {name: pd.DataFrame(items, columns=columns.get(name)) for name, items in rows.items()}


def write_tables(tables: dict[str, pd.DataFrame], out: Path, fmt: str = "csv") -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, frame in tables.items():
        path = out / f"pipeline_{name}.{fmt}"
        frame.to_parquet(path, index=False) if fmt == "parquet" else frame.to_csv(path, index=False)
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse Spark pipeline job files into query-ready tables.")
    parser.add_argument("folder")
    parser.add_argument("--out", default=".")
    parser.add_argument("--format", choices=["csv", "parquet"], default="csv")
    args = parser.parse_args()
    tables = parse_folder(Path(args.folder))
    for path, (name, frame) in zip(write_tables(tables, Path(args.out), args.format), tables.items()):
        print(f"{name:9s} {len(frame):6,d} rows -> {path}")
    jobs = tables["jobs"]
    if "issues" in jobs and jobs["issues"].fillna("").ne("").any():
        print("\nFiles to review:")
        for row in jobs[jobs["issues"].fillna("") != ""].itertuples():
            print(f"  {row.module}/{row.job}: {row.issues}")


if __name__ == "__main__":
    main()
