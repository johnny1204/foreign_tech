from __future__ import annotations


def seconds_to_srt_timestamp(seconds: float) -> str:
    """Convert seconds into SRT timestamp format (HH:MM:SS,mmm)."""
    total_ms = max(0, int(round(seconds * 1000)))
    ms = total_ms % 1000
    total_seconds = total_ms // 1000
    sec = total_seconds % 60
    total_minutes = total_seconds // 60
    minute = total_minutes % 60
    hour = total_minutes // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def parse_vtt_timestamp(ts: str) -> float:
    """Parse WebVTT timestamps such as HH:MM:SS.mmm or MM:SS.mmm."""
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        hour = int(parts[0])
        minute = int(parts[1])
        sec = float(parts[2])
    elif len(parts) == 2:
        hour = 0
        minute = int(parts[0])
        sec = float(parts[1])
    else:
        raise ValueError(f"Unsupported VTT timestamp: {ts}")
    return hour * 3600 + minute * 60 + sec
