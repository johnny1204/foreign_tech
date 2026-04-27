from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from utils.rss import append_episode_item, load_or_create_feed, parse_pub_date, write_feed


def update_feed(
    feed_path: Path,
    base_url: str,
    audio_filename: str,
    episode_title: str,
    summary_ja: str,
    original_description: str,
    published: Optional[str],
    channel_title: str = "My JP Tech Podcast",
) -> None:
    channel_meta: Dict[str, str] = {
        "title": channel_title,
        "link": f"{base_url.rstrip('/')}/feed.xml",
        "language": "ja",
        "description": "Translated tech episodes",
    }

    tree = load_or_create_feed(feed_path, channel_meta)
    audio_url = f"{base_url.rstrip('/')}/audio/{audio_filename}"

    append_episode_item(
        tree=tree,
        title=episode_title,
        audio_url=audio_url,
        summary_ja=summary_ja,
        original_description=original_description,
        pub_date=parse_pub_date(published),
    )
    write_feed(tree, feed_path)
