from __future__ import annotations

import gc
from pathlib import Path
from typing import Dict, List


Segment = Dict[str, object]


def transcribe_audio(
    audio_path: Path,
    model_name: str = "large-v3",
    device: str = "cuda",
    language: str = "en",
) -> List[Segment]:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("faster-whisper is required for STT stage") from exc

    model = WhisperModel(model_name, device=device, compute_type="float16" if device == "cuda" else "int8")
    segments, _ = model.transcribe(str(audio_path), language=language)

    result: List[Segment] = []
    for seg in segments:
        text = (seg.text or "").strip()
        if text:
            result.append({"start": float(seg.start), "end": float(seg.end), "text": text})

    # Explicit unload path to reduce VRAM contention between stages.
    del model
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass

    return result
