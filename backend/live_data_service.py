"""Live web data lookup (UTC time, web search, news, weather) and music track search."""

from datetime import datetime, timezone
import html
import json
import re
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GeminiAIAssistant/2.0"

LIVE_QUERY_PATTERN = re.compile(
    r"\b(current|today|today's|right now|live|latest|breaking news|news|headline|headlines|"
    r"weather|temperature|forecast|utc|time now|what time|what is the date|stock price|bitcoin|btc|score)\b",
    re.IGNORECASE,
)

GENERIC_SONG_REQUEST = re.compile(
    r"^(?:please\s+)?(?:can you\s+)?play(?:\s+(?:a|any|some|the|good))?\s*(?:song|music|track)\s*[.!?]*$",
    re.IGNORECASE,
)

SONG_PLAY_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can you\s+)?play(?:\s+(?:the|a))?(?:\s+(?:song|music|track)(?:\s+(?:called|named))?)?\s+(.+)$",
    re.IGNORECASE,
)


def is_live_data_query(query: str) -> bool:
    return bool(LIVE_QUERY_PATTERN.search(query or ""))


def extract_song_query(query: str) -> Optional[str]:
    cleaned = " ".join((query or "").strip().split())
    if not cleaned:
        return None
    if GENERIC_SONG_REQUEST.match(cleaned):
        return "Believer Imagine Dragons"
    m = SONG_PLAY_PATTERN.match(cleaned)
    if not m:
        return None
    song = m.group(1).strip(" .!?\"'")
    if not song or len(song) > 120:
        return None
    # Ignore coding/game phrasing like "play tic tac toe"
    if re.search(r"\b(game|tic tac|chess|code|script|role)\b", song, re.IGNORECASE):
        return None
    return song


