"""Tests for YouTube top-result resolution."""

from __future__ import annotations

import json

import pytest
import requests

from jarvis_hud.youtube import (
    YouTubeResult,
    extract_first_video,
    resolve_video,
    search_url_for,
)


def page_with_initial_data(data, *, suffix=";</script>"):
    return (
        "<html><script>var ytInitialData = "
        + json.dumps(data)
        + suffix
        + "<script>var other = 1;</script></html>"
    )


def video_renderer(video_id, title):
    return {
        "videoRenderer": {
            "videoId": video_id,
            "title": {"runs": [{"text": title[:4]}, {"text": title[4:]}]},
        }
    }


class FakeResponse:
    def __init__(self, text="", *, status=200, error=None):
        self.text = text
        self.status_code = status
        self._error = error

    def raise_for_status(self):
        if self._error:
            raise self._error


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return self.response


def test_search_url_encodes_query():
    assert search_url_for("lofi hip hop & jazz") == (
        "https://www.youtube.com/results?search_query=lofi+hip+hop+%26+jazz"
    )


def test_extract_first_video_reads_initial_data_in_document_order():
    data = {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        {"shelfRenderer": {"content": video_renderer("kQMaJqAVNxk", "lofi hip hop radio")}},
                                        {"videoRenderer": {"videoId": "BBBBBBBBBBB", "title": {"simpleText": "Second"}}},
                                    ]
                                }
                            },
                        ]
                    }
                }
            }
        }
    }
    html = page_with_initial_data(data, suffix=";var meta = {};</script>")
    assert extract_first_video(html) == ("kQMaJqAVNxk", "lofi hip hop radio")


def test_extract_first_video_uses_simple_text_title():
    html = page_with_initial_data(
        {"a": {"videoRenderer": {"videoId": "dQw4w9WgXcQ", "title": {"simpleText": "Never Gonna Give You Up"}}}}
    )
    assert extract_first_video(html) == ("dQw4w9WgXcQ", "Never Gonna Give You Up")


def test_extract_first_video_skips_invalid_ids_and_missing_titles():
    data = {
        "x": [
            {"videoRenderer": {"videoId": "short", "title": {"simpleText": "bad"}}},
            {"videoRenderer": {"videoId": "kQMaJqAVNxk"}},
        ]
    }
    html = page_with_initial_data(data)
    assert extract_first_video(html) == ("kQMaJqAVNxk", "")


def test_extract_first_video_falls_back_to_regex_when_json_breaks():
    html = '<html>var ytInitialData = {broken json "videoId":"kQMaJqAVNxk" ...'
    assert extract_first_video(html) == ("kQMaJqAVNxk", "")


def test_extract_first_video_falls_back_when_marker_missing():
    html = '<script>"videoId":"dQw4w9WgXcQ"</script>'
    assert extract_first_video(html) == ("dQw4w9WgXcQ", "")


@pytest.mark.parametrize("html", ["", "<html>nothing here</html>", '<script>"videoId":"too-short"</script>'])
def test_extract_first_video_returns_empty_when_not_found(html):
    assert extract_first_video(html) == ("", "")


def test_resolve_video_returns_direct_watch_url():
    html = page_with_initial_data(
        {"results": [{"videoRenderer": {"videoId": "kQMaJqAVNxk", "title": {"simpleText": "Lofi Radio"}}}]}
    )
    session = FakeSession(FakeResponse(html))
    result = resolve_video("  lofi   hip hop  ", session=session, timeout=7)
    assert result == YouTubeResult(
        query="lofi hip hop",
        url="https://www.youtube.com/watch?v=kQMaJqAVNxk",
        video_id="kQMaJqAVNxk",
        title="Lofi Radio",
        direct=True,
    )
    url, kwargs = session.calls[0]
    assert url == "https://www.youtube.com/results"
    assert kwargs["params"] == {"search_query": "lofi hip hop", "hl": "en", "gl": "US"}
    assert kwargs["timeout"] == 7
    assert "Mozilla/5.0" in kwargs["headers"]["User-Agent"]
    assert "CONSENT=YES+1" in kwargs["headers"]["Cookie"]


def test_resolve_video_uses_query_as_title_when_renderer_title_missing():
    html = page_with_initial_data({"videoRenderer": {"videoId": "kQMaJqAVNxk"}})
    session = FakeSession(FakeResponse(html))
    result = resolve_video("lofi", session=session)
    assert result.title == "lofi"
    assert result.direct is True


def test_resolve_video_falls_back_to_search_page_when_no_video():
    session = FakeSession(FakeResponse("<html>consent wall</html>"))
    result = resolve_video("lofi hip hop", session=session)
    assert result.direct is False
    assert result.video_id == ""
    assert result.url == "https://www.youtube.com/results?search_query=lofi+hip+hop"


@pytest.mark.parametrize(
    "session",
    [
        FakeSession(error=requests.Timeout("slow")),
        FakeSession(error=requests.ConnectionError("offline")),
        FakeSession(FakeResponse("", error=requests.HTTPError("429"))),
        FakeSession(FakeResponse("")),
    ],
)
def test_resolve_video_never_raises_on_network_or_http_failure(session):
    result = resolve_video("lofi", session=session)
    assert result.direct is False
    assert result.url.startswith("https://www.youtube.com/results?search_query=lofi")


def test_resolve_video_empty_query_skips_network():
    session = FakeSession()
    result = resolve_video("   ", session=session)
    assert result.direct is False
    assert session.calls == []
