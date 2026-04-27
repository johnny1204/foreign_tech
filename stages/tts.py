from __future__ import annotations

import importlib
import inspect
import logging
import re
import shutil
import time
from pathlib import Path
from typing import Dict, List

from pydub import AudioSegment


Segment = Dict[str, object]
logger = logging.getLogger(__name__)


class Qwen3TTSAdapter:
    """Adapter wrapper for local qwen3_tts implementations.

    This tries a few common APIs to avoid hard-coding one specific package layout.
    """

    def __init__(
        self,
        model: str,
        device: str,
        language: str = "Japanese",
        speaker: str = "",
        prefer_base_voice: bool = True,
        generation_kwargs: dict | None = None,
    ):
        self.model = model
        self.device = device
        self.language = language
        self.speaker = speaker
        self.prefer_base_voice = prefer_base_voice
        self.generation_kwargs = generation_kwargs or {}
        self.module = None
        self.engine = None
        self.mode = ""

        # Legacy/third-party wrapper path.
        try:
            self.module = importlib.import_module("qwen3_tts")
        except ImportError:
            self.module = None

        if self.module is not None and hasattr(self.module, "Qwen3TTS"):
            self.engine = self.module.Qwen3TTS(model=model, device=device)
            self.mode = "qwen3_tts_wrapper"
            return

        # Official package path: pip install qwen-tts  (import: qwen_tts)
        try:
            self.module = importlib.import_module("qwen_tts")
        except ImportError as exc:
            raise RuntimeError("Neither `qwen3_tts` nor `qwen_tts` is importable.") from exc

        if hasattr(self.module, "Qwen3TTSModel"):
            qwen_cls = self.module.Qwen3TTSModel
            kwargs = {"device_map": "cuda:0" if device == "cuda" else "cpu"}
            # dtype is optional; pass when torch is available.
            try:
                import torch

                kwargs["dtype"] = torch.bfloat16 if device == "cuda" else torch.float32
            except Exception:
                pass
            self.engine = qwen_cls.from_pretrained(model, **kwargs)
            self.mode = "qwen_tts_official"
            return

        raise RuntimeError("qwen_tts module is loaded but Qwen3TTSModel is not available.")

    def synthesize_to_file(self, text: str, out_wav: Path) -> None:
        if self.mode == "qwen3_tts_wrapper" and self.engine and hasattr(self.engine, "tts_to_file"):
            self.engine.tts_to_file(text=text, output_path=str(out_wav))
            return

        if self.mode == "qwen3_tts_wrapper" and hasattr(self.module, "synthesize_to_file"):
            self.module.synthesize_to_file(
                text=text,
                output_path=str(out_wav),
                model=self.model,
                device=self.device,
            )
            return

        if self.mode == "qwen_tts_official":
            # Try official APIs in order: custom voice -> base.
            import soundfile as sf

            can_use_custom = bool(self.speaker and str(self.speaker).strip()) and not self.prefer_base_voice
            if can_use_custom and hasattr(self.engine, "generate_custom_voice"):
                sig = inspect.signature(self.engine.generate_custom_voice)
                kwargs = {"text": text}
                if "language" in sig.parameters:
                    kwargs["language"] = self.language
                if "speaker" in sig.parameters:
                    kwargs["speaker"] = self.speaker
                kwargs.update(self.generation_kwargs)
                wavs, sr = self.engine.generate_custom_voice(**kwargs)
                sf.write(str(out_wav), wavs[0], sr)
                return

            # Some qwen-tts builds do not expose generate_base. In that case,
            # fallback to custom voice with configured/default speaker.
            if hasattr(self.engine, "generate_custom_voice"):
                sig = inspect.signature(self.engine.generate_custom_voice)
                kwargs = {"text": text}
                if "language" in sig.parameters:
                    kwargs["language"] = self.language
                if "speaker" in sig.parameters:
                    kwargs["speaker"] = self.speaker or "Ono_Anna"
                kwargs.update(self.generation_kwargs)
                wavs, sr = self.engine.generate_custom_voice(**kwargs)
                sf.write(str(out_wav), wavs[0], sr)
                return

            if hasattr(self.engine, "generate_base"):
                sig = inspect.signature(self.engine.generate_base)
                kwargs = {"text": text}
                if "language" in sig.parameters:
                    kwargs["language"] = self.language
                kwargs.update(self.generation_kwargs)
                wavs, sr = self.engine.generate_base(**kwargs)
                sf.write(str(out_wav), wavs[0], sr)
                return

        raise RuntimeError(
            "Qwen3-TTS API is unsupported in current environment. "
            "Supported paths: qwen3_tts.Qwen3TTS.tts_to_file, qwen3_tts.synthesize_to_file, "
            "or qwen_tts.Qwen3TTSModel.generate_custom_voice/generate_base."
        )

    def supports_batch(self) -> bool:
        return self.mode == "qwen_tts_official" and hasattr(self.engine, "generate_custom_voice")

    def synthesize_batch_to_files(self, texts: List[str], out_wavs: List[Path]) -> None:
        if len(texts) != len(out_wavs):
            raise ValueError("texts and out_wavs length mismatch")
        if not texts:
            return
        if not self.supports_batch():
            raise RuntimeError("Batch synthesis is not supported by current TTS backend")

        import soundfile as sf

        sig = inspect.signature(self.engine.generate_custom_voice)
        kwargs = {"text": texts}
        if "language" in sig.parameters:
            kwargs["language"] = [self.language] * len(texts)
        if "speaker" in sig.parameters:
            kwargs["speaker"] = [self.speaker or "Ono_Anna"] * len(texts)
        kwargs.update(self.generation_kwargs)

        wavs, sr = self.engine.generate_custom_voice(**kwargs)
        if len(wavs) != len(out_wavs):
            raise RuntimeError(f"Batch output size mismatch: expected {len(out_wavs)}, got {len(wavs)}")
        for wav, out in zip(wavs, out_wavs):
            sf.write(str(out), wav, sr)