def _http_get_text(url: str, timeout: int = 8) -> Optional[str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    return None


def _http_get_json(url: str, timeout: int = 8) -> Optional[Dict[str, Any]]:
    raw = _http_get_text(url, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def fetch_google_news_rss(topic_query: str = "", limit: int = 5) -> List[Dict[str, str]]:
    """Fetch current global or topic news headlines from Google News RSS."""
    if topic_query and not re.search(r"\b(news|headline|headlines|breaking|today|latest)\b", topic_query, re.I):
        q = urllib.parse.quote(topic_query)
        url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    elif topic_query and re.search(r"\b(world|global|breaking|top)\b", topic_query, re.I):
        url = "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"
    else:
        q = urllib.parse.quote(topic_query or "world news")
        url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"

    xml_text = _http_get_text(url, timeout=8)
    if not xml_text:
        return []

    items: List[Dict[str, str]] = []
    try:
        root = ET.fromstring(xml_text)
        for item in root.findall(".//item")[:limit]:
            title = html.unescape((item.findtext("title") or "").strip())
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            if title and link:
                items.append({"title": title, "url": link, "published": pub_date})
    except ET.ParseError:
        return []
    return items


def fetch_duckduckgo_instant(query: str) -> Optional[Dict[str, str]]:
    """Query DuckDuckGo Instant Answer JSON API for live factual summaries."""
    q = urllib.parse.quote(query)
    data = _http_get_json(f"https://api.duckduckgo.com/?q={q}&format=json&no_html=1&skip_disambig=1", timeout=6)
    if not data:
        return None
    abstract = (data.get("AbstractText") or "").strip()
    url = (data.get("AbstractURL") or "").strip()
    heading = (data.get("Heading") or "").strip()
    if abstract:
        return {"heading": heading, "summary": abstract, "url": url}
    return None


def fetch_live_weather(query: str) -> Optional[Dict[str, Any]]:
    """If query asks for weather in a city, fetch current conditions from Open-Meteo."""
    m = re.search(r"\bweather(?:\s+in|\s+at|\s+for)?\s+([a-zA-Z\s,.-]{2,40})", query, re.IGNORECASE)
    if not m:
        return None
    city = m.group(1).strip(" ?.,!")
    geo = _http_get_json(
        f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1",
        timeout=6,
    )
    results = (geo or {}).get("results") or []
    if not results:
        return None
    loc = results[0]
    lat, lon = loc["latitude"], loc["longitude"]
    wx = _http_get_json(
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,relative_humidity_2m,wind_speed_10m",
        timeout=6,
    )
    cur = (wx or {}).get("current") or {}
    if not cur:
        return None
    return {
        "location": f"{loc.get('name', city)}, {loc.get('country', '')}".strip(", "),
        "temperatureC": cur.get("temperature_2m"),
        "humidityPct": cur.get("relative_humidity_2m"),
        "windKmh": cur.get("wind_speed_10m"),
    }


def build_live_data_context(query: str, force_live: bool = False) -> Dict[str, Any]:
    """Gather exact UTC/local time and real-time web/news/weather context when requested."""
    if not force_live and not is_live_data_query(query):
        return {"usedLiveData": False, "contextBlock": "", "sources": []}

    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now().astimezone()
    lines: List[str] = [
        "=== LIVE REAL-TIME DATA CONTEXT ===",
        f"Exact Current UTC Date & Time: {now_utc.strftime('%A, %B %d, %Y %H:%M:%S UTC')} ({now_utc.isoformat()})",
        f"Server Local Date & Time: {now_local.strftime('%A, %B %d, %Y %H:%M:%S %Z')}",
    ]
    sources: List[Dict[str, str]] = []

    wx = fetch_live_weather(query)
    if wx:
        lines.append(
            f"Live Weather ({wx['location']}): {wx['temperatureC']}°C, "
            f"Humidity {wx['humidityPct']}%, Wind {wx['windKmh']} km/h (Source: Open-Meteo)"
        )
        sources.append({"title": f"Open-Meteo Weather — {wx['location']}", "url": "https://open-meteo.com/"})

    ddg = fetch_duckduckgo_instant(query)
    if ddg:
        lines.append(f"Instant Reference ({ddg['heading']}): {ddg['summary']}")
        if ddg["url"]:
            sources.append({"title": ddg["heading"] or "DuckDuckGo Source", "url": ddg["url"]})

    if re.search(r"\b(news|headline|headlines|breaking|latest|today|world|global|update)\b", query, re.I) or force_live:
        news_items = fetch_google_news_rss(query, limit=5)
        if news_items:
            lines.append("Live News Headlines:")
            for idx, item in enumerate(news_items, start=1):
                lines.append(f"{idx}. {item['title']} ({item['published']}) — {item['url']}")
                sources.append({"title": item["title"], "url": item["url"]})

    lines.append(
        "Live Data Instructions: Use the exact UTC/local time and live sources above to answer accurately. "
        "Include direct markdown links [Source Title](url) when citing live news or web facts."
    )
    return {
        "usedLiveData": True,
        "contextBlock": "\n".join(lines),
        "sources": sources,
    }


def search_playable_song(song_query: str) -> Optional[Dict[str, Any]]:
    """Search iTunes public catalog for a playable audio preview and construct YouTube link."""
    cleaned = (song_query or "").strip()
    if not cleaned:
        return None
    q = urllib.parse.quote(cleaned)
    data = _http_get_json(f"https://itunes.apple.com/search?term={q}&media=music&limit=3", timeout=8)
    yt_url = f"https://www.youtube.com/results?search_query={q}"

    results = (data or {}).get("results") or []
    playable = next((r for r in results if r.get("previewUrl")), None)
    if not playable:
        return {
            "found": False,
            "query": cleaned,
            "title": cleaned,
            "artist": "Web Search",
            "previewUrl": "",
            "artworkUrl": "",
            "youtubeUrl": yt_url,
        }

    artwork = (playable.get("artworkUrl100") or "").replace("100x100bb", "300x300bb")
    return {
        "found": True,
        "query": cleaned,
        "title": playable.get("trackName") or cleaned,
        "artist": playable.get("artistName") or "Unknown Artist",
        "album": playable.get("collectionName") or "",
        "previewUrl": playable.get("previewUrl") or "",
        "artworkUrl": artwork,
        "trackViewUrl": playable.get("trackViewUrl") or "",
        "youtubeUrl": yt_url,
    }
