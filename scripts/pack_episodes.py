from __future__ import annotations

import argparse
import zipfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create episodes.zip for Flutter import")
    parser.add_argument("--episodes-dir", default="./episodes", help="Episodes root directory")
    parser.add_argument("--out", default="./dist/episodes.zip", help="Output zip path")
    args = parser.parse_args()

    episodes_dir = Path(args.episodes_dir).resolve()
    out_path = Path(args.out).resolve()

    if not episodes_dir.exists() or not episodes_dir.is_dir():
        raise FileNotFoundError(f"Episodes directory not found: {episodes_dir}")

    files = [p for p in episodes_dir.rglob("*") if p.is_file()]
    if not files:
        raise RuntimeError(f"No files found under {episodes_dir}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            arc = f.relative_to(episodes_dir.parent)  # include top-level "episodes/"
            zf.write(f, arcname=str(arc).replace("\\", "/"))

    print(f"created: {out_path}")
    print(f"files: {len(files)}")


if __name__ == "__main__":
    main()
