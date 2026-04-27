from __future__ import annotations

import argparse
import gc
import json
import logging
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
import yaml

from stages.fetch import fetch_source
from stages.publish import update_feed
from stages.srt import write_srt
from stages.stt import transcribe_audio
from stages.translate import summarize_text, translate_segments
from stages.tts import synthesize_tts_mp3


Segment = Dict[str, object]


def setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s [%(levelname)s] %(message)s")


def load_config(path: Path) -> Dict[str, object]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def sanitize_filename(name: str, max_len: int = 120) -> str:
    name = re.sub(r"[\\/:*?\"<>|]", "_", name)
    name = re.sub(r"\s+", " ", name).strip()
    return (name or "episode")[:max_len]


def unload_gpu_memory() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def _endpoint_root(endpoint_base: str) -> str:
    base = endpoint_base.rstrip("/")
    if base.endswith("/v1"):
        return base[: -len("/v1")]
    return base


def _api_prefixes(endpoint_base: str) -> List[str]:
    root = _endpoint_root(endpoint_base).rstrip("/")
    compat = endpoint_base.rstrip("/")
    return [root + "/api/v1", compat]


def _try_post_candidates(candidates: List[Tuple[str, Optional[dict]]], timeout: int = 10) -> bool:
    for url, payload in candidates:
        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            if resp.status_code < 400:
                return True
        except Exception:
            continue
    return False


def _try_get_json(urls: List[str], timeout: int = 10) -> Optional[dict]:
    for url in urls:
        try:
            resp = requests.get(url, timeout=timeout)
            if resp.status_code < 400:
                return resp.json()
        except Exception:
            continue
    return None


def unload_lmstudio_model(endpoint_base: str, model_id: str, strict: bool = True) -> None:
    candidates: List[Tuple[str, Optional[dict]]] = []
    for prefix in _api_prefixes(endpoint_base):
        candidates.extend(
            [
                (prefix + "/models/unload", {"instance_id": model_id}),
                (prefix + "/models/unload", {"model": model_id}),
                (prefix + "/models/unload", {"id": model_id}),
            ]
        )

    ok = _try_post_candidates(candidates, timeout=5)
    if not ok and strict:
        raise RuntimeError(f"Failed to unload LM Studio model: {model_id}")
    if not ok and not strict:
        logging.warning("LM Studio unload failed for model '%s'. Continuing.", model_id)


def unload_all_lmstudio_models(endpoint_base: str, strict: bool = True) -> None:
    list_urls = [prefix + "/models" for prefix in _api_prefixes(endpoint_base)]
    payload = _try_get_json(list_urls, timeout=5)
    if not payload or "data" not in payload or not isinstance(payload["data"], list):
        if strict:
            raise RuntimeError("Failed to list models before unload.")
        logging.warning("LM Studio models list is unavailable. Skipping unload-all.")
        return

    ids: List[str] = []
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id:
            continue
        # Try to unload only likely loaded models if state exists.
        state = str(item.get("state", "")).lower()
        status = str(item.get("status", "")).lower()
        is_loaded = bool(item.get("loaded")) or bool(item.get("is_loaded"))
        if state in {"loaded", "active"} or status in {"loaded", "active"} or is_loaded:
            ids.append(model_id)

    # If loaded-state information is absent, fallback to known IDs in list.
    if not ids:
        ids = [str(item.get("id")) for item in payload["data"] if isinstance(item, dict) and item.get("id")]

    failures = 0
    for model_id in ids:
        try:
            unload_lmstudio_model(endpoint_base, model_id, strict=True)
        except Exception:
            failures += 1

    if failures and strict:
        raise RuntimeError(f"Failed to unload {failures} model(s) in LM Studio.")
    if failures and not strict:
        logging.warning("LM Studio unload-all completed with %d failure(s).", failures)


