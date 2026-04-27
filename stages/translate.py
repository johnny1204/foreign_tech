from __future__ import annotations

import json
import logging
import re
from typing import Dict, List

import requests

from utils.chunk import chunk_segments_by_token_limit


Segment = Dict[str, object]
logger = logging.getLogger(__name__)


class LMStudioHTTPError(RuntimeError):
    pass


def _is_channel_error(exc: Exception) -> bool:
    return "channel error" in str(exc).lower()


def _is_plamo_translate_model(model: str) -> bool:
    m = model.lower()
    return "plamo-2-translate" in m


def _extract_first_json_value(text: str) -> object:
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch not in "[{":
            continue
        try:
            value, _ = decoder.raw_decode(text[i:])
            return value
        except Exception:
            continue
    raise ValueError("JSON not found in model output")


def _completion_text(
    endpoint_base: str,
    model: str,
    prompt: str,
    timeout: int = 180,
    max_tokens: int = 1024,
    stop: List[str] | None = None,
    allow_truncated: bool = False,
    preset: str | None = None,
) -> str:
    url = endpoint_base.rstrip("/") + "/completions"
    payload = {
        "model": model,
        "prompt": prompt,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if stop:
        payload["stop"] = stop
    if preset:
        payload["preset"] = preset
    resp = requests.post(url, json=payload, timeout=timeout)
    if resp.status_code >= 400:
        body = resp.text.strip()
        if len(body) > 800:
            body = body[:800] + "...(truncated)"
        raise LMStudioHTTPError(f"LM Studio completions failed ({resp.status_code}): {body}")
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        return ""
    choice = choices[0]
    finish_reason = str(choice.get("finish_reason", "")).lower()
    text = str(choice.get("text", ""))
    if finish_reason == "length" and not allow_truncated:
        raise LMStudioHTTPError("LM Studio completion was truncated (finish_reason=length)")
    return text


def _chat_completion(
    endpoint_base: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int = 180,
) -> str:
    url = endpoint_base.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    resp = requests.post(url, json=payload, timeout=timeout)
    if resp.status_code >= 400:
        body = resp.text.strip()
        if len(body) > 800:
            body = body[:800] + "...(truncated)"
        raise LMStudioHTTPError(f"LM Studio chat/completions failed ({resp.status_code}): {body}")
    data = resp.json()
    return data["choices"][0]["message"]["content"]


def summarize_text(
    full_text_en: str,
    endpoint_base: str,
    model: str,
) -> str:
    system_prompt = (
        "あなたは技術系コンテンツ要約の専門家です。"
        "重要な概念、技術用語、結論を中心に、簡潔で読みやすい日本語で要約してください。"
    )
    user_prompt = (
        "以下の英語テキストを日本語で要約してください。"
        "分量は原文の10〜15%を目安にしてください。\n\n"
        + full_text_en
    )
    return _chat_completion(endpoint_base, model, system_prompt, user_prompt)


def _extract_json(text: str) -> str:
    fenced = re.search(r"```(?:json)?\s*(\[.*\]|\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)

    # Parse first decodable JSON value instead of greedy last bracket slicing.
    obj = _extract_first_json_value(text)
    return json.dumps(obj, ensure_ascii=False)


def _strip_code_fence(text: str) -> str:
    s = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", s, re.DOTALL)
    if fenced:
        return fenced.group(1).strip()
    return s


def _clean_plain_translation_output(text: str) -> str:
    s = _strip_code_fence(text)
    if not s:
        return ""

    # Keep only content before dialogue-style marker spam begins.
    marker_pos = len(s)
    for pat in [r"\n\s*Japanese\s*:", r"\n\s*English\s*:", r"\n\s*Translation\s*:"]:
        m = re.search(pat, s, flags=re.IGNORECASE)
        if m:
            marker_pos = min(marker_pos, m.start())
    s = s[:marker_pos].strip()

    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    cleaned: List[str] = []
    for ln in lines:
        if re.match(r"^(English|Japanese)\s*:", ln, flags=re.IGNORECASE):
            continue
        cleaned.append(ln)

    if not cleaned:
        return ""

    first = cleaned[0]
    # If it started a list, trim bullet markers.
    first = re.sub(r"^[-*]\s*", "", first).strip()
    return first


def _translate_single_segment_fallback(
    segment: Segment,
    endpoint_base: str,
    model: str,
    preset: str | None = None,
) -> Segment:
    prompt = (
        "Translate the following English sentence into natural Japanese.\n"
        "Output only one Japanese sentence. No labels, no examples, no explanations.\n"
        "Keep proper nouns, commands, and library names when appropriate.\n\n"
        "English: "
        + str(segment.get("text", ""))
        + "\nJapanese: "
    )
    content = _completion_text(
        endpoint_base,
        model,
        prompt,
        max_tokens=96,
        stop=["\nEnglish:", "\nJapanese:", "\n\n", "</s>"],
        allow_truncated=True,
        preset=preset,
    )
    text = _clean_plain_translation_output(content)
    if not text:
        text = str(segment.get("text", ""))
    return {
        "start": float(segment.get("start", 0.0)),
        "end": float(segment.get("end", 0.0)),
        "text": text.strip(),
    }


def _build_plamo_translation_prompt(text: str, source_lang: str, target_lang: str) -> str:
    return (
        "<|plamo:op|>dataset\n"
        "translation\n\n"
        f"<|plamo:op|>input lang={source_lang}\n"
        f"{text}\n"
        f"<|plamo:op|>output lang={target_lang}\n"
    )


def _translate_single_segment_plamo(
    segment: Segment,
    endpoint_base: str,
    model: str,
    source_lang: str,
    target_lang: str,
    preset: str | None = None,
) -> Segment:
    src = str(segment.get("text", "")).strip()
    if not src:
        return {
            "start": float(segment.get("start", 0.0)),
            "end": float(segment.get("end", 0.0)),
            "text": "",
        }

    prompt = _build_plamo_translation_prompt(src, source_lang=source_lang, target_lang=target_lang)
    # Heuristic token budget: translation text length is typically similar order.
    max_tokens_candidates = [max(128, min(1024, len(src) * 2)), 2048]

    translated = ""
    last_err: Exception | None = None
    for mt in max_tokens_candidates:
        try:
            translated = _completion_text(
                endpoint_base=endpoint_base,
                model=model,
                prompt=prompt,
                max_tokens=mt,
                stop=["<|plamo:op|>"],
                allow_truncated=False,
                preset=preset,
            ).strip()
            if translated:
                break
        except Exception as exc:
            last_err = exc

    if not translated and last_err is not None:
        logger.warning("plamo translation failed for one segment; fallback to source text: %s", last_err)
        translated = src

    # Remove common control/artifact tokens emitted by some runtimes.
    translated = re.sub(r"<\|[^>]*\|>", " ", translated)
    translated = re.sub(r"<[^>]*channel[^>]*>", " ", translated, flags=re.IGNORECASE)
    translated = re.sub(r"\s+", " ", translated).strip()

    return {
        "start": float(segment.get("start", 0.0)),
        "end": float(segment.get("end", 0.0)),
        "text": translated.strip(),
    }


def _coerce_translated_items(data: object, chunk: List[Segment]) -> List[Segment]:
    if not isinstance(data, list):
        raise ValueError("Translated chunk is not a JSON list")

    # Keep sequence length stable; fallback to source text for missing items.
    translated: List[Segment] = []
    for i in range(len(chunk)):
        original = chunk[i]
        item = data[i] if i < len(data) and isinstance(data[i], dict) else {}
        translated.append(
            {
                "start": float(item.get("start", original.get("start", 0.0))),
                "end": float(item.get("end", original.get("end", 0.0))),
                "text": str(item.get("text", original.get("text", ""))).strip(),
            }
        )
    return translated


def _translate_chunk_once(
    chunk: List[Segment],
    endpoint_base: str,
    model: str,
    preset: str | None = None,
) -> List[Segment]:
    base_prompt = (
        "You are an English-to-Japanese technical translator.\n"
        "Translate only the field `text` into Japanese.\n"
        "Keep `start` and `end` values unchanged.\n"
        "Return JSON array only, no markdown, no explanation.\n\nInput JSON:\n"
        + json.dumps(chunk, ensure_ascii=False)
        + "\n\nOutput JSON:"
    )
    strict_prompt = (
        "Return strictly valid JSON array only.\n"
        "Each item must include start, end, text.\n"
        "start/end must be unchanged from input.\n"
        "No prose, no code fences.\n\nInput JSON:\n"
        + json.dumps(chunk, ensure_ascii=False)
        + "\n\nOutput JSON:"
    )

    last_err: Exception | None = None
    for prompt in [base_prompt, strict_prompt]:
        try:
            max_tokens = min(1024, 128 + (len(chunk) * 64))
            content = _completion_text(
                endpoint_base,
                model,
                prompt,
                max_tokens=max_tokens,
                preset=preset,
            )
            json_text = _extract_json(content)
            data = json.loads(json_text)
            return _coerce_translated_items(data, chunk)
        except Exception as exc:
            last_err = exc
            if _is_channel_error(exc):
                break

    # Last-resort fallback: for channel errors, degrade to per-segment plain translation.
    if len(chunk) == 1:
        return [_translate_single_segment_fallback(chunk[0], endpoint_base, model, preset=preset)]
    if last_err is not None and _is_channel_error(last_err):
        logger.warning("LM Studio channel error detected. Falling back to plain per-segment translation.")
        return [_translate_single_segment_fallback(seg, endpoint_base, model, preset=preset) for seg in chunk]

    assert last_err is not None
    raise last_err


def translate_segments(
    segments: List[Segment],
    endpoint_base: str,
    model: str,
    token_limit: int = 3000,
    max_retries: int = 3,
    force_plain_text_per_segment: bool = False,
    max_segments_per_chunk: int = 12,
    source_lang: str = "English",
    target_lang: str = "Japanese",
    preset: str | None = None,
) -> List[Segment]:
    if _is_plamo_translate_model(model):
        logger.info(
            "Using PLaMo translation template mode (source=%s, target=%s).",
            source_lang,
            target_lang,
        )
        result: List[Segment] = []
        for i, seg in enumerate(segments, start=1):
            result.append(
                _translate_single_segment_plamo(
                    segment=seg,
                    endpoint_base=endpoint_base,
                    model=model,
                    source_lang=source_lang,
                    target_lang=target_lang,
                    preset=preset,
                )
            )
            if i % 50 == 0:
                logger.info("PLaMo translation progress: %d/%d", i, len(segments))
        return result

    if force_plain_text_per_segment:
        logger.warning("Plain-text per-segment translation mode is enabled.")
        return [_translate_single_segment_fallback(seg, endpoint_base, model, preset=preset) for seg in segments]

    chunks = chunk_segments_by_token_limit(segments, token_limit)
    if max_segments_per_chunk > 0:
        bounded: List[List[Segment]] = []
        for c in chunks:
            for i in range(0, len(c), max_segments_per_chunk):
                bounded.append(c[i : i + max_segments_per_chunk])
        chunks = bounded
    translated_all: List[Segment] = []

    for chunk_idx, chunk in enumerate(chunks, start=1):
        pending: List[List[Segment]] = [chunk]
        while pending:
            current = pending.pop(0)
            try:
                translated = _translate_chunk_once(current, endpoint_base, model, preset=preset)
                translated_all.extend(translated)
            except Exception as exc:
                # First, retry the same chunk a few times for transient API issues.
                retried = False
                for _ in range(max_retries - 1):
                    try:
                        translated = _translate_chunk_once(current, endpoint_base, model, preset=preset)
                        translated_all.extend(translated)
                        retried = True
                        break
                    except Exception:
                        continue
                if retried:
                    continue

                if len(current) <= 1:
                    raise RuntimeError(
                        f"Translation failed on minimal chunk in batch {chunk_idx}: {exc}"
                    ) from exc

                mid = len(current) // 2
                left = current[:mid]
                right = current[mid:]
                logger.warning(
                    "Chunk translation failed in batch %d (size=%d). Splitting into %d + %d.",
                    chunk_idx,
                    len(current),
                    len(left),
                    len(right),
                )
                pending = [left, right, *pending]

    return translated_all
