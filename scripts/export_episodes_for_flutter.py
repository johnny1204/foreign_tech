from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Optional


def slugify(name: str) -> str:
    s = name.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s or "episode"


def read_metadata(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def infer_duration_sec(segments_ja_path: Path) -> Optional[float]:
    if not segments_ja_path.exists():
        return None
    try:
        segments = json.loads(segments_ja_path.read_text(encoding="utf-8"))
        if not isinstance(segments, list) or not segments:
            return None
        end_values = [float(seg.get("end", 0.0)) for seg in segments if isinstance(seg, dict)]
        if not end_values:
            return None
        return max(end_values)
    except Exception:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Export pipeline outputs into Flutter episodes directory")
    parser.add_argument("--output-dir", default="./output", help="Pipeline output directory")
    parser.add_argument("--episodes-dir", default="./episodes", help="Flutter episodes root")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing episode directory")
    parser.add_argument("--include-smoke", action="store_true", help="Include files prefixed with _smoke")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve()
    episodes_dir = Path(args.episodes_dir).resolve()
    audio_dir = output_dir / "audio"
    subtitles_dir = output_dir / "subtitles"
    metadata_dir = output_dir / "metadata"

    episodes_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for srt in sorted(subtitles_dir.glob("*.ja.srt")):
        title = srt.name[: -len(".ja.srt")]
        if not args.include_smoke and title.startswith("_smoke"):
            continue

        audio = audio_dir / f"{title}.ja.mp3"
        if not audio.exists():
            print(f"skip (audio missing): {title}")
            continue

        meta_path = metadata_dir / f"{title}.json"
        seg_ja_path = metadata_dir / f"{title}.segments.ja.json"
        meta_raw = read_metadata(meta_path) if meta_path.exists() else {}
        duration_sec = infer_duration_sec(seg_ja_path)

        episode_id = slugify(title)
        dst = episodes_dir / episode_id
        if dst.exists():
            if args.overwrite:
                shutil.rmtree(dst)
            else:
                print(f"skip (exists): {dst}")
                continue
        dst.mkdir(parents=True, exist_ok=True)

        shutil.copy2(audio, dst / "audio.mp3")
        shutil.copy2(srt, dst / "subtitle.ja.srt")

        metadata = {
            "id": episode_id,
            "title": title,
            "source_type": "youtube_or_podcast",
            "source_url": meta_raw.get("url") or meta_raw.get("source_url") or "",
            "published": str(meta_raw.get("published") or ""),
            "channel": str(meta_raw.get("channel") or ""),
            "description": str(meta_raw.get("description") or ""),
            "duration_sec": duration_sec,
        }
        (dst / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        count += 1
        print(f"exported: {episode_id}")

    print(f"done: {count} episode(s) -> {episodes_dir}")


if __name__ == "__main__":
    main()