def load_lmstudio_model(
    endpoint_base: str,
    model: str,
    strict: bool = True,
    wait_seconds: int = 120,
) -> None:
    candidates: List[Tuple[str, Optional[dict]]] = []
    for prefix in _api_prefixes(endpoint_base):
        candidates.extend(
            [
                (prefix + "/models/load", {"model": model}),
                (prefix + "/models/load", {"id": model}),
                (prefix + "/models/load", {"modelKey": model}),
            ]
        )
    ok = _try_post_candidates(candidates)

    if not ok and strict:
        raise RuntimeError(
            f"Failed to explicitly load LM Studio model: {model}. "
            "Set correct LM Studio management endpoints or disable strict mode."
        )

    # Wait until the model can actually answer requests.
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            probe = requests.post(
                endpoint_base.rstrip("/") + "/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                    "temperature": 0,
                },
                timeout=30,
            )
            if probe.status_code < 400:
                return
        except Exception:
            pass
        time.sleep(1.0)

    if strict:
        raise RuntimeError(f"LM Studio model did not become ready within {wait_seconds}s: {model}")
    logging.warning("Model readiness probe timed out for %s", model)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _normalize_segments_for_translation(
    segments: List[Segment],
    enabled: bool = True,
    min_chars: int = 40,
    max_chars: int = 220,
    max_gap_sec: float = 1.2,
) -> List[Segment]:
    """Merge short/fragmented adjacent segments before translation.

    Whisper/VTT outputs often split phrases at awkward boundaries. Merging reduces
    translation quality loss from missing context.
    """
    if not enabled or not segments:
        return segments

    normalized: List[Segment] = []
    buf: Optional[Segment] = None

    def _flush() -> None:
        nonlocal buf
        if buf is not None:
            buf["text"] = re.sub(r"\s+", " ", str(buf.get("text", "")).strip())
            if str(buf["text"]):
                normalized.append(buf)
            buf = None

    for seg in segments:
        text = re.sub(r"\s+", " ", str(seg.get("text", "")).strip())
        if not text:
            continue

        if buf is None:
            buf = {"start": float(seg["start"]), "end": float(seg["end"]), "text": text}
            continue

        buf_text = str(buf.get("text", ""))
        gap = float(seg["start"]) - float(buf["end"])
        should_merge = False

        if gap <= max_gap_sec and len(buf_text) + 1 + len(text) <= max_chars:
            # Merge when buffer is short or appears to end mid-sentence.
            if len(buf_text) < min_chars:
                should_merge = True
            elif not re.search(r"[.!?。！？]$", buf_text):
                should_merge = True

        if should_merge:
            buf["text"] = (buf_text + " " + text).strip()
            buf["end"] = float(seg["end"])
        else:
            _flush()
            buf = {"start": float(seg["start"]), "end": float(seg["end"]), "text": text}

    _flush()
    return normalized


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_resume_inputs(segments_en_path: Path) -> Tuple[str, Dict[str, object], List[Segment]]:
    if not segments_en_path.exists():
        raise FileNotFoundError(f"segments file not found: {segments_en_path}")

    segments_obj = _read_json(segments_en_path)
    if not isinstance(segments_obj, list):
        raise RuntimeError(f"invalid segments json (expected list): {segments_en_path}")
    segments = segments_obj

    stem = segments_en_path.name
    suffix = ".segments.en.json"
    if stem.endswith(suffix):
        title_base = stem[: -len(suffix)]
    else:
        title_base = segments_en_path.stem

    metadata_path = segments_en_path.with_name(f"{title_base}.json")
    metadata: Dict[str, object] = {}
    if metadata_path.exists():
        metadata_obj = _read_json(metadata_path)
        if isinstance(metadata_obj, dict):
            metadata = metadata_obj

    title = str(metadata.get("title") or title_base)
    return title, metadata, segments