def _split_text_for_tts(text: str, max_chars: int = 1200) -> List[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []

    parts = re.split(r"(?<=[。！？!?\.])\s+", text)
    chunks: List[str] = []
    current = ""

    for part in parts:
        if not part:
            continue
        if len(current) + len(part) + 1 <= max_chars:
            current = (current + " " + part).strip()
        else:
            if current:
                chunks.append(current)
            if len(part) <= max_chars:
                current = part
            else:
                for i in range(0, len(part), max_chars):
                    chunks.append(part[i : i + max_chars])
                current = ""

    if current:
        chunks.append(current)

    return chunks


def _build_tts_units(segments: List[Segment], max_chars_per_call: int = 1200) -> List[str]:
    """Aggregate many short subtitle segments into larger TTS calls.

    Qwen3-TTS can have significant per-call overhead; batching reduces total runtime.
    """
    units: List[str] = []
    current = ""
    for seg in segments:
        text = re.sub(r"\s+", " ", str(seg.get("text", "")).strip())
        if not text:
            continue
        candidate = (current + " " + text).strip() if current else text
        if len(candidate) <= max_chars_per_call:
            current = candidate
        else:
            if current:
                units.extend(_split_text_for_tts(current, max_chars=max_chars_per_call))
            current = text
    if current:
        units.extend(_split_text_for_tts(current, max_chars=max_chars_per_call))
    return [u for u in units if u.strip()]


def synthesize_tts_mp3(
    segments: List[Segment],
    output_mp3: Path,
    model: str = "Qwen3-TTS",
    device: str = "cuda",
    language: str = "Japanese",
    speaker: str = "",
    prefer_base_voice: bool = True,
    max_chars_per_call: int = 400,
    max_new_tokens: int = 1024,
    do_sample: bool = False,
    temperature: float = 0.7,
    batch_size: int = 4,
) -> None:
    generation_kwargs = {
        "max_new_tokens": int(max_new_tokens),
        "do_sample": bool(do_sample),
    }
    if bool(do_sample):
        generation_kwargs["temperature"] = float(temperature)
    try:
        adapter = Qwen3TTSAdapter(
            model=model,
            device=device,
            language=language,
            speaker=speaker,
            prefer_base_voice=prefer_base_voice,
            generation_kwargs=generation_kwargs,
        )
    except Exception as exc:
        raise RuntimeError(
            "Qwen3-TTS adapter initialization failed. "
            "Install and expose a compatible `qwen3_tts` or official `qwen-tts` (`qwen_tts`) module."
        ) from exc

    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = output_mp3.parent / ".tts_chunks"
    temp_dir.mkdir(parents=True, exist_ok=True)

    merged = AudioSegment.silent(duration=0)
    chunk_index = 0
    success_chunks = 0

    units = _build_tts_units(segments, max_chars_per_call=max_chars_per_call)
    logger.info("TTS units to synthesize: %d", len(units))
    if adapter.supports_batch() and batch_size > 1:
        logger.info("TTS batch mode enabled (batch_size=%d)", batch_size)
        i = 0
        while i < len(units):
            batch_texts = units[i : i + batch_size]
            batch_files = [temp_dir / f"chunk_{(i + j):06d}.wav" for j in range(len(batch_texts))]
            logger.info("TTS batch start: chunks %d-%d/%d", i + 1, i + len(batch_texts), len(units))
            t0 = time.perf_counter()
            try:
                adapter.synthesize_batch_to_files(batch_texts, batch_files)
                for f in batch_files:
                    merged += AudioSegment.from_file(f)
                    success_chunks += 1
                elapsed = time.perf_counter() - t0
                logger.info(
                    "TTS batch done: chunks %d-%d/%d (%.1fs)",
                    i + 1,
                    i + len(batch_texts),
                    len(units),
                    elapsed,
                )
            except Exception as exc:
                logger.warning("TTS batch failed (%d-%d): %s; retrying one-by-one", i + 1, i + len(batch_texts), exc)
                for j, text in enumerate(batch_texts):
                    idx = i + j
                    chunk_wav = temp_dir / f"chunk_{idx:06d}.wav"
                    logger.info("TTS chunk start: %d/%d", idx + 1, len(units))
                    s0 = time.perf_counter()
                    try:
                        adapter.synthesize_to_file(text, chunk_wav)
                        merged += AudioSegment.from_file(chunk_wav)
                        success_chunks += 1
                        logger.info("TTS chunk done: %d/%d (%.1fs)", idx + 1, len(units), time.perf_counter() - s0)
                    except Exception as sub_exc:
                        logger.warning("TTS chunk skipped (%s): %s", idx, sub_exc)
                    finally:
                        if chunk_wav.exists():
                            chunk_wav.unlink(missing_ok=True)
            finally:
                for f in batch_files:
                    if f.exists():
                        f.unlink(missing_ok=True)
            i += len(batch_texts)
    else:
        for piece in units:
            chunk_wav = temp_dir / f"chunk_{chunk_index:06d}.wav"
            logger.info("TTS chunk start: %d/%d", chunk_index + 1, len(units))
            t0 = time.perf_counter()
            try:
                adapter.synthesize_to_file(piece, chunk_wav)
                merged += AudioSegment.from_file(chunk_wav)
                success_chunks += 1
                elapsed = time.perf_counter() - t0
                logger.info("TTS chunk done: %d/%d (%.1fs)", chunk_index + 1, len(units), elapsed)
            except Exception as exc:
                logger.warning("TTS chunk skipped (%s): %s", chunk_index, exc)
            finally:
                if chunk_wav.exists():
                    chunk_wav.unlink(missing_ok=True)
            chunk_index += 1

    if success_chunks == 0:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise RuntimeError("TTS generation failed for all chunks. MP3 was not created.")

    merged.export(output_mp3, format="mp3")

    try:
        temp_dir.rmdir()
    except OSError:
        pass
