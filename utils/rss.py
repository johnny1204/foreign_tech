from __future__ import annotations

import email.utils
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
import xml.etree.ElementTree as ET

ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ET.register_namespace("itunes", ITUNES_NS)


def _rfc2822(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return email.utils.format_datetime(dt)


def _ensure_channel(root: ET.Element, channel_meta: Dict[str, str]) -> ET.Element:
    channel = root.find("channel")
    if channel is None:
        channel = ET.SubElement(root, "channel")

    required = {
        "title": channel_meta.get("title", "My JP Tech Podcast"),
        "link": channel_meta.get("link", "http://localhost:8080/feed.xml"),
        "language": channel_meta.get("language", "ja"),
        "description": channel_meta.get("description", "Translated tech episodes"),
    }
    for key, value in required.items():
        node = channel.find(key)
        if node is None:
            node = ET.SubElement(channel, key)
        node.text = value

    return channel


def load_or_create_feed(feed_path: Path, channel_meta: Dict[str, str]) -> ET.ElementTree:
    if feed_path.exists():
        return ET.parse(feed_path)

    root = ET.Element("rss", version="2.0")
    _ensure_channel(root, channel_meta)
    return ET.ElementTree(root)


def append_episode_item(
    tree: ET.ElementTree,
    title: str,
    audio_url: str,
    summary_ja: str,
    original_description: str,
    pub_date: Optional[datetime] = None,
) -> None:
    root = tree.getroot()
    channel = _ensure_channel(root, {})

    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = title
    ET.SubElement(item, "enclosure", url=audio_url, type="audio/mpeg")

    if pub_date is None:
        pub_date = datetime.now(timezone.utc)
    ET.SubElement(item, "pubDate").text = _rfc2822(pub_date)

    desc = "【要約】\n" + summary_ja.strip() + "\n\n【元コンテンツ】\n" + original_description.strip()
    ET.SubElement(item, "description").text = desc


def write_feed(tree: ET.ElementTree, feed_path: Path) -> None:
    feed_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(feed_path, encoding="utf-8", xml_declaration=True)


def parse_pub_date(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(date_str)
        if dt is not None:
            return dt
    except (TypeError, ValueError):
        return None
    return None