def _load_translated_inputs(segments_ja_path: Path) -> Tuple[str, Dict[str, object], List[Segment]]:
    if not segments_ja_path.exists():
        raise FileNotFoundError(f"translated segments file not found: {segments_ja_path}")

    segments_obj = _read_json(segments_ja_path)
    if not isinstance(segments_obj, list):
        raise RuntimeError(f"invalid translated segments json (expected list): {segments_ja_path}")
    segments = segments_obj

    stem = segments_ja_path.name
    suffix = ".segments.ja.json"
    if stem.endswith(suffix):
        title_base = stem[: -len(suffix)]
    else:
        title_base = segments_ja_path.stem

    metadata_path = segments_ja_path.with_name(f"{title_base}.json")
    metadata: Dict[str, object] = {}
    if metadata_path.exists():
        metadata_obj = _read_json(metadata_path)
        if isinstance(metadata_obj, dict):
            metadata = metadata_obj

    title = str(metadata.get("title") or title_base)
    return title, metadata, segments


def run_pipeline(
    source: Optional[str],
    config: Dict[str, object],
    skip_tts: bool,
    skip_publish: bool,
    resume_from: str,
    segments_en_path: Optional[Path],
    segments_ja_path: Optional[Path],
) -> None:
    pipeline_cfg = config.get("pipeline", {})
    output_dir = Path(str(pipeline_cfg.get("output_dir", "./output"))).resolve()
    metadata_dir = output_dir / "metadata"
    subtitle_dir = output_dir / "subtitles"
    audio_dir = output_dir / "audio"

    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir.mkdir(parents=True, exist_ok=True)
    subtitle_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    metadata: Dict[str, object]
    title: str
    segments: List[Segment]
    translated_segments: List[Segment]

    if resume_from == "stage3":
        if not segments_en_path:
            raise RuntimeError("--segments-en is required for --resume-from stage3")
        logging.info("Resume mode: start from Stage 3 using %s", segments_en_path)
        title, metadata, segments = _load_resume_inputs(segments_en_path.resolve())
        safe_title = sanitize_filename(title)
    elif resume_from == "stage3b":
        if not segments_en_path:
            raise RuntimeError("--segments-en is required for --resume-from stage3b")
        logging.info("Resume mode: start from Stage 3b using %s", segments_en_path)
        title, metadata, segments = _load_resume_inputs(segments_en_path.resolve())
        safe_title = sanitize_filename(title)
    elif resume_from == "stage4b":
        if not segments_ja_path:
            raise RuntimeError("--segments-ja is required for --resume-from stage4b")
        logging.info("Resume mode: start from Stage 4b using %s", segments_ja_path)
        title, metadata, translated_segments = _load_translated_inputs(segments_ja_path.resolve())
        safe_title = sanitize_filename(title)
        segments = []
    else:
        if not source:
            raise RuntimeError("--source is required unless --resume-from stage3 is used")
        logging.info("Stage 1: fetch source")
        fetch = fetch_source(source, output_dir, metadata_dir)
        title = fetch.title
        metadata = fetch.metadata
        safe_title = sanitize_filename(title)

        if fetch.segments and pipeline_cfg.get("skip_stt_if_subtitle_exists", True):
            logging.info("Stage 2: skip STT (subtitle found)")
            segments = fetch.segments
        else:
            if not fetch.audio_path:
                raise RuntimeError("Audio path is missing for STT stage")
            whisper_cfg = config.get("whisper", {})
            logging.info("Stage 2: STT with faster-whisper")
            segments = transcribe_audio(
                audio_path=fetch.audio_path,
                model_name=str(whisper_cfg.get("model", "large-v3")),
                device=str(whisper_cfg.get("device", "cuda")),
                language=str(whisper_cfg.get("language", "en")),
            )
        write_json(metadata_dir / f"{safe_title}.segments.en.json", segments)

    lm_cfg = config.get("lm_studio", {})
    endpoint = str(lm_cfg.get("endpoint", "http://localhost:1234/v1"))
    strict_model_control = bool(lm_cfg.get("strict_model_control", True))
    strict_unload = bool(lm_cfg.get("strict_unload", False))
    summarize_model = str(lm_cfg.get("summarize_model", "gemma4"))
    translate_model = str(lm_cfg.get("translate_model", "mitmul/plamo-2-translate"))
    model_ready_timeout = int(lm_cfg.get("model_ready_timeout_sec", 120))
    translate_force_plain = bool(lm_cfg.get("translate_force_plain_text_per_segment", False))
    translate_max_segments_per_chunk = int(lm_cfg.get("translate_max_segments_per_chunk", 12))
    translate_source_lang = str(lm_cfg.get("translate_source_lang", "English"))
    translate_target_lang = str(lm_cfg.get("translate_target_lang", "Japanese"))
    translate_preset = lm_cfg.get("translate_preset")
    if translate_preset is not None:
        translate_preset = str(translate_preset)

    # Improve translation context by merging fragmented STT/VTT segments.
    merge_enabled = bool(pipeline_cfg.get("merge_segments_before_translate", True))
    merge_min_chars = int(pipeline_cfg.get("merge_min_chars", 40))
    merge_max_chars = int(pipeline_cfg.get("merge_max_chars", 220))
    merge_max_gap_sec = float(pipeline_cfg.get("merge_max_gap_sec", 1.2))

    summary_path = metadata_dir / f"{safe_title}.summary.ja.txt"
    summary_ja = ""
    srt_path = subtitle_dir / f"{safe_title}.ja.srt"

    if resume_from == "stage4b":
        logging.info("Stage 3a: skip summarize (resume-from stage4b)")
        if summary_path.exists():
            summary_ja = summary_path.read_text(encoding="utf-8")
        logging.info("Stage 3b: skip translate (resume-from stage4b)")
    else:
        if resume_from == "stage3b":
            logging.info("Stage 3a: skip summarize (resume-from stage3b)")
            if summary_path.exists():
                summary_ja = summary_path.read_text(encoding="utf-8")
            elif not skip_publish:
                raise RuntimeError(
                    f"Summary file is required for publish when resuming from stage3b: {summary_path}"
                )
        else:
            logging.info("Stage 3a: summarize")
            unload_lmstudio_model(endpoint, summarize_model, strict=strict_unload)
            unload_lmstudio_model(endpoint, translate_model, strict=strict_unload)
            load_lmstudio_model(
                endpoint_base=endpoint,
                model=summarize_model,
                strict=strict_model_control,
                wait_seconds=model_ready_timeout,
            )
            full_text_en = "\n".join(str(s.get("text", "")).strip() for s in segments if s.get("text"))
            summary_ja = summarize_text(
                full_text_en=full_text_en,
                endpoint_base=endpoint,
                model=summarize_model,
            )
            summary_path.write_text(summary_ja, encoding="utf-8")
            unload_lmstudio_model(endpoint, summarize_model, strict=strict_unload)
            unload_gpu_memory()

        logging.info("Stage 3b: translate")
        segments_for_translate = _normalize_segments_for_translation(
            segments=segments,
            enabled=merge_enabled,
            min_chars=merge_min_chars,
            max_chars=merge_max_chars,
            max_gap_sec=merge_max_gap_sec,
        )
        if len(segments_for_translate) != len(segments):
            logging.info(
                "Stage 3b: merged segments for translation: %d -> %d",
                len(segments),
                len(segments_for_translate),
            )
        unload_lmstudio_model(endpoint, translate_model, strict=strict_unload)
        load_lmstudio_model(
            endpoint_base=endpoint,
            model=translate_model,
            strict=strict_model_control,
            wait_seconds=model_ready_timeout,
        )
        translated_segments = translate_segments(
            segments=segments_for_translate,
            endpoint_base=endpoint,
            model=translate_model,
            token_limit=int(pipeline_cfg.get("chunk_tokens", 3000)),
            force_plain_text_per_segment=translate_force_plain,
            max_segments_per_chunk=translate_max_segments_per_chunk,
            source_lang=translate_source_lang,
            target_lang=translate_target_lang,
            preset=translate_preset,
        )
        write_json(metadata_dir / f"{safe_title}.segments.ja.json", translated_segments)
        unload_lmstudio_model(endpoint, translate_model, strict=strict_unload)
        unload_gpu_memory()

        logging.info("Stage 4a: generate SRT")
        write_srt(translated_segments, srt_path)

    mp3_path = audio_dir / f"{safe_title}.ja.mp3"
    if skip_tts:
        logging.info("Stage 4b: skip TTS")
        if not skip_publish:
            logging.warning("skip-tts is enabled, so publish is also skipped (no MP3 generated).")
            skip_publish = True
    else:
        tts_cfg = config.get("tts", {})
        logging.info("Stage 4b: synthesize TTS")
        synthesize_tts_mp3(
            segments=translated_segments,
            output_mp3=mp3_path,
            model=str(tts_cfg.get("model", "Qwen3-TTS")),
            device=str(tts_cfg.get("device", "cuda")),
            language=str(tts_cfg.get("language", "Japanese")),
            speaker=str(tts_cfg.get("speaker", "")),
            prefer_base_voice=bool(tts_cfg.get("prefer_base_voice", True)),
            max_chars_per_call=int(tts_cfg.get("max_chars_per_call", 400)),
            max_new_tokens=int(tts_cfg.get("max_new_tokens", 1024)),
            do_sample=bool(tts_cfg.get("do_sample", False)),
            temperature=float(tts_cfg.get("temperature", 0.7)),
            batch_size=int(tts_cfg.get("batch_size", 4)),
        )
        unload_gpu_memory()

    if skip_publish:
        logging.info("Stage 5: skip publish")
    else:
        server_cfg = config.get("server", {})
        base_url = str(server_cfg.get("base_url", "http://localhost:8080"))

        episode_title = f"{title}（原題: {title}）"
        if not mp3_path.exists():
            raise RuntimeError(f"Audio file not found for RSS publish: {mp3_path}")

        logging.info("Stage 5: update RSS feed")
        update_feed(
            feed_path=output_dir / "feed.xml",
            base_url=base_url,
            audio_filename=mp3_path.name,
            episode_title=episode_title,
            summary_ja=summary_ja,
            original_description=str(metadata.get("description", "")),
            published=str(metadata.get("published", "")),
            channel_title=str(metadata.get("channel", "My JP Tech Podcast")),
        )

    logging.info("Completed: %s", safe_title)
    logging.info("SRT: %s", srt_path)
    if mp3_path.exists():
        logging.info("MP3: %s", mp3_path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Tech video/podcast Japanese localization pipeline")
    parser.add_argument("--source", help="YouTube URL or Podcast RSS URL")
    parser.add_argument(
        "--resume-from",
        choices=["stage1", "stage3", "stage3b", "stage4b"],
        default="stage1",
        help="Resume pipeline from specific stage (default: stage1)",
    )
    parser.add_argument("--segments-en", help="Path to *.segments.en.json for stage3/stage3b resume")
    parser.add_argument("--segments-ja", help="Path to *.segments.ja.json for stage4b resume")
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--skip-tts", action="store_true", help="Skip TTS stage")
    parser.add_argument("--skip-publish", action="store_true", help="Skip RSS publish stage")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logs")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)

    config_path = Path(args.config).resolve()
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    segments_en_path: Optional[Path] = None
    segments_ja_path: Optional[Path] = None
    if args.segments_en:
        segments_en_path = Path(args.segments_en).resolve()
    if args.segments_ja:
        segments_ja_path = Path(args.segments_ja).resolve()
    if args.resume_from in {"stage3", "stage3b"} and not segments_en_path:
        raise RuntimeError("--segments-en is required when --resume-from stage3/stage3b")
    if args.resume_from == "stage4b" and not segments_ja_path:
        raise RuntimeError("--segments-ja is required when --resume-from stage4b")

    config = load_config(config_path)
    run_pipeline(
        source=args.source,
        config=config,
        skip_tts=args.skip_tts,
        skip_publish=args.skip_publish,
        resume_from=args.resume_from,
        segments_en_path=segments_en_path,
        segments_ja_path=segments_ja_path,
    )


if __name__ == "__main__":
    main()
