from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

from utils.timestamp import parse_vtt_timestamp


Segment = Dict[str, object]


@dataclass
class FetchResult:
    source_type: str
    title: str
    metadata: Dict[str, object]
    metadata_path: Path
    audio_path: Optional[Path]
    segments: Optional[List[Segment]]


def _sanitize_filename(name: str, max_len: int = 120) -> str:
    name = re.sub(r"[\\/:*?\"<>|]", "_", name)
    name = re.sub(r"\s+", " ", name).strip()
    if not name:
        name = "untitled"
    return name[:max_len]


def _run(cmd: List[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)


def _is_youtube_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return "youtube.com" in host or "youtu.be" in host


def _parse_vtt_segments(vtt_path: Path) -> List[Segment]:
    lines = vtt_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    segments: List[Segment] = []

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if "-->" not in line:
            i += 1
            continue

        try:
            start_raw, end_raw = [x.strip() for x in line.split("-->", 1)]
            start = parse_vtt_timestamp(start_raw.split(" ")[0])
            end = parse_vtt_timestamp(end_raw.split(" ")[0])
        except Exception:
            i += 1
            continue

        i += 1
        text_lines: List[str] = []
        while i < len(lines) and lines[i].strip():
            text_lines.append(lines[i].strip())
            i += 1

        text = re.sub(r"<[^>]+>", "", " ".join(text_lines)).strip()
        if text:
            segments.append({"start": start, "end": end, "text": text})
        i += 1

    return segments


def _write_metadata(metadata: Dict[str, object], metadata_dir: Path, title: str) -> Path:
    metadata_dir.mkdir(parents=True, exist_ok=True)
    filename = _sanitize_filename(title) + ".json"
    path = metadata_dir / filename
    path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _fetch_youtube(url: str, output_dir: Path, metadata_dir: Path) -> FetchResult:
    workdir = output_dir / "downloads"
    workdir.mkdir(parents=True, exist_ok=True)

    dump = _run(["yt-dlp", "--dump-json", url], workdir)
    if dump.returncode != 0:
        raise RuntimeError(f"yt-dlp metadata fetch failed: {dump.stderr.strip()}")

    metadata = json.loads(dump.stdout.splitlines()[-1])
    title = str(metadata.get("title") or "youtube_episode")
    safe_title = _sanitize_filename(title)

    sub = _run(
        [
            "yt-dlp",
            "--write-auto-sub",
            "--sub-lang",
            "en",
            "--skip-download",
            "-o",
            f"{safe_title}.%(ext)s",
            url,
        ],
        workdir,
    )

    subtitle_candidates = sorted(workdir.glob(f"{safe_title}*.en*.vtt"))
    segments: Optional[List[Segment]] = None
    audio_path: Optional[Path] = None

    if sub.returncode == 0 and subtitle_candidates:
        vtt_path = subtitle_candidates[0]
        segments = _parse_vtt_segments(vtt_path)
    else:
        audio = _run(
            ["yt-dlp", "-x", "--audio-format", "mp3", "-o", f"{safe_title}.%(ext)s", url],
            workdir,
        )
        if audio.returncode != 0:
            raise RuntimeError(f"yt-dlp audio download failed: {audio.stderr.strip()}")
        matches = sorted(workdir.glob(f"{safe_title}*.mp3"))
        if not matches:
            raise RuntimeError("Audio download succeeded but mp3 file not found.")
        audio_path = matches[0]

    normalized_meta = {
        "source": "youtube",
        "title": title,
        "description": metadata.get("description", ""),
        "published": metadata.get("upload_date", ""),
        "channel": metadata.get("channel", ""),
        "webpage_url": metadata.get("webpage_url", url),
    }
    metadata_path = _write_metadata(normalized_meta, metadata_dir, safe_title)

    return FetchResult(
        source_type="youtube",
        title=title,
        metadata=normalized_meta,
        metadata_path=metadata_path,
        audio_path=audio_path,
        segments=segments,
    )


def _fetch_podcast(rss_url: str, output_dir: Path, metadata_dir: Path) -> FetchResult:
    try:
        import feedparser
    except ImportError as exc:
        raise RuntimeError("feedparser is required for RSS sources") from exc

    import requests

    feed = feedparser.parse(rss_url)
    if not feed.entries:
        raise RuntimeError("No entries found in RSS feed")

    entry = feed.entries[0]
    title = str(entry.get("title", "podcast_episode"))
    safe_title = _sanitize_filename(title)

    audio_url = None
    for enclosure in entry.get("enclosures", []):
        typ = enclosure.get("type", "")
        href = enclosure.get("href")
        if href and ("audio" in typ or href.endswith(".mp3")):
            audio_url = href
            break

    if not audio_url:
        raise RuntimeError("No audio enclosure found in first RSS entry")

    workdir = output_dir / "downloads"
    workdir.mkdir(parents=True, exist_ok=True)
    audio_path = workdir / f"{safe_title}.mp3"

    with requests.get(audio_url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with audio_path.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)

    normalized_meta = {
        "source": "podcast",
        "title": title,
        "description": entry.get("summary", ""),
        "published": entry.get("published", ""),
        "channel": feed.feed.get("title", ""),
        "rss_url": rss_url,
        "audio_url": audio_url,
    }
    metadata_path = _write_metadata(normalized_meta, metadata_dir, safe_title)

    return FetchResult(
        source_type="podcast",
        title=title,
        metadata=normalized_meta,
        metadata_path=metadata_path,
        audio_path=audio_path,
        segments=None,
    )


def fetch_source(source: str, output_dir: Path, metadata_dir: Path) -> FetchResult:
    if _is_youtube_url(source):
        return _fetch_youtube(source, output_dir, metadata_dir)
    return _fetch_podcast(source, output_dir, metadata_dir)
