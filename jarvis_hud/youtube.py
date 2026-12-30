"""Resolve a natural-language query to the top YouTube video.

YouTube's public search page embeds ``ytInitialData`` JSON. We read the first
organic ``videoRenderer`` from it and open the corresponding watch URL, so the
video starts playing directly instead of dumping the user on a results page.
No API key is required. If the page cannot be parsed (for example, YouTube
changed its markup), callers fall back to opening the search results page.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterator
from urllib.parse import quote_plus

import requests

YOUTUBE_SEARCH_URL = "https://www.youtube.com/results"
YOUTUBE_WATCH_URL = "https://www.youtube.com/watch?v={video_id}"

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Cookie": "CONSENT=YES+1; SOCS=CAI",
}

_INITIAL_DATA_RE = re.compile(
    r"ytInitialData\s*=\s*(\{.*?\})\s*;\s*(?:</script>|var\s)", re.DOTALL
)
_VIDEO_ID_RE = re.compile(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"')


@dataclass(frozen=True)
class YouTubeResult:
    query: str
    url: str
    video_id: str = ""
    title: str = ""
    direct: bool = False


def search_url_for(query: str) -> str:
    return f"{YOUTUBE_SEARCH_URL}?search_query={quote_plus(query)}"


def _walk(value: Any) -> Iterator[Any]:
    """Depth-first, document-order traversal of nested JSON values."""

    stack = [value]
    while stack:
        current = stack.pop()
        yield current
        if isinstance(current, dict):
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))


def _renderer_title(renderer: dict[str, Any]) -> str:
    title = renderer.get("title")
    if not isinstance(title, dict):
        return ""
    if isinstance(title.get("simpleText"), str):
        return title["simpleText"].strip()
    runs = title.get("runs")
    if isinstance(runs, list):
        return "".join(
            run.get("text", "") for run in runs if isinstance(run, dict)
        ).strip()
    return ""


def extract_first_video(html: str) -> tuple[str, str]:
    """Return ``(video_id, title)`` for the first video in a search page."""

    data: Any = None
    match = _INITIAL_DATA_RE.search(html)
    if match:
        try:
            data = json.loads(match.group(1))
        except (ValueError, TypeError):
            data = None

    if data is not None:
        for node in _walk(data):
            if not isinstance(node, dict):
                continue
            renderer = node.get("videoRenderer")
            if not isinstance(renderer, dict):
                continue
            video_id = renderer.get("videoId")
            if isinstance(video_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                return video_id, _renderer_title(renderer)

    # Markup may change while the compact videoId fields remain.
    fallback = _VIDEO_ID_RE.search(html)
    if fallback:
        return fallback.group(1), ""
    return "", ""


def resolve_video(
    query: str,
    *,
    session: requests.Session | None = None,
    timeout: float = 12.0,
) -> YouTubeResult:
    """Find the top YouTube result for ``query``.

    Network or parsing failures never raise: they return a non-direct result
    pointing at the YouTube search page so the browser can still be opened.
    """

    query = " ".join(query.split()).strip()
    fallback = YouTubeResult(query=query, url=search_url_for(query), direct=False)
    if not query:
        return fallback

    http = session or requests
    try:
        response = http.get(
            YOUTUBE_SEARCH_URL,
            params={"search_query": query, "hl": "en", "gl": "US"},
            headers=_BROWSER_HEADERS,
            timeout=timeout,
        )
        response.raise_for_status()
        video_id, title = extract_first_video(response.text)
    except (requests.RequestException, ValueError, AttributeError):
        return fallback

    if not video_id:
        return fallback
    return YouTubeResult(
        query=query,
        url=YOUTUBE_WATCH_URL.format(video_id=video_id),
        video_id=video_id,
        title=title or query,
        direct=True,
    )
