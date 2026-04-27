from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from utils.timestamp import seconds_to_srt_timestamp


Segment = Dict[str, object]


def write_srt(segments: List[Segment], srt_path: Path) -> None:
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []

    for idx, seg in enumerate(segments, start=1):
        start = seconds_to_srt_timestamp(float(seg["start"]))
        end = seconds_to_srt_timestamp(float(seg["end"]))
        text = str(seg.get("text", "")).strip() or "..."
        lines.append(str(idx))
        lines.append(f"{start} --> {end}")
        lines.append(text)
        lines.append("")

    srt_path.write_text("\n".join(lines), encoding="utf-8")
