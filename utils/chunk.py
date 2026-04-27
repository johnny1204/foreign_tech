from __future__ import annotations

from typing import Dict, List


Segment = Dict[str, object]


def estimate_tokens(text: str) -> int:
    """Very rough token estimate suitable for chunk splitting."""
    return max(1, len(text) // 4)


def chunk_segments_by_token_limit(
    segments: List[Segment],
    token_limit: int,
    text_key: str = "text",
) -> List[List[Segment]]:
    chunks: List[List[Segment]] = []
    current: List[Segment] = []
    current_tokens = 0

    for segment in segments:
        text = str(segment.get(text_key, ""))
        tokens = estimate_tokens(text)
        if current and current_tokens + tokens > token_limit:
            chunks.append(current)
            current = []
            current_tokens = 0

        current.append(segment)
        current_tokens += tokens

    if current:
        chunks.append(current)

    return chunks
