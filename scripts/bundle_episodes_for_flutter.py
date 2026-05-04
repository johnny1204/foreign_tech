from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Bundle episodes into flutter assets")
    parser.add_argument("--episodes-dir", default="./episodes", help="Source episodes directory")
    parser.add_argument(
        "--assets-dir",
        default="./flutter_player/assets/episodes",
        help="Destination assets episodes directory",
    )
    args = parser.parse_args()

    src_root = Path(args.episodes_dir).resolve()
    dst_root = Path(args.assets_dir).resolve()

    if not src_root.exists() or not src_root.is_dir():
        raise FileNotFoundError(f"episodes directory not found: {src_root}")

    if dst_root.exists():
        shutil.rmtree(dst_root)
    dst_root.mkdir(parents=True, exist_ok=True)

    index: dict[str, object] = {"version": 1, "files": []}
    files = []
    for src in sorted(src_root.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(src_root).as_posix()
        dst = dst_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        files.append(rel)

    index["files"] = files
    (dst_root / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"bundled files: {len(files)} -> {dst_root}")


if __name__ == "__main__":
    main()
